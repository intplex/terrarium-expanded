import groovy.json.JsonOutput
import groovy.json.JsonSlurper
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest

// Synthetic queued/interrupted capture receipts. No game or image is fabricated.
def projectRoot = new File(args ? args[0] : '.').canonicalFile
def fixtureRoot = new File(
    projectRoot,
    'build/visual-test-config/script-tests/finalizer/' + UUID.randomUUID()
).canonicalFile
Files.createDirectories(fixtureRoot.toPath())
def finalizeRequests = new GroovyShell(this.class.classLoader).evaluate(
    new File(projectRoot, 'scripts/visualtest/gradle/visual-review-finalizer.groovy')
)
def writeJson = { File path, Object value ->
    def temporary = path.toPath().resolveSibling(path.name + '.partial')
    Files.writeString(temporary, JsonOutput.prettyPrint(JsonOutput.toJson(value)))
    Files.move(
        temporary,
        path.toPath(),
        StandardCopyOption.ATOMIC_MOVE,
        StandardCopyOption.REPLACE_EXISTING
    )
}
def read = { File path -> new JsonSlurper().parse(path) }
def hash = { File path ->
    HexFormat.of().formatHex(
        MessageDigest.getInstance('SHA-256').digest(Files.readAllBytes(path.toPath()))
    )
}
def fixture = { String name ->
    def session = new File(fixtureRoot, 'capture-sessions/' + name)
    Files.createDirectories(session.toPath())
    writeJson(new File(session, 'request.json'), [
        schemaVersion: 1,
        requestId: name,
        captureId: name + '-image',
        parentRunId: 'parent'
    ])
    return session
}

def accepted = fixture('accepted')
writeJson(new File(accepted, 'receipt.json'), [
    terminal: false,
    status: 'incomplete',
    reasonCode: 'accepted',
    acceptedAt: '2026-12-12T00:00:00Z',
    image: [path: 'partial.png']
])
writeJson(new File(accepted, 'manifest.json'), [actualWorldTick: 123, partialObservation: true])

def passed = fixture('passed')
writeJson(new File(passed, 'receipt.json'), [
    terminal: true,
    status: 'passed',
    reasonCode: 'capture-complete',
    image: [path: 'real-evidence.png']
])
def originalHash = hash(new File(passed, 'receipt.json'))
def queued = fixture('queued')
def malformed = fixture('malformed')
Files.writeString(new File(malformed, 'request.json').toPath(), '{')
def corrupt = fixture('corrupt')
Files.writeString(new File(corrupt, 'receipt.json').toPath(), '{')

def session = [parentRunId: 'parent', activeTestId: 'test', state: 'stopped']
assert finalizeRequests(fixtureRoot, session, writeJson) == 4

def acceptedReceipt = read(new File(accepted, 'receipt.json'))
assert acceptedReceipt.status == 'incomplete' && acceptedReceipt.terminal == true &&
    acceptedReceipt.reasonCode == 'owning-process-exited'
assert acceptedReceipt.acceptedAt == '2026-12-12T00:00:00Z' &&
    !acceptedReceipt.containsKey('image')
assert read(new File(accepted, 'manifest.json')).actualWorldTick == 123
assert read(new File(accepted, 'manifest.json')).captureCompletionVerified == false
assert hash(new File(passed, 'receipt.json')) == originalHash
assert read(new File(queued, 'receipt.json')).status == 'unsupported' &&
    read(new File(queued, 'receipt.json')).reasonCode == 'session-stopped'
assert read(new File(malformed, 'receipt.json')).requested == null
assert new File(corrupt, 'receipt-invalid-before-finalize.json').text == '{'
assert finalizeRequests(fixtureRoot, session, writeJson) == 0

def failedQueued = fixture('failed-queued')
assert finalizeRequests(fixtureRoot, session + [state: 'failed'], writeJson) == 1
assert read(new File(failedQueued, 'receipt.json')).status == 'incomplete'

