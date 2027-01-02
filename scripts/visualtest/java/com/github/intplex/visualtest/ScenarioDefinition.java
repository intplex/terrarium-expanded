package com.github.intplex.visualtest;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;

import java.io.IOException;
import java.io.StringReader;
import java.math.BigDecimal;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.List;
import java.util.Set;
import java.util.zip.ZipFile;

/**
 * Validated orchestration request; player options continue to belong to the shipped player schema.
 */
final class ScenarioDefinition {
    static final String PRESET_PATH = "data/terrarium_expanded/worldgen/world_preset/earth.json";
    private static final String PLAYER_SCHEMA =
            "datapacks/server-earth/schema/earth-world-preset.schema.json";
    private final Path source;
    private final Path project;
    private final JsonObject request;
    private final Boolean structuresOverride;
    private final JsonObject preset;
    private final JsonObject primaryPreset;
    private final byte[] resolvedBytes;
    private final String effectivePresetSource;
    private final List<Pack> packs;
    private final List<String> order;

    private ScenarioDefinition(
            Path source,
            Path project,
            JsonObject request,
            Boolean structuresOverride,
            JsonObject preset,
            JsonObject primaryPreset,
            byte[] resolvedBytes,
            String effectivePresetSource,
            List<Pack> packs,
            List<String> order) {
        this.source = source;
        this.project = project;
        this.request = request;
        this.structuresOverride = structuresOverride;
        this.preset = preset;
        this.primaryPreset = primaryPreset;
        this.resolvedBytes = resolvedBytes;
        this.effectivePresetSource = effectivePresetSource;
        this.packs = List.copyOf(packs);
        this.order = List.copyOf(order);
    }

    static ScenarioDefinition load(Path source, Path projectRoot) throws IOException {
        return load(source, projectRoot, System.getProperty("terrarium.visualTest.structures"));
    }

    static ScenarioDefinition load(Path source, Path projectRoot, String structuresSetting)
            throws IOException {
        return load(source, projectRoot, structuresSetting, true);
    }

    /**
     * Resolve the same player preset without executing a template's Minecraft evidence requests.
     */
    static ScenarioDefinition loadPreview(Path source, Path projectRoot) throws IOException {
        return load(source, projectRoot, null, false);
    }

