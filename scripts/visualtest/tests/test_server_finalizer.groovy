import groovy.json.JsonOutput
import java.nio.file.Files

def projectRoot = new File(args ? args[0] : '.').canonicalFile
def fixture = new File(projectRoot, 'build/visual-test-config/script-tests/server-finalizer/' + UUID.randomUUID())
Files.createDirectories(fixture.toPath())
def verify = new GroovyShell(this.class.classLoader).evaluate(new File(projectRoot,
    'scripts/visualtest/gradle/visual-server-finalizer.groovy'))
def identity = [runId: 'owned-run', requestedBackend: 'auto', resolvedBackend: 'server']
def result = identity + [status: 'passed', assertions: []]
def manifest = identity + [status: 'passed', liveSaveCompleted: true, serverClosedNormally: true]
def write = { String name, Map value -> new File(fixture, name).text = JsonOutput.toJson(value) }
def check = { Map evidence -> verify(fixture, 'owned-run', 'auto', result, evidence) }
write('shutdown.json', identity + [status: 'stopped'])
write('saved-settings.json', identity + [verified: true])
assert check(manifest).isEmpty()
assert !check(manifest + [liveSaveCompleted: false]).isEmpty()
assert !check(manifest + [serverClosedNormally: false]).isEmpty()
assert !check(manifest + [runId: 'other']).isEmpty()
assert !check(manifest + [resolvedBackend: 'client']).isEmpty()
assert !check(manifest + [status: 'failed']).isEmpty()
write('shutdown.json', identity + [status: 'stopping'])
assert !check(manifest).isEmpty()
write('shutdown.json', identity + [status: 'stopped', runId: 'other'])
assert !check(manifest).isEmpty()
write('shutdown.json', identity + [status: 'stopped'])
write('saved-settings.json', identity + [verified: false])
assert !check(manifest).isEmpty()
new File(fixture, 'saved-settings.json').text = '{'
assert !check(manifest).isEmpty()
def expected = identity + [status: 'passed', expectedStartupFailure: true]
assert !check(expected).isEmpty()
result.assertions = [[id: 'expected-configuration-failure', status: 'passed']]
assert check(expected).isEmpty()
assert !verify(fixture, 'other', 'auto', result, expected).isEmpty()
assert !verify(fixture, 'owned-run', 'client', result, expected).isEmpty()
println "14 server finalizer checks passed. Fixtures: ${fixture}"
