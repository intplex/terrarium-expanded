// Unit checks for the version policy. Invoked by visualTestCompatibilityTest.
def projectRoot = new File(args ? args[0] : '.').canonicalFile
def evaluate = new GroovyShell(this.class.classLoader).evaluate(
    new File(projectRoot, 'scripts/visualtest/gradle/visual-test-support.groovy')
)
def previous = [
    minecraft_version: '1.21.11',
    fabric_loader_version: '0.18.5',
    fabric_api_version: '0.141.3+1.21.11',
    architectury_api_version: '19.0.1'
]
def validated = [
    minecraft_version: '1.21.1',
    fabric_loader_version: '0.18.5',
    fabric_api_version: '0.116.9+1.21.1',
    architectury_api_version: '13.0.8'
]
int checks = 0
def check = { condition ->
    assert condition
    checks++
}

def automatic = evaluate(validated, 'auto')
check(automatic.supported && automatic.enabled && automatic.requested == 'auto')
check(evaluate(validated, null).enabled)
check(evaluate(validated, 'true').enabled)

def disabled = evaluate(validated, 'false')
check(disabled.supported && !disabled.enabled)
check(disabled.reason.contains('explicitly disabled'))
check(evaluate(validated, ' TRUE ').enabled)

validated.each { key, value ->
    def different = new LinkedHashMap(validated)
    different[key] = key == 'minecraft_version' ? '1.21.11' : 'unvalidated'
    ['auto', 'true', 'false'].each { requested ->
        def result = evaluate(different, requested)
        check(!result.supported && !result.enabled)
        check(result.reason.contains(key) && result.reason.contains(different[key]))
    }
}

def missing = evaluate([:], 'auto')
check(!missing.supported && !missing.enabled && missing.reason.contains('<unset>'))
['', 'enabled', '1', 'yes'].each { value ->
    boolean failed = false
    try {
        evaluate(validated, value)
    } catch (IllegalArgumentException expected) {
        failed = true
    }
    check(failed)
}
check(evaluate(validated, 'auto').actualVersions == validated)

// The source branch's complete profile must not enable 1.21.1-specific code.
['auto', 'true', 'false'].each { requested ->
    def result = evaluate(previous, requested)
    check(!result.supported && !result.enabled && result.validatedVersions == validated)
}
println "Visual-test compatibility: ${checks} checks passed"