    private static ScenarioDefinition load(
            Path source, Path projectRoot, String structuresSetting, boolean validateEvidence)
            throws IOException {
        Path scenario = source.toAbsolutePath().normalize();
        Path project = projectRoot.toAbsolutePath().normalize();
        JsonObject request = readObject(scenario, "scenario-schema");
        JsonObject schema =
                readObject(
                        project.resolve("fabric/src/gametest/resources/scenario.schema.json"),
                        "infrastructure");
        validate(request, schema, "$", "scenario-schema");
        Boolean structuresOverride = null;
        if (structuresSetting != null) {
            if (!Set.of("true", "false").contains(structuresSetting)) {
                throw error("scenario-schema", "Structure override must be true or false");
            }
            structuresOverride = Boolean.valueOf(structuresSetting);
            request.getAsJsonObject("serverProperties")
                    .addProperty("generate-structures", structuresOverride);
        }
        if (validateEvidence) {
            validateEvidenceRequest(
                    request,
                    Boolean.getBoolean("terrarium.visualTest.mapOnly"),
                    Boolean.getBoolean("terrarium.visualTest.liveReview"),
                    Boolean.getBoolean("terrarium.visualTest.sourceProvenance"));
        } else {
            if (request.has("expectedStartupFailure")) {
                throw error(
                        "preview-unsupported",
                        "Preview cannot execute expected-startup-failure scenarios");
            }
            if (!request.getAsJsonArray("additionalDatapacks").isEmpty()) {
                throw error(
                        "preview-unsupported",
                        "Preview does not support additional datapacks or registry overrides");
            }
        }
        String seed = request.get("seed").getAsString();
        try {
            Long.parseLong(seed);
        } catch (NumberFormatException invalid) {
            throw error("scenario-schema", "$.seed must be a signed decimal 64-bit integer string");
        }
        JsonObject settings = request.getAsJsonObject("settings");
        boolean fromFile = settings.has("presetFile");
        if (fromFile == settings.has("base") || fromFile && settings.has("presetOverrides")) {
            throw error(
                    "scenario-schema",
                    "settings requires exactly one of base or presetFile; presetFile forbids overrides");
        }
        boolean bundled = !fromFile && "bundled".equals(settings.get("base").getAsString());
        if (bundled && settings.has("presetOverrides")) {
            throw error("scenario-schema", "settings.base=bundled forbids presetOverrides");
        }
        Path original =
                fromFile
                        ? relative(scenario, settings.get("presetFile").getAsString())
                        : project.resolve(
                                bundled
                                        ? "common/src/main/resources/" + PRESET_PATH
                                        : "datapacks/server-earth/" + PRESET_PATH);
        JsonObject preset = readObject(original, "player-schema");
        if (!fromFile && !bundled && settings.has("presetOverrides")) {
            merge(profile(preset), settings.getAsJsonObject("presetOverrides"));
        }
        JsonObject playerSchema = readObject(project.resolve(PLAYER_SCHEMA), "infrastructure");
        validate(preset, playerSchema, "$preset", "player-schema");
        validateProfile(profile(preset), bundled);
        JsonObject region = request.getAsJsonObject("region");
        if (region.has("blockBounds") == region.has("center")
                || region.has("center") != region.has("chunks")) {
            throw error("scenario-schema", "region requires center+chunks or blockBounds");
        }
        if (region.has("blockBounds")) {
            JsonObject bounds = region.getAsJsonObject("blockBounds");
            int width = bounds.get("maxXExclusive").getAsInt() - bounds.get("minX").getAsInt();
            int depth = bounds.get("maxZExclusive").getAsInt() - bounds.get("minZ").getAsInt();
            if (width < 1 || depth < 1 || width > 512 || depth > 512) {
                throw error(
                        "scenario-schema",
                        "blockBounds must be nonempty and at most 512 blocks in each direction");
            }
        }
        if (region.has("concurrency")
                && !"bounded-parallel".equals(region.get("requestOrder").getAsString())) {
            throw error(
                    "scenario-schema",
                    "region.concurrency applies only to bounded-parallel requestOrder");
        }
        Set<String> captureIds = new HashSet<>();
        if (request.has("rendererCalibration")
                && request.get("rendererCalibration").getAsBoolean()) {
            int width =
                    region.has("blockBounds")
                            ? region.getAsJsonObject("blockBounds").get("maxXExclusive").getAsInt()
                                    - region.getAsJsonObject("blockBounds").get("minX").getAsInt()
                            : region.getAsJsonObject("chunks").get("width").getAsInt() * 16;
            int depth =
                    region.has("blockBounds")
                            ? region.getAsJsonObject("blockBounds").get("maxZExclusive").getAsInt()
                                    - region.getAsJsonObject("blockBounds").get("minZ").getAsInt()
                            : region.getAsJsonObject("chunks").get("depth").getAsInt() * 16;
            if (region.get("haloChunks").getAsInt() < 1 || width > 496 || depth > 496) {
                throw error(
                        "scenario-schema",
                        "rendererCalibration requires haloChunks>=1 and interior extents<=496");
            }
        }
        for (JsonElement value : request.getAsJsonArray("expectations")) {
            JsonObject expectation = value.getAsJsonObject();
            if (expectation.has("min")
                            && expectation.get("min").getAsDouble()
                                    > expectation.get("max").getAsDouble()
                    || expectation.has("minY")
                            && expectation.get("minY").getAsInt()
                                    > expectation.get("maxY").getAsInt()) {
                throw error("scenario-schema", "Expectation minimum must not exceed maximum");
            }
        }
        for (JsonElement capture : request.getAsJsonArray("captures")) {
            JsonObject object = capture.getAsJsonObject();
            if (!captureIds.add(object.get("id").getAsString())) {
                throw error("scenario-schema", "Capture IDs must be unique");
            }
            if (object.has("y") == object.has("surfaceOffset")) {
                throw error(
                        "scenario-schema",
                        "Each capture requires exactly one of y or surfaceOffset");
            }
        }
        List<Pack> packs = new ArrayList<>();
        Set<String> ids = new HashSet<>();
        if (!bundled) {
            ids.add("server-earth");
            validateMetadata(
                    readObject(
                            project.resolve("datapacks/server-earth/pack.mcmeta"),
                            "pack-metadata"));
            packs.add(
                    new Pack(
                            "server-earth",
                            fromFile ? original : project.resolve("datapacks/server-earth"),
                            false,
                            fromFile ? "player-preset" : "starter",
                            fromFile
                                    ? FoundationFiles.sha256(original)
                                    : hashTree(project.resolve("datapacks/server-earth"))));
        }
        for (JsonElement item : request.getAsJsonArray("additionalDatapacks")) {
            JsonObject supplied = item.getAsJsonObject();
            String id = supplied.get("id").getAsString();
            if (id.equals("server-earth") || !ids.add(id)) {
                throw error("scenario-schema", "Duplicate/reserved datapack ID: " + id);
            }
            Path path = relative(scenario, supplied.get("path").getAsString());
            boolean zip =
                    Files.isRegularFile(path)
                            && path.getFileName()
                                    .toString()
                                    .toLowerCase(java.util.Locale.ROOT)
                                    .endsWith(".zip");
            JsonObject metadata;
            if (zip) {
                try (ZipFile archive = new ZipFile(path.toFile(), StandardCharsets.UTF_8)) {
                    var entry = archive.getEntry("pack.mcmeta");
                    if (entry == null) {
                        throw error(
                                "pack-metadata",
                                "ZIP datapack requires pack.mcmeta at archive root: " + path);
                    }
                    try (var input = archive.getInputStream(entry)) {
                        metadata =
                                parseObject(
                                        new String(input.readAllBytes(), StandardCharsets.UTF_8),
                                        "pack-metadata",
                                        path.toString());
                    }
                    // A supplied pack may alter vanilla height or priority, but may not introduce
                    // custom content.
                    var entries = archive.entries();
                    while (entries.hasMoreElements()) {
                        validateVanillaPackPath(entries.nextElement().getName());
                    }
                }
            } else if (Files.isDirectory(path)) {
                metadata = readObject(path.resolve("pack.mcmeta"), "pack-metadata");
                try (var entries = Files.walk(path)) {
                    for (Path entry : entries.toList()) {
                        rejectLink(entry);
                        validateVanillaPackPath(
                                path.relativize(entry).toString().replace('\\', '/'));
                    }
                }
            } else {
                throw error("pack-metadata", "Datapack path must be a folder or ZIP: " + path);
            }
            validateMetadata(metadata);
            packs.add(
                    new Pack(
                            id,
                            path,
                            zip,
                            "supplied",
                            zip ? FoundationFiles.sha256(path) : hashTree(path)));
        }
        List<String> order = new ArrayList<>();
        if (request.has("datapackOrder")) {
            for (JsonElement id : request.getAsJsonArray("datapackOrder")) {
                order.add(id.getAsString());
            }
            if (order.size() != ids.size()
                    || new HashSet<>(order).size() != order.size()
                    || !new HashSet<>(order).equals(ids)) {
                throw error(
                        "scenario-schema",
                        "datapackOrder must list every installed runner pack ID once, lower to higher priority");
            }
        } else {
            packs.forEach(pack -> order.add(pack.id()));
        }
        JsonObject primaryPreset = preset.deepCopy();
        byte[] resolvedBytes = bundled || fromFile ? Files.readAllBytes(original) : null;
        String effectivePresetSource = original.toString();
        for (String id : order) {
            if (id.equals("server-earth")) {
                preset = primaryPreset.deepCopy();
                resolvedBytes = fromFile ? Files.readAllBytes(original) : null;
                effectivePresetSource = original.toString();
                continue;
            }
            Pack pack =
                    packs.stream().filter(value -> value.id().equals(id)).findFirst().orElseThrow();
            byte[] override = null;
            if (pack.zip()) {
                try (ZipFile archive =
                        new ZipFile(pack.source().toFile(), StandardCharsets.UTF_8)) {
                    var entry = archive.getEntry(PRESET_PATH);
                    if (entry != null) {
                        try (var input = archive.getInputStream(entry)) {
                            override = input.readAllBytes();
                        }
                    }
                }
            } else if (Files.isRegularFile(pack.source().resolve(PRESET_PATH))) {
                override = Files.readAllBytes(pack.source().resolve(PRESET_PATH));
            }
            if (override != null) {
                if (bundled) {
                    throw error(
                            "scenario-schema",
                            "settings.base=bundled must observe the actual bundled Earth resource; use server-earth for preset-priority cases");
                }
                preset =
                        parseObject(
                                new String(override, StandardCharsets.UTF_8),
                                "player-schema",
                                pack.source() + "/" + PRESET_PATH);
                validate(preset, playerSchema, "$preset[" + id + "]", "player-schema");
                validateProfile(profile(preset), false);
                resolvedBytes = override;
                effectivePresetSource = pack.source() + (pack.zip() ? "!/" : "/") + PRESET_PATH;
            }
        }
        return new ScenarioDefinition(
                scenario,
                project,
                request,
                structuresOverride,
                preset,
                primaryPreset,
                resolvedBytes,
                effectivePresetSource,
                packs,
                order);
    }

