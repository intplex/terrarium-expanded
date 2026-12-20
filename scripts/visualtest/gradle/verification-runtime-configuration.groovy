import groovy.json.JsonSlurper
import java.nio.file.Files
import java.nio.file.LinkOption
import java.nio.file.Path
import java.nio.file.StandardOpenOption
import java.security.MessageDigest

// A fresh runtime needs the same retained production configuration before Fabric initializes the mod.
// Return a receipt for the launcher; never log configuration bytes or overwrite an existing file.
return { Path requestPath, Path runtime ->
    def noLinks = { Path input ->
        Path normalized = input.toAbsolutePath().normalize()
        for (Path cursor = normalized; cursor != null; cursor = cursor.parent) {
            if (Files.isSymbolicLink(cursor)) throw new IllegalArgumentException('Verification configuration cannot contain links')
        }
        if (Files.exists(normalized, LinkOption.NOFOLLOW_LINKS) && normalized.toRealPath() != normalized) {
            throw new IllegalArgumentException('Verification configuration has a canonical-path escape')
        }
        normalized
    }
    def sha256 = { byte[] bytes -> HexFormat.of().formatHex(MessageDigest.getInstance('SHA-256').digest(bytes)) }
    Path requestFile = noLinks(requestPath)
    Path inputRoot = noLinks(requestFile.parent)
    Path runtimeRoot = noLinks(runtime)
    if (!Files.isRegularFile(requestFile) || Files.size(requestFile) > 1024 * 1024 || !Files.isDirectory(runtimeRoot)) {
        throw new IllegalArgumentException('Verification runtime configuration requires a bounded request and a fresh runtime directory')
    }
    byte[] requestBytes = Files.readAllBytes(requestFile)
    def document = new JsonSlurper().parse(requestBytes, 'UTF-8')
    if (!(document instanceof Map)) throw new IllegalArgumentException('Verification configuration requires a request object')
    def entries = document.containsKey('runtimeConfiguration') ? document.runtimeConfiguration : []
    if (!(entries instanceof List) || entries.size() > 128) {
        throw new IllegalArgumentException('Verification runtime configuration supports at most 128 files')
    }
    def relativePath = { Object value ->
        if (!(value instanceof String) || !value.startsWith('config/') || value.length() > 1024
                || value.contains('\\') || value.contains(':') || value.split('/', -1).any { it in ['', '.', '..'] }) {
            throw new IllegalArgumentException('Verification runtime configuration paths must remain within config/')
        }
        Path relative = Path.of(value)
        if (relative.isAbsolute()) throw new IllegalArgumentException('Verification runtime configuration requires relative paths')
        relative
    }
    def destinations = new HashSet<Path>()
    def staged = []
    long total = 0
    for (def entry : entries) {
        if (!(entry instanceof Map) || !(entry.sha256 instanceof String) || !(entry.sha256 ==~ /[a-f0-9]{64}/)) {
            throw new IllegalArgumentException('Verification runtime configuration requires SHA-256 identities')
        }
        Path source = noLinks(inputRoot.resolve(relativePath(entry.path)))
        Path destination = runtimeRoot.resolve(relativePath(entry.destination)).normalize()
        if (!source.startsWith(inputRoot) || !destination.startsWith(runtimeRoot)
                || !destinations.add(destination) || !Files.isRegularFile(source)
                || Files.size(source) > 1024 * 1024 || (total += Files.size(source)) > 8 * 1024 * 1024) {
            throw new IllegalArgumentException('Verification runtime configuration violates containment, uniqueness or size limits')
        }
        byte[] content = Files.readAllBytes(source)
        if (sha256(content) != entry.sha256) throw new IllegalArgumentException('Retained verification configuration bytes changed')
        Files.createDirectories(destination.parent)
        noLinks(destination.parent)
        Files.write(destination, content, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE)
        if (sha256(Files.readAllBytes(source)) != entry.sha256 || sha256(Files.readAllBytes(destination)) != entry.sha256) {
            throw new IllegalArgumentException('Verification configuration changed during installation')
        }
        staged.add([path: entry.path, destination: entry.destination, sha256: entry.sha256, bytes: content.length])
    }
    if (sha256(Files.readAllBytes(requestFile)) != sha256(requestBytes)) {
        throw new IllegalArgumentException('Verification request changed during configuration installation')
    }
    [requestSha256: sha256(requestBytes), files: staged]
}