// Final launcher outcomes update the normal runtime report in place, including
// its machine-readable components. Captured evidence and initial reports stay
// byte-for-byte unchanged. These are synthetic HTML records, not game output.
int checks = 12
def check = { boolean condition ->
    assert condition
    checks++
}
def reportBinding = new Binding([
    rootProject: new Expando(file: { Object relative -> new File(projectRoot, relative.toString()) }),
    ext: [:]
])
new GroovyShell(this.class.classLoader, reportBinding).evaluate(
    new File(projectRoot, 'scripts/visualtest/gradle/visual-report.gradle')
)
def writeReport = reportBinding.getVariable('ext').writeVisualReport
def reportRoot = new File(fixtureRoot, 'report-refresh')
Files.createDirectories(new File(reportRoot, 'review-baseline').toPath())
def reportManifest = [runId: 'synthetic-report', scenarioId: 'fixture', status: 'passed',
    liveSaveCompleted: true, serverClosedNormally: true,
    captures: [[id: 'downward', usefulness: [status: 'usable']]]]
def reportResult = [status: 'passed', finishedAt: '2026-12-12T00:00:00Z', assertions: [],
    stages: [[id: 'generation', status: 'passed'], [id: 'capture', status: 'passed']]]
def initialMetadata = JsonOutput.toJson([manifest: reportManifest, results: reportResult,
    componentOutcomes: [[id: 'launcher', status: 'not-recorded']]])
String originalReport = '<!doctype html><html><body><h1>Runtime report</h1>' +
    '<p class="status passed">Status: passed</p>' +
    '<table><tbody id="component-outcomes"><tr><td>Owning launcher</td><td>not-recorded</td><td>Pending</td></tr></tbody></table>' +
    '<figure id="retained-map"><a href="images/surface.png">Original map</a></figure>' +
    '<script id="run-metadata" type="application/json">' + initialMetadata + '</script></body></html>'
def reportFile = new File(reportRoot, 'report.html')
Files.writeString(reportFile.toPath(), originalReport)
Files.writeString(new File(reportRoot, 'report.initial.html').toPath(), originalReport)
Files.writeString(new File(reportRoot, 'review-baseline/report.html').toPath(), originalReport)
def initialHash = hash(new File(reportRoot, 'report.initial.html'))
writeJson(new File(reportRoot, 'launch-status.json'), [status: 'success'])
writeReport(reportRoot, reportManifest, reportResult)
String refreshed = reportFile.getText('UTF-8')
check(refreshed.contains('<td>Owning launcher</td><td>success</td>'))
check(refreshed.contains('<figure id="retained-map"><a href="images/surface.png">Original map</a></figure>'))
check(hash(new File(reportRoot, 'report.initial.html')) == initialHash && hash(new File(reportRoot, 'review-baseline/report.html')) == initialHash)
check(read(new File(reportRoot, 'results.json')).componentOutcomes.find { it.id == 'launcher' }.status == 'success')
def embedded = new JsonSlurper().parseText((refreshed =~ /(?s)<script id="run-metadata" type="application\/json">(.*?)<\/script>/)[0][1])
check(embedded.componentOutcomes.find { it.id == 'launcher' }.status == 'success')
check(embedded.componentOutcomes.find { it.id == 'terrain-expectations' }.status == 'not-requested')
writeReport(reportRoot, reportManifest, reportResult)
check((reportFile.getText('UTF-8') =~ /id="component-outcomes"/).count == 1)