    /**
     * Map-only runs omit diagnostics deliberately; incompatible requests must not disappear
     * silently.
     */
    static void validateEvidenceRequest(
            JsonObject request, boolean mapOnly, boolean liveReview, boolean sourceProvenance) {
        if (!mapOnly) {
            if (request.getAsJsonArray("expectations").isEmpty()) {
                throw error(
                        "scenario-schema",
                        "Diagnostic scenarios require at least one explicit expectation");
            }
            return;
        }
        if (!request.getAsJsonArray("captures").isEmpty()
                || !request.getAsJsonArray("expectations").isEmpty()) {
            throw error(
                    "scenario-schema",
                    "Map-only scenarios require empty captures and expectations arrays; use a diagnostic run for those observations");
        }
        if (liveReview
                || sourceProvenance
                || request.has("rendererCalibration")
                        && request.get("rendererCalibration").getAsBoolean()) {
            throw error(
                    "scenario-schema",
                    "Map-only runs do not support live review, source-provenance replay or renderer calibration");
        }
    }

    String id() {
        return request.get("id").getAsString();
    }

    String seed() {
        return request.get("seed").getAsString();
    }

    long seedLong() {
        return Long.parseLong(seed());
    }

    JsonObject request() {
        return request.deepCopy();
    }

    JsonObject resolvedPreset() {
        return preset.deepCopy();
    }

