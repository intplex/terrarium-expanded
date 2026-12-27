// Version policy used before any version-specific client GameTest API is read.
// Execution still requires Java and source data, an accepted EULA for worlds,
// and a desktop only for client observations.
return { Map actualVersions, Object requestedValue ->
    String requested = requestedValue == null
        ? 'auto'
        : requestedValue.toString().trim().toLowerCase(Locale.ROOT)
    if (!(requested in ['auto', 'true', 'false'])) {
        throw new IllegalArgumentException('visualTests must be auto, true or false')
    }

    Map validated = [
        minecraft_version: '1.21.11',
        fabric_loader_version: '0.18.5',
        fabric_api_version: '0.141.3+1.21.11',
        architectury_api_version: '19.0.1'
    ]
    Map actual = validated.collectEntries { key, ignored ->
        [(key): actualVersions[key]?.toString()]
    }
    Map differences = validated.findAll { key, version -> actual[key] != version }
    boolean supported = differences.isEmpty()
    boolean enabled = supported && requested != 'false'

    String reason
    if (!supported) {
        def mismatches = differences.collect { key, version ->
            "${key}=${actual[key] ?: '<unset>'} (validated ${version})"
        }
        reason = 'Unsupported visual-test runtime: ' + mismatches.join(', ')
    } else if (requested == 'false') {
        reason = 'Visual tests explicitly disabled by -PvisualTests=false'
    } else {
        reason = 'Validated Fabric 1.21.11 visual-test runtime'
    }

    return [
        schemaVersion: 1,
        requested: requested,
        supported: supported,
        enabled: enabled,
        actualVersions: actual,
        validatedVersions: validated,
        reason: reason
    ]
}
