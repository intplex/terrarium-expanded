import groovy.json.JsonOutput
import groovy.json.JsonSlurper
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest

def root = new File('build/visual-test-config/stage4-finalizer-tests/' + UUID.randomUUID()).canonicalFile
Files.createDirectories(root.toPath())
def finalizeRequests = new GroovyShell(this.class.classLoader).evaluate(new File('gradle/visual-review-finalizer.groovy'))
def writeJson = { File path, Object value ->
    def temporary = path.toPath().resolveSibling(path.name + '.partial')
    Files.writeString(temporary, JsonOutput.prettyPrint(JsonOutput.toJson(value)))
    Files.move(temporary, path.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
}
def read = { File path -> new JsonSlurper().parse(path) }
def hash = { File path -> HexFormat.of().formatHex(MessageDigest.getInstance('SHA-256').digest(Files.readAllBytes(path.toPath()))) }
def fixture = { String name ->
    def session = new File(root, 'capture-sessions/' + name)
    Files.createDirectories(session.toPath())
    writeJson(new File(session, 'request.json'), [schemaVersion: 1, requestId: name, captureId: name + '-image', parentRunId: 'parent'])
    return session
}
def accepted = fixture('accepted')
writeJson(new File(accepted, 'receipt.json'), [terminal: false, status: 'incomplete', reasonCode: 'accepted', acceptedAt: '2026-12-12T00:00:00Z', image: [path: 'partial.png']])
writeJson(new File(accepted, 'manifest.json'), [actualWorldTick: 123, partialObservation: true])
def passed = fixture('passed')
writeJson(new File(passed, 'receipt.json'), [terminal: true, status: 'passed', reasonCode: 'capture-complete', image: [path: 'real-evidence.png']])
def originalHash = hash(new File(passed, 'receipt.json'))
def queued = fixture('queued')
def malformed = fixture('malformed')
Files.writeString(new File(malformed, 'request.json').toPath(), '{')
def corrupt = fixture('corrupt')
Files.writeString(new File(corrupt, 'receipt.json').toPath(), '{')
def session = [parentRunId: 'parent', activeTestId: 'test', state: 'stopped']
assert finalizeRequests(root, session, writeJson) == 4
def acceptedReceipt = read(new File(accepted, 'receipt.json'))
assert acceptedReceipt.status == 'incomplete' && acceptedReceipt.terminal == true && acceptedReceipt.reasonCode == 'owning-process-exited'
assert acceptedReceipt.acceptedAt == '2026-12-12T00:00:00Z' && !acceptedReceipt.containsKey('image')
assert read(new File(accepted, 'manifest.json')).actualWorldTick == 123
assert read(new File(accepted, 'manifest.json')).captureCompletionVerified == false
assert hash(new File(passed, 'receipt.json')) == originalHash
assert read(new File(queued, 'receipt.json')).status == 'unsupported' && read(new File(queued, 'receipt.json')).reasonCode == 'session-stopped'
assert read(new File(malformed, 'receipt.json')).requested == null
assert new File(corrupt, 'receipt-invalid-before-finalize.json').text == '{'
assert finalizeRequests(root, session, writeJson) == 0
def failedQueued = fixture('failed-queued')
assert finalizeRequests(root, session + [state: 'failed'], writeJson) == 1
assert read(new File(failedQueued, 'receipt.json')).status == 'incomplete'
writeJson(new File(root, 'results.json'), [status: 'passed', checks: 12, note: 'Standalone Groovy file finalization; no Gradle or Minecraft process launched.'])
println "12 finalizer checks passed. Fixtures: ${root}"