    byte[] resolvedPresetBytes() {
        return resolvedBytes == null
                ? (new GsonBuilder().setPrettyPrinting().create().toJson(preset) + "\n")
                        .getBytes(StandardCharsets.UTF_8)
                : resolvedBytes.clone();
    }

    String effectivePresetSource() {
        return effectivePresetSource;
    }

    boolean bundled() {
        return request.getAsJsonObject("settings").has("base")
                && "bundled".equals(request.getAsJsonObject("settings").get("base").getAsString());
    }

    JsonObject region() {
        return request.getAsJsonObject("region").deepCopy();
    }

    JsonArray captures() {
        return request.getAsJsonArray("captures").deepCopy();
    }

    JsonObject serverProperties() {
        return request.getAsJsonObject("serverProperties").deepCopy();
    }

    JsonObject expectedFailure() {
        return request.has("expectedStartupFailure")
                ? request.getAsJsonObject("expectedStartupFailure").deepCopy()
                : null;
    }

    List<Pack> datapacks() {
        return packs;
    }

    List<String> datapackOrder() {
        return order;
    }

    Path source() {
        return source;
    }

    static JsonObject readExpectedFailure(Path source) throws IOException {
        JsonObject raw = readObject(source, "scenario-schema");
        if (!raw.has("expectedStartupFailure")) {
            return null;
        }
        JsonElement expected = raw.get("expectedStartupFailure");
        if (!expected.isJsonObject()) {
            throw error("scenario-schema", "expectedStartupFailure must be an object");
        }
        JsonObject result = expected.getAsJsonObject();
        if (!result.keySet().equals(Set.of("stage", "code", "messageContains"))
                || !result.get("stage").isJsonPrimitive()
                || !result.get("stage").getAsJsonPrimitive().isString()
                || !"schema".equals(result.get("stage").getAsString())
                || !result.get("code").isJsonPrimitive()
                || !result.get("code").getAsJsonPrimitive().isString()
                || !Set.of("player-schema", "scenario-schema", "pack-metadata")
                        .contains(result.get("code").getAsString())
                || !result.get("messageContains").isJsonPrimitive()
                || !result.get("messageContains").getAsJsonPrimitive().isString()
                || result.get("messageContains").getAsString().isBlank()
                || result.get("messageContains").getAsString().length() > 512) {
            throw error(
                    "scenario-schema",
                    "expectedStartupFailure requires stage=schema, a recognized configuration code and nonblank messageContains (at most 512 characters)");
        }
        return result.deepCopy();
    }

    static boolean matchesExpectedFailure(JsonObject expected, ConfigurationException failure) {
        return expected != null
                && "schema".equals(expected.get("stage").getAsString())
                && expected.get("code").getAsString().equals(failure.code())
                && failure.getMessage() != null
                && failure.getMessage().contains(expected.get("messageContains").getAsString());
    }

