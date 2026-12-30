// Version policy for the standalone worker and headless Fabric server only.
// Execution still requires Java and source data, and an accepted EULA for worlds.
return { Map actualVersions, Object requestedValue ->
    String requested = requestedValue == null
        ? 'auto'
        : requestedValue.toString().trim().toLowerCase(Locale.ROOT)
    if (!(requested in ['auto', 'true', 'false'])) {
        throw new IllegalArgumentException('visualTests must be auto, true or false')
    }

    Map validated = [
        minecraft_version: '1.21.1',
        fabric_loader_version: '0.18.5',
        fabric_api_version: '0.116.9+1.21.1',
        architectury_api_version: '13.0.8'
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
        reason = 'Validated Minecraft 1.21.1 standalone preview and Fabric server profile'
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
