import groovy.json.JsonOutput
import java.nio.file.Files
import java.nio.file.Path
import java.security.MessageDigest

Path project = Path.of(args[0]).toAbsolutePath().normalize()
def stage = new GroovyShell().evaluate(project.resolve('scripts/visualtest/gradle/verification-runtime-configuration.groovy').toFile())
Path temporary = Files.createTempDirectory(project.resolve('build'), 'verification-config-test-')
Path inputs = Files.createDirectories(temporary.resolve('inputs'))
Path runtime = Files.createDirectories(temporary.resolve('runtime'))
Path config = Files.createDirectories(inputs.resolve('config'))
byte[] content = '{"source":"retained"}\n'.getBytes('UTF-8')
Files.write(config.resolve('terrain.json'), content)
String hash = HexFormat.of().formatHex(MessageDigest.getInstance('SHA-256').digest(content))
Path request = inputs.resolve('request.json')
def entry = [path: 'config/terrain.json', destination: 'config/terrain.json', sha256: hash]
def write = { List entries -> Files.writeString(request, JsonOutput.toJson([runtimeConfiguration: entries])) }
def rejected = { Closure action ->
    boolean failed = false
    try { action() } catch (IllegalArgumentException | java.nio.file.FileAlreadyExistsException expected) { failed = true }
    assert failed : 'Unsafe runtime configuration was accepted'
}
try {
    write([entry])
    def receipt = stage(request, runtime)
    assert Files.readAllBytes(runtime.resolve('config/terrain.json')) == content
    assert receipt.files == [entry + [bytes: content.length]]
    assert receipt.requestSha256 == HexFormat.of().formatHex(MessageDigest.getInstance('SHA-256').digest(Files.readAllBytes(request)))
    rejected { stage(request, runtime) } // no replacement of existing runtime configuration
    for (String unsafe : ['config/../escape.json', '../config/terrain.json', 'config//terrain.json', 'config\\terrain.json', 'C:/config/terrain.json']) {
        write([entry + [destination: unsafe]])
        rejected { stage(request, runtime) }
        write([entry + [path: unsafe]])
        rejected { stage(request, runtime) }
    }
    write([entry + [sha256: '0' * 64]])
    rejected { stage(request, runtime) }
    write([entry, entry])
    rejected { stage(request, runtime) }
    Files.write(config.resolve('large.json'), new byte[1024 * 1024 + 1])
    write([entry + [path: 'config/large.json', destination: 'config/large.json']])
    rejected { stage(request, runtime) }
    write([])
    assert stage(request, runtime).files == []
    println 'Verification runtime configuration: retained bytes, containment, uniqueness, size and fresh-file policy verified'
} finally {
    // Only this freshly owned temporary directory is released; all failed runtime evidence outside it is untouched.
    assert temporary.toRealPath().startsWith(project.resolve('build').toRealPath())
    assert temporary.toRealPath() != project.resolve('build').toRealPath()
    Files.walk(temporary).withCloseable { paths -> paths.sorted(Comparator.reverseOrder()).forEach { Files.delete(it) } }
}