    /** Archive editable inputs outside fresh-world deletion; never modify a source pack. */
    void stage(Path runDirectory) throws IOException {
        Path configuration = Files.createDirectories(runDirectory.resolve("configuration"));
        Path archivedScenario = runDirectory.resolve("scenario.json");
        if (Files.exists(archivedScenario)) {
            if (!FoundationFiles.sha256(source).equals(FoundationFiles.sha256(archivedScenario))) {
                throw new IOException("Archived scenario does not match the validated request");
            }
        } else {
            Files.copy(source, archivedScenario);
        }
        if (structuresOverride != null) {
            Files.copy(archivedScenario, runDirectory.resolve("scenario.requested.json"));
            FoundationFiles.writeRecord(archivedScenario, request);
        }
        if (resolvedBytes != null) {
            Files.write(configuration.resolve("resolved-earth-preset.json"), resolvedBytes);
        } else {
            FoundationFiles.writeRecord(
                    configuration.resolve("resolved-earth-preset.json"), preset);
        }
        Path packRoot = Files.createDirectories(configuration.resolve("datapack"));
        for (Pack pack : packs) {
            Path target = packRoot.resolve(pack.id() + (pack.zip() ? ".zip" : ""));
            if (pack.id().equals("server-earth")) {
                copyTree(project.resolve("datapacks/server-earth"), target);
                Path targetPreset = target.resolve(PRESET_PATH);
                // Preserve a supplied complete preset byte for byte, including dimensions and
                // schema reference.
                if (pack.origin().equals("player-preset")) {
                    Files.copy(
                            pack.source(),
                            targetPreset,
                            java.nio.file.StandardCopyOption.REPLACE_EXISTING);
                } else {
                    FoundationFiles.writeRecord(targetPreset, primaryPreset);
                }
            } else if (pack.zip()) {
                Files.copy(pack.source(), target);
            } else {
                copyTree(pack.source(), target);
            }
        }
        JsonObject identity = new JsonObject();
        identity.addProperty(
                "kind",
                bundled()
                        ? "bundled-resource"
                        : request.getAsJsonObject("settings").has("presetFile")
                                ? "player-preset"
                                : "server-earth-overrides");
        identity.addProperty("scenario_source", source.toString());
        identity.addProperty(
                "requested_scenario_sha256",
                FoundationFiles.sha256(
                        structuresOverride == null
                                ? archivedScenario
                                : runDirectory.resolve("scenario.requested.json")));
        identity.addProperty("effective_scenario_sha256", FoundationFiles.sha256(archivedScenario));
        if (structuresOverride != null) {
            identity.addProperty("structures_override", structuresOverride);
        }
        identity.addProperty("effective_preset_source", effectivePresetSource);
        identity.addProperty(
                "resolved_preset_sha256",
                FoundationFiles.sha256(configuration.resolve("resolved-earth-preset.json")));
        JsonArray packRecords = new JsonArray();
        for (StagedPack pack : stagedPacks(runDirectory)) {
            JsonObject record = new JsonObject();
            record.addProperty("id", pack.id());
            record.addProperty("enabled_id", pack.enabledId());
            record.addProperty(
                    "path", runDirectory.relativize(pack.path()).toString().replace('\\', '/'));
            record.addProperty(
                    "sha256",
                    Files.isDirectory(pack.path())
                            ? hashTree(pack.path())
                            : FoundationFiles.sha256(pack.path()));
            Pack original =
                    packs.stream()
                            .filter(value -> value.id().equals(pack.id()))
                            .findFirst()
                            .orElseThrow();
            record.addProperty("source_sha256", original.sha256());
            record.addProperty("source", original.source().toString());
            record.addProperty("origin", original.origin());
            packRecords.add(record);
        }
        identity.add("packs", packRecords);
        FoundationFiles.writeRecord(configuration.resolve("source-identity.json"), identity);
    }

    List<StagedPack> stagedPacks(Path runDirectory) {
        List<StagedPack> staged = new ArrayList<>();
        for (String id : order) {
            Pack pack =
                    packs.stream().filter(value -> value.id().equals(id)).findFirst().orElseThrow();
            String name = id + (pack.zip() ? ".zip" : "");
            staged.add(
                    new StagedPack(
                            id,
                            runDirectory.resolve("configuration/datapack").resolve(name),
                            "file/" + name));
        }
        return List.copyOf(staged);
    }