writeJson(new File(reportRoot, 'launch-status.json'), [status: 'failed'])
reportResult.status = 'failed'
reportResult.failedStage = 'capture'
reportResult.failure = [message: 'Unexpected <renderer> termination $1']
reportResult.termination = [reason: 'Owning process failed']
reportManifest.status = 'failed'
writeReport(reportRoot, reportManifest, reportResult)
refreshed = reportFile.getText('UTF-8')
check(refreshed.contains('<p class="status failed">Status: failed</p>'))
check(refreshed.contains('<td>Owning launcher</td><td>failed</td>'))
check(refreshed.contains('Unexpected &lt;renderer&gt; termination $1'))
check(refreshed.contains('<figure id="retained-map">') && !refreshed.contains('<renderer>'))

def fallbackRoot = new File(fixtureRoot, 'report-fallback')
Files.createDirectories(fallbackRoot.toPath())
writeJson(new File(fallbackRoot, 'launch-status.json'), [status: 'failed'])
def fallbackResult = [status: 'failed', failedStage: 'setup',
    failure: [message: 'Accepted EULA file was not available'],
    stages: [[id: 'setup', status: 'failed', reason: 'Accepted EULA file was not available']],
    assertions: [[id: 'terrain:example:0', status: 'failed', expected: 1, observed: 0]]]
writeReport(fallbackRoot, [runId: 'synthetic-fallback'], fallbackResult)
def fallbackHtml = new File(fallbackRoot, 'report.html').getText('UTF-8')
check(fallbackHtml.contains('<td>Setup</td><td>failed</td>'))
check(fallbackHtml.contains('Accepted EULA file was not available'))
check(fallbackHtml.contains('<td>Generation</td><td>incomplete</td>'))
check(fallbackHtml.contains('<td>terrain:example:0</td><td>failed</td><td>1</td><td>0</td>'))
check(read(new File(fallbackRoot, 'results.json')).componentOutcomes.find { it.id == 'launcher' }.status == 'failed')

def mapRoot = new File(fixtureRoot, 'map-only-fallback')
Files.createDirectories(mapRoot.toPath())
writeJson(new File(mapRoot, 'launch.json'), [evidence_mode: 'maps', screenshots_requested: false])
writeJson(new File(mapRoot, 'scenario.json'), [id: 'map-only', captures: [], expectations: []])
def mapResult = [status: 'failed', failedStage: 'setup', assertions: [], stages: [[id: 'setup', status: 'failed']]]
writeReport(mapRoot, [runId: 'synthetic-map'], mapResult)
def mapFallback = read(new File(mapRoot, 'results.json'))
check(mapFallback.stages.find { it.id == 'extraction' }.status == 'not-requested')
check(mapFallback.stages.find { it.id == 'assertions' }.status == 'not-requested')
check(mapFallback.componentOutcomes.find { it.id == 'capture-usefulness' }.status == 'not-requested')
check(!mapFallback.missingArtifacts.any { it.stage == 'extraction' || it.stage == 'capture' })
check(mapFallback.missingArtifacts.any { it.path == 'images/surface.png' })

def noCaptureRoot = new File(fixtureRoot, 'no-screenshot-fallback')
Files.createDirectories(noCaptureRoot.toPath())
writeJson(new File(noCaptureRoot, 'launch.json'), [evidence_mode: 'diagnostics', screenshots_requested: false])
writeJson(new File(noCaptureRoot, 'scenario.json'), [id: 'no-screenshots', captures: [[id: 'overview']]])
def noCaptureResult = [status: 'failed', failedStage: 'setup', assertions: [], stages: [[id: 'setup', status: 'failed']]]
writeReport(noCaptureRoot, [runId: 'synthetic-no-capture'], noCaptureResult)
check(!read(new File(noCaptureRoot, 'results.json')).missingArtifacts.any { it.stage == 'capture' })
check(read(new File(noCaptureRoot, 'results.json')).missingArtifacts.any { it.stage == 'extraction' })

writeJson(new File(fixtureRoot, 'results.json'), [
    status: 'passed',
    checks: checks,
    note: 'Standalone synthetic file finalization; no Minecraft process launched.'
])
println "${checks} finalizer checks passed. Fixtures: ${fixtureRoot}"
