import groovy.json.JsonSlurper

// Inspect only after the selected Minecraft JVM exits. A passed producer record
// is insufficient without matching identity, persistence and lifecycle evidence.
return { File directory, String runId, String requestedBackend, Map result, Map manifest ->
    def problems = []
    if (result?.status != 'passed' || manifest?.status != 'passed') {
        problems.add('Server result and manifest do not both report passed')
    }
    [results: result, manifest: manifest].each { name, record ->
        if (record?.runId != runId || record?.requestedBackend != requestedBackend || record?.resolvedBackend != 'server') {
            problems.add("${name} producer identity differs from the selected server launch")
        }
    }
    if (manifest?.expectedStartupFailure == true) {
        if (!(result?.assertions instanceof List) || !result.assertions.any {
                it.id == 'expected-configuration-failure' && it.status == 'passed'
            }) {
            problems.add('Expected startup failure lacks its successful configuration assertion')
        }
        return problems
    }
    if (manifest?.liveSaveCompleted != true) problems.add('Server save was not confirmed')
    if (manifest?.serverClosedNormally != true) problems.add('Server stop was not confirmed')
    ['shutdown.json', 'saved-settings.json'].each { name ->
        Map record
        try {
            def file = new File(directory, name)
            def parsed = file.isFile() ? new JsonSlurper().parse(file) : null
            record = parsed instanceof Map ? parsed : null
        } catch (Exception ignored) {
            record = null
        }
        if (record?.runId != runId || record?.requestedBackend != requestedBackend || record?.resolvedBackend != 'server') {
            problems.add("${name} is missing or has a different producer identity")
        }
        if (name == 'shutdown.json' && record?.status != 'stopped') problems.add('Orderly server shutdown receipt is missing')
        if (name == 'saved-settings.json' && record?.verified != true) problems.add('Saved settings verification is missing')
    }
    return problems
}