    static JsonObject profile(JsonObject preset) {
        try {
            return preset.getAsJsonObject("dimensions")
                    .getAsJsonObject("minecraft:overworld")
                    .getAsJsonObject("generator")
                    .getAsJsonObject("biome_source");
        } catch (RuntimeException malformed) {
            throw error(
                    "player-schema",
                    "Preset must contain dimensions.minecraft:overworld.generator.biome_source");
        }
    }

    private static void validateProfile(JsonObject profile, boolean bundled) {
        String integration =
                profile.has("biome_integration")
                        ? profile.get("biome_integration").getAsString()
                        : "auto";
        if (!(bundled && integration.equals("auto")) && !integration.equals("vanilla")) {
            throw error(
                    "out-of-scope",
                    "This runner accepts bundled auto or explicit vanilla integration; production integration '"
                            + integration
                            + "' is outside this suite");
        }
        int floor = integerOr(profile, "ocean_floor_y", 0);
        int sea = integerOr(profile, "sea_level", 63);
        int mountain = integerOr(profile, "max_mountain_y", 256);
        if (!(floor < sea && sea < mountain)) {
            throw error("player-schema", "Expected ocean_floor_y < sea_level < max_mountain_y");
        }
    }

    private static int integerOr(JsonObject object, String key, int fallback) {
        return object.has(key) ? object.get(key).getAsInt() : fallback;
    }

    private static void merge(JsonObject base, JsonObject overrides) {
        for (var entry : overrides.entrySet()) {
            if (entry.getValue().isJsonObject()
                    && base.has(entry.getKey())
                    && base.get(entry.getKey()).isJsonObject()) {
                merge(base.getAsJsonObject(entry.getKey()), entry.getValue().getAsJsonObject());
            } else {
                base.add(entry.getKey(), entry.getValue().deepCopy());
            }
        }
    }

