import groovy.json.JsonOutput
import java.nio.channels.FileChannel
import java.nio.file.Files
import java.nio.file.StandardOpenOption

// File-publication checks, including a real Windows reader lock. No game starts.
def projectRoot = new File(args ? args[0] : '.').canonicalFile
def directory = new File(
    projectRoot,
    'build/visual-test-config/script-tests/publication/' + UUID.randomUUID()
).canonicalFile
Files.createDirectories(directory.toPath())
def publish = new GroovyShell(this.class.classLoader).evaluate(
    new File(projectRoot, 'scripts/visualtest/gradle/visual-atomic-publication.groovy')
)
def target = new File(directory, 'record.json')

publish(target, '{"generation":1}')
assert target.text == '{"generation":1}'
publish(target, '{"generation":2}')
assert target.text == '{"generation":2}'
int checks = 2

if (System.getProperty('os.name').toLowerCase().contains('windows')) {
    def noDelete = Class.forName('com.sun.nio.file.ExtendedOpenOption')
        .enumConstants.find { it.name() == 'NOSHARE_DELETE' }
    def reader = FileChannel.open(target.toPath(), [StandardOpenOption.READ, noDelete] as Set)
    def release = java.util.concurrent.CompletableFuture.runAsync {
        Thread.sleep(300)
        reader.close()
    }
    long start = System.nanoTime()
    publish(target, '{"generation":3}')
    release.join()
    assert (System.nanoTime() - start) / 1_000_000 >= 200
    assert target.text == '{"generation":3}'
    checks++
}

assert Files.list(directory.toPath()).withCloseable { paths ->
    paths.noneMatch { it.fileName.toString().endsWith('.partial') }
}
checks++
new File(directory, 'results.json').text = JsonOutput.prettyPrint(
    JsonOutput.toJson([checks: checks, passed: true])
)
println "$checks publication checks passed: $directory"