    /**
     * Implements the schema keywords used by our two checked-in contracts, without a second option
     * list.
     */
    static void validate(JsonElement value, JsonObject schema, String path, String code) {
        if (schema.has("oneOf")) {
            int matches = 0;
            for (JsonElement option : schema.getAsJsonArray("oneOf")) {
                try {
                    validate(value, option.getAsJsonObject(), path, code);
                    matches++;
                } catch (ConfigurationException ignored) {
                }
            }
            if (matches != 1) {
                throw error(code, path + " must match exactly one supported schema alternative");
            }
        }
        if (schema.has("type")) {
            String type = schema.get("type").getAsString();
            boolean valid =
                    switch (type) {
                        case "object" -> value.isJsonObject();
                        case "array" -> value.isJsonArray();
                        case "string" ->
                                value.isJsonPrimitive() && value.getAsJsonPrimitive().isString();
                        case "boolean" ->
                                value.isJsonPrimitive() && value.getAsJsonPrimitive().isBoolean();
                        case "number" ->
                                value.isJsonPrimitive()
                                        && value.getAsJsonPrimitive().isNumber()
                                        && finiteDecimal(value);
                        case "integer" ->
                                value.isJsonPrimitive()
                                        && value.getAsJsonPrimitive().isNumber()
                                        && finiteDecimal(value)
                                        && value.getAsBigDecimal().stripTrailingZeros().scale()
                                                <= 0;
                        default ->
                                throw new IllegalStateException(
                                        "Unsupported contract schema type: " + type);
                    };
            if (!valid) {
                throw error(code, path + " requires " + type);
            }
        }
        if (schema.has("const") && !schema.get("const").equals(value)) {
            throw error(code, path + " must equal " + schema.get("const"));
        }
        if (schema.has("enum")) {
            boolean found = false;
            for (JsonElement option : schema.getAsJsonArray("enum")) {
                if (option.equals(value)) {
                    found = true;
                }
            }
            if (!found) {
                throw error(code, path + " is not one of " + schema.get("enum"));
            }
        }
        if (value.isJsonObject()) {
            JsonObject object = value.getAsJsonObject();
            if (schema.has("required")) {
                for (JsonElement required : schema.getAsJsonArray("required")) {
                    if (!object.has(required.getAsString())) {
                        throw error(code, path + "." + required.getAsString() + " is required");
                    }
                }
            }
            JsonObject properties =
                    schema.has("properties")
                            ? schema.getAsJsonObject("properties")
                            : new JsonObject();
            for (var entry : object.entrySet()) {
                if (properties.has(entry.getKey())) {
                    validate(
                            entry.getValue(),
                            properties.getAsJsonObject(entry.getKey()),
                            path + "." + entry.getKey(),
                            code);
                } else if (schema.has("additionalProperties")
                        && !schema.get("additionalProperties").getAsBoolean()) {
                    throw error(code, "Unknown key " + path + "." + entry.getKey());
                }
            }
        } else if (value.isJsonArray()) {
            int size = value.getAsJsonArray().size();
            if (schema.has("minItems") && size < schema.get("minItems").getAsInt()) {
                throw error(code, path + " requires more items");
            }
            if (schema.has("maxItems") && size > schema.get("maxItems").getAsInt()) {
                throw error(code, path + " has too many items");
            }
            if (schema.has("items")) {
                for (int i = 0; i < size; i++) {
                    validate(
                            value.getAsJsonArray().get(i),
                            schema.getAsJsonObject("items"),
                            path + "[" + i + "]",
                            code);
                }
            }
        } else if (value.isJsonPrimitive() && value.getAsJsonPrimitive().isString()) {
            String string = value.getAsString();
            if (schema.has("minLength") && string.length() < schema.get("minLength").getAsInt()) {
                throw error(code, path + " must not be empty");
            }
            if (schema.has("maxLength") && string.length() > schema.get("maxLength").getAsInt()) {
                throw error(code, path + " exceeds maximum length");
            }
            if (schema.has("pattern") && !string.matches(schema.get("pattern").getAsString())) {
                throw error(code, path + " has invalid format");
            }
            if (schema.has("format") && "uri".equals(schema.get("format").getAsString())) {
                try {
                    URI uri = URI.create(string);
                    if (!uri.isAbsolute()
                            || uri.getHost() == null
                            || !("http".equals(uri.getScheme())
                                    || "https".equals(uri.getScheme()))) {
                        throw new IllegalArgumentException();
                    }
                } catch (IllegalArgumentException invalid) {
                    throw error(code, path + " requires an absolute HTTP(S) endpoint");
                }
            }
        } else if (value.isJsonPrimitive() && value.getAsJsonPrimitive().isNumber()) {
            BigDecimal number = value.getAsBigDecimal();
            if (schema.has("minimum")
                    && number.compareTo(schema.get("minimum").getAsBigDecimal()) < 0) {
                throw error(code, path + " is below minimum " + schema.get("minimum"));
            }
            if (schema.has("maximum")
                    && number.compareTo(schema.get("maximum").getAsBigDecimal()) > 0) {
                throw error(code, path + " exceeds maximum " + schema.get("maximum"));
            }
        }
    }

    private static boolean finiteDecimal(JsonElement value) {
        try {
            // Parse for validation; non-finite numbers cannot be represented as BigDecimal.
            var unused = value.getAsBigDecimal();
            return true;
        } catch (NumberFormatException invalid) {
            return false;
        }
    }

    private static void validateMetadata(JsonObject metadata) {
        if (!metadata.has("pack") || !metadata.get("pack").isJsonObject()) {
            throw error("pack-metadata", "pack.mcmeta requires pack object");
        }
        JsonObject pack = metadata.getAsJsonObject("pack");
        JsonArray version = new JsonArray();
        version.add(94);
        version.add(1);
        if (!version.equals(pack.get("min_format"))
                || !version.equals(pack.get("max_format"))
                || !pack.has("description")) {
            throw error(
                    "pack-metadata",
                    "Test packs must declare min_format/max_format [94,1] and description for Minecraft 1.21.11");
        }
    }

    private static void validateVanillaPackPath(String name) {
        if (name.startsWith("/")
                || name.contains("../")
                || name.indexOf('\\') >= 0
                || name.contains(":")) {
            throw error("pack-metadata", "Unsafe datapack archive path: " + name);
        }
        if (!name.startsWith("data/")) {
            return;
        }
        String[] parts = name.split("/");
        if (parts.length < 2) {
            return;
        }
        if (!Set.of("minecraft", "terrarium_expanded").contains(parts[1])) {
            throw error(
                    "out-of-scope",
                    "Additional datapack namespaces are limited to minecraft and terrarium_expanded: "
                            + name);
        }
        String clean = name.endsWith("/") ? name.substring(0, name.length() - 1) : name;
        String heightRoot = "data/minecraft/dimension_type";
        if (PRESET_PATH.startsWith(clean + "/")
                || clean.equals(PRESET_PATH)
                || heightRoot.startsWith(clean + "/")
                || clean.equals(heightRoot)
                || clean.startsWith(heightRoot + "/")) {
            return;
        }
        throw error(
                "out-of-scope",
                "Additional packs may test vanilla dimension height or Earth preset priority, not replace content: "
                        + name);
    }

    static String hashTree(Path root) throws IOException {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try (var files = Files.walk(root)) {
                for (Path path :
                        files.sorted(
                                        Comparator.comparing(value ->
                                                root.relativize(value)
                                                        .toString()
                                                        .replace('\\', '/')))
                                .toList()) {
                    rejectLink(path);
                    if (!Files.isRegularFile(path)) {
                        continue;
                    }
                    digest.update(
                            root.relativize(path)
                                    .toString()
                                    .replace('\\', '/')
                                    .getBytes(StandardCharsets.UTF_8));
                    digest.update((byte) 0);
                    digest.update(FoundationFiles.sha256(path).getBytes(StandardCharsets.US_ASCII));
                    digest.update((byte) '\n');
                }
            }
            return HexFormat.of().formatHex(digest.digest());
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    private static void copyTree(Path source, Path destination) throws IOException {
        if (Files.exists(destination, LinkOption.NOFOLLOW_LINKS)) {
            throw new IOException("Refusing to replace staged datapack: " + destination);
        }
        try (var files = Files.walk(source)) {
            for (Path entry : files.toList()) {
                rejectLink(entry);
                Path target = destination.resolve(source.relativize(entry));
                if (Files.isDirectory(entry)) {
                    Files.createDirectories(target);
                } else {
                    Files.copy(entry, target);
                }
            }
        }
    }

    private static void rejectLink(Path path) throws IOException {
        if (!path.toRealPath().equals(path.toAbsolutePath().normalize())) {
            throw new IOException("Datapacks must not contain redirected paths: " + path);
        }
    }

    private static Path relative(Path scenario, String child) {
        return scenario.toAbsolutePath().getParent().resolve(child).normalize();
    }

    private static JsonObject readObject(Path path, String code) throws IOException {
        return parseObject(Files.readString(path), code, path.toString());
    }

    private static JsonObject parseObject(String source, String code, String identity) {
        try {
            JsonReader reader = new JsonReader(new StringReader(source));
            reader.setStrictness(com.google.gson.Strictness.STRICT);
            JsonElement element = readJson(reader);
            if (reader.peek() != JsonToken.END_DOCUMENT) {
                throw error(code, "Trailing JSON in " + identity);
            }
            if (!element.isJsonObject()) {
                throw error(code, identity + " requires a JSON object");
            }
            return element.getAsJsonObject();
        } catch (IOException | IllegalStateException | NumberFormatException invalid) {
            throw error(code, "Invalid JSON in " + identity + ": " + invalid.getMessage());
        }
    }

    private static JsonElement readJson(JsonReader reader) throws IOException {
        return switch (reader.peek()) {
            case BEGIN_OBJECT -> {
                reader.beginObject();
                JsonObject object = new JsonObject();
                while (reader.hasNext()) {
                    String name = reader.nextName();
                    if (object.has(name)) {
                        throw new IOException("Duplicate JSON key: " + name);
                    }
                    object.add(name, readJson(reader));
                }
                reader.endObject();
                yield object;
            }
            case BEGIN_ARRAY -> {
                reader.beginArray();
                JsonArray array = new JsonArray();
                while (reader.hasNext()) {
                    array.add(readJson(reader));
                }
                reader.endArray();
                yield array;
            }
            case STRING -> new JsonPrimitive(reader.nextString());
            case NUMBER -> new JsonPrimitive(new BigDecimal(reader.nextString()));
            case BOOLEAN -> new JsonPrimitive(reader.nextBoolean());
            case NULL -> {
                reader.nextNull();
                yield JsonNull.INSTANCE;
            }
            default -> throw new IOException("Unexpected JSON token " + reader.peek());
        };
    }

    private static ConfigurationException error(String code, String message) {
        return new ConfigurationException(code, message);
    }

    record Pack(String id, Path source, boolean zip, String origin, String sha256) {}

    record StagedPack(String id, Path path, String enabledId) {}

    static final class ConfigurationException extends IllegalArgumentException {
        private final String code;

        ConfigurationException(String code, String message) {
            super(message);
            this.code = code;
        }

        String code() {
            return code;
        }
    }
}
