package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

class ScenarioDefinitionTest {
    @TempDir Path temporary;
    private final Path project = projectRoot();

    @Test
    void screenshotsAreOptionalButDiagnosticExpectationsRemainExplicit() throws IOException {
        JsonObject input = request("bundled-defaults");
        input.add("captures", new JsonArray());
        assertDoesNotThrow(() -> load(input));
        input.add("expectations", new JsonArray());
        assertCode("scenario-schema", input);
    }

    @Test
    void mapOnlyRejectsRequestsForSkippedEvidenceInsteadOfSilentlyIgnoringThem()
            throws IOException {
        JsonObject input = request("bundled-defaults");
        input.add("captures", new JsonArray());
        input.add("expectations", new JsonArray());
        assertDoesNotThrow(
                () -> ScenarioDefinition.validateEvidenceRequest(input, true, false, false));
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.validateEvidenceRequest(input, true, true, false));
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.validateEvidenceRequest(input, true, false, true));
        input.addProperty("rendererCalibration", true);
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.validateEvidenceRequest(input, true, false, false));
        input.remove("rendererCalibration");
        input.add("captures", request("bundled-defaults").get("captures"));
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.validateEvidenceRequest(input, true, false, false));
        input.add("captures", new JsonArray());
        input.add("expectations", request("bundled-defaults").get("expectations"));
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.validateEvidenceRequest(input, true, false, false));
    }

    @Test
    void calibrationRequiresRoomInsideAnExplicitGeneratedHalo() throws IOException {
        JsonObject input = request("bundled-defaults");
        input.addProperty("rendererCalibration", true);
        assertDoesNotThrow(() -> load(input));
        input.getAsJsonObject("region").addProperty("haloChunks", 0);
        assertCode("scenario-schema", input);
        input.getAsJsonObject("region").addProperty("haloChunks", 2);
        input.getAsJsonObject("region").getAsJsonObject("chunks").addProperty("width", 32);
        assertCode("scenario-schema", input);
    }

    @Test
    void structureOverrideArchivesRequestedAndEffectiveInputsWithoutEditingSource()
            throws IOException {
        for (boolean enabled : List.of(true, false)) {
            JsonObject input = request("bundled-defaults");
            input.getAsJsonObject("serverProperties").addProperty("generate-structures", !enabled);
            String original = "\n" + input + "\n";
            Path source =
                    Files.writeString(
                            temporary.resolve("structures-" + enabled + ".json"), original);
            ScenarioDefinition scenario =
                    ScenarioDefinition.load(source, project, Boolean.toString(enabled));
            assertEquals(
                    enabled, scenario.serverProperties().get("generate-structures").getAsBoolean());
            Path run = Files.createDirectory(temporary.resolve("run-" + enabled));
            Files.copy(source, run.resolve("scenario.json"));
            scenario.stage(run);
            assertEquals(original, Files.readString(source));
            assertEquals(original, Files.readString(run.resolve("scenario.requested.json")));
            JsonObject effective =
                    JsonParser.parseString(Files.readString(run.resolve("scenario.json")))
                            .getAsJsonObject();
            assertEquals(
                    enabled,
                    effective
                            .getAsJsonObject("serverProperties")
                            .get("generate-structures")
                            .getAsBoolean());
            JsonObject identity =
                    JsonParser.parseString(
                                    Files.readString(
                                            run.resolve("configuration/source-identity.json")))
                            .getAsJsonObject();
            assertEquals(enabled, identity.get("structures_override").getAsBoolean());
            assertEquals(
                    FoundationFiles.sha256(source),
                    identity.get("requested_scenario_sha256").getAsString());
            assertEquals(
                    FoundationFiles.sha256(run.resolve("scenario.json")),
                    identity.get("effective_scenario_sha256").getAsString());
        }
    }

    @Test
    void structureOverrideIsStrictAndDoesNotConcealMalformedScenarioSettings() throws IOException {
        Path source =
                Files.writeString(
                        temporary.resolve("structures.json"),
                        request("bundled-defaults").toString());
        for (String value : List.of("on", "off", "TRUE", "", "scenario")) {
            assertThrows(
                    ScenarioDefinition.ConfigurationException.class,
                    () -> ScenarioDefinition.load(source, project, value));
        }
        JsonObject invalid = request("bundled-defaults");
        invalid.getAsJsonObject("serverProperties").addProperty("generate-structures", "false");
        Files.writeString(source, invalid.toString());
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.load(source, project, "false"));
    }

    @Test
    void preservesFullDecimalSeedWithoutFloatingPoint() throws IOException {
        for (String seed :
                List.of("-9223372036854775808", "9223372036854775807", "9007199254740993")) {
            JsonObject input = request("bundled-defaults");
            input.addProperty("seed", seed);
            ScenarioDefinition scenario = load(input);
            assertEquals(seed, scenario.seed());
            assertEquals(Long.parseLong(seed), scenario.seedLong());
            assertEquals(seed, scenario.request().get("seed").getAsString());
        }
    }

    @Test
    void rejectsNumericOverflowAndMisspelledOrchestration() throws IOException {
        JsonObject input = request("bundled-defaults");
        input.addProperty("seed", 7123456);
        assertCode("scenario-schema", input);
        input.addProperty("seed", "9223372036854775808");
        assertCode("scenario-schema", input);
        input.addProperty("seed", "7123456");
        input.getAsJsonObject("region").addProperty("halochunks", 2);
        assertCode("scenario-schema", input);
    }

    @Test
    void validatesNestedOverridesUsingShippedPlayerSchema() throws IOException {
        JsonObject input = request("edited-vanilla");
        JsonObject overrides = input.getAsJsonObject("settings").getAsJsonObject("presetOverrides");
        overrides.getAsJsonObject("inland_water").addProperty("min_water_month", 10);
        assertCode("player-schema", input);
        overrides.getAsJsonObject("inland_water").remove("min_water_month");
        overrides.getAsJsonObject("inland_water").addProperty("min_water_months", 13);
        assertCode("player-schema", input);
        overrides.getAsJsonObject("inland_water").addProperty("min_water_months", 1);
        overrides.addProperty("zoom", 10.5);
        assertCode("player-schema", input);
        overrides.addProperty("zoom", 10);
        overrides.addProperty("sea_level", 256);
        assertCode("player-schema", input);
    }

    @Test
    void distinguishesOutOfScopeIntegrationFromPlayerCodecRejection() throws IOException {
        JsonObject input = request("edited-vanilla");
        input.getAsJsonObject("settings")
                .getAsJsonObject("presetOverrides")
                .addProperty("biome_integration", "biomes_o_plenty");
        assertCode("out-of-scope", input);
    }

    @Test
    void recursivelyChangesStarterWithoutLosingDimensionsOrDefaults() throws IOException {
        JsonObject input = request("edited-vanilla");
        JsonObject inland =
                input.getAsJsonObject("settings")
                        .getAsJsonObject("presetOverrides")
                        .getAsJsonObject("inland_water");
        inland.remove("enabled");
        inland.addProperty("min_water_months", 6);
        ScenarioDefinition scenario = load(input);
        JsonObject profile = ScenarioDefinition.profile(scenario.resolvedPreset());
        assertTrue(profile.getAsJsonObject("inland_water").get("enabled").getAsBoolean());
        assertEquals(6, profile.getAsJsonObject("inland_water").get("min_water_months").getAsInt());
        assertTrue(
                scenario.resolvedPreset().getAsJsonObject("dimensions").has("minecraft:the_end"));
        assertTrue(
                scenario.resolvedPreset()
                        .getAsJsonObject("dimensions")
                        .has("minecraft:the_nether"));
        assertEquals(256, profile.get("max_mountain_y").getAsInt());
    }

    @Test
    void bundledArchiveAddsNoOverridingEarthPack() throws IOException {
        ScenarioDefinition scenario = load(request("bundled-defaults"));
        Path run = Files.createDirectory(temporary.resolve("run"));
        scenario.stage(run);
        assertTrue(scenario.bundled());
        assertTrue(scenario.stagedPacks(run).isEmpty());
        assertEquals(
                Files.readString(
                        project.resolve(
                                "common/src/main/resources/" + ScenarioDefinition.PRESET_PATH)),
                Files.readString(run.resolve("configuration/resolved-earth-preset.json")));
        JsonObject invalid = request("bundled-defaults");
        invalid.getAsJsonObject("settings").add("presetOverrides", new JsonObject());
        assertCode("scenario-schema", invalid);
    }

    @Test
    void copiesPlayerPresetUnchangedAndRejectsMixedSources() throws IOException {
        JsonObject input = request("edited-vanilla");
        JsonObject actual =
                JsonParser.parseString(
                                Files.readString(
                                        project.resolve(
                                                "datapacks/server-earth/"
                                                        + ScenarioDefinition.PRESET_PATH)))
                        .getAsJsonObject();
        ScenarioDefinition.profile(actual).addProperty("biome_integration", "vanilla");
        String bytes = "\n " + actual + "\n\n";
        Path preset = Files.writeString(temporary.resolve("player.json"), bytes);
        JsonObject settings = input.getAsJsonObject("settings");
        settings.remove("base");
        settings.remove("presetOverrides");
        settings.addProperty("presetFile", "player.json");
        ScenarioDefinition scenario = load(input);
        Path run = Files.createDirectory(temporary.resolve("run"));
        scenario.stage(run);
        assertEquals(bytes, Files.readString(preset));
        assertEquals(
                bytes, Files.readString(run.resolve("configuration/resolved-earth-preset.json")));
        assertEquals(
                bytes,
                Files.readString(
                        run.resolve(
                                "configuration/datapack/server-earth/"
                                        + ScenarioDefinition.PRESET_PATH)));
        settings.addProperty("base", "server-earth");
        assertCode("scenario-schema", input);
    }

    @Test
    void respectsSuppliedFolderAndZipPriorityWithoutEditingPrimary() throws IOException {
        JsonObject input = request("edited-vanilla");
        Path folder = pack("priority", 12);
        Path zip = zipPack("zip-priority.zip", 11, false);
        JsonArray packs = input.getAsJsonArray("additionalDatapacks");
        packs.add(packReference("priority", folder.getFileName().toString()));
        packs.add(packReference("zip-priority", zip.getFileName().toString()));
        JsonArray order = new JsonArray();
        order.add("priority");
        order.add("server-earth");
        order.add("zip-priority");
        input.add("datapackOrder", order);
        ScenarioDefinition scenario = load(input);
        assertEquals(
                11, ScenarioDefinition.profile(scenario.resolvedPreset()).get("zoom").getAsInt());
        Path run = Files.createDirectory(temporary.resolve("run"));
        scenario.stage(run);
        JsonObject primary =
                JsonParser.parseString(
                                Files.readString(
                                        run.resolve(
                                                "configuration/datapack/server-earth/"
                                                        + ScenarioDefinition.PRESET_PATH)))
                        .getAsJsonObject();
        assertEquals(9, ScenarioDefinition.profile(primary).get("zoom").getAsInt());
        assertEquals(
                List.of("file/priority", "file/server-earth", "file/zip-priority.zip"),
                scenario.stagedPacks(run).stream()
                        .map(ScenarioDefinition.StagedPack::enabledId)
                        .toList());
        assertEquals(
                Files.readString(folder.resolve(ScenarioDefinition.PRESET_PATH)),
                Files.readString(
                        run.resolve(
                                "configuration/datapack/priority/"
                                        + ScenarioDefinition.PRESET_PATH)));
        assertEquals(
                FoundationFiles.sha256(zip),
                FoundationFiles.sha256(run.resolve("configuration/datapack/zip-priority.zip")));
    }

    @Test
    void rejectsInvalidPackMetadataTraversalAndUnlistedOrder() throws IOException {
        JsonObject input = request("edited-vanilla");
        Path folder = pack("priority", 12);
        input.getAsJsonArray("additionalDatapacks").add(packReference("priority", "priority"));
        Files.writeString(
                folder.resolve("pack.mcmeta"),
                "{\"pack\":{\"pack_format\":94,\"description\":\"old metadata\"}}");
        assertCode("pack-metadata", input);
        Files.copy(
                project.resolve("datapacks/server-earth/pack.mcmeta"),
                folder.resolve("pack.mcmeta"),
                java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        JsonArray order = new JsonArray();
        order.add("priority");
        input.add("datapackOrder", order);
        assertCode("scenario-schema", input);
        input.remove("datapackOrder");
        input.add("additionalDatapacks", new JsonArray());
        zipPack("bad.zip", 10, true);
        input.getAsJsonArray("additionalDatapacks").add(packReference("bad", "bad.zip"));
        assertCode("pack-metadata", input);
    }

    @Test
    void distinguishesExpectedConfigurationFailureBeforeLoadingInvalidPreset() throws IOException {
        Path source =
                project.resolve(
                        "fabric/src/gametest/resources/scenarios/invalid-player-option.json");
        assertEquals(
                "player-schema",
                ScenarioDefinition.readExpectedFailure(source).get("code").getAsString());
        ScenarioDefinition.ConfigurationException failure =
                assertThrows(
                        ScenarioDefinition.ConfigurationException.class,
                        () -> ScenarioDefinition.load(source, project));
        assertEquals("player-schema", failure.code());
        assertTrue(failure.getMessage().contains("min_water_month"));
        JsonObject expected = ScenarioDefinition.readExpectedFailure(source);
        assertTrue(ScenarioDefinition.matchesExpectedFailure(expected, failure));
        assertFalse(
                ScenarioDefinition.matchesExpectedFailure(
                        expected,
                        new ScenarioDefinition.ConfigurationException(
                                "player-schema", "$.zoom exceeds maximum 12")));
        assertFalse(
                ScenarioDefinition.matchesExpectedFailure(
                        expected,
                        new ScenarioDefinition.ConfigurationException(
                                "scenario-schema", failure.getMessage())));
    }

    @Test
    void expectedFailureRequiresLiteralSpecificDiagnostic() throws IOException {
        JsonObject input = request("invalid-player-option");
        JsonObject expected = input.getAsJsonObject("expectedStartupFailure");
        expected.remove("messageContains");
        Path source = temporary.resolve("request.json");
        Files.writeString(source, input.toString());
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.readExpectedFailure(source));
        expected.addProperty("messageContains", " ");
        Files.writeString(source, input.toString());
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.readExpectedFailure(source));
        expected.addProperty("messageContains", 42);
        Files.writeString(source, input.toString());
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.readExpectedFailure(source));
        expected.addProperty("messageContains", "x".repeat(513));
        Files.writeString(source, input.toString());
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () -> ScenarioDefinition.readExpectedFailure(source));
    }

    @Test
    void validatesCaptureExclusiveHeightAndRegionCoordinateMode() throws IOException {
        JsonObject input = request("edited-vanilla");
        input.getAsJsonArray("captures").get(0).getAsJsonObject().addProperty("y", 320);
        assertCode("scenario-schema", input);
        input.getAsJsonArray("captures").get(0).getAsJsonObject().remove("y");
        JsonObject region = input.getAsJsonObject("region");
        region.add(
                "blockBounds",
                JsonParser.parseString(
                        "{\"minX\":-17,\"minZ\":-33,\"maxXExclusive\":15,\"maxZExclusive\":-1}"));
        assertCode("scenario-schema", input);
        region.remove("center");
        region.remove("chunks");
        assertDoesNotThrow(() -> load(input));
    }

    @Test
    void rejectsDuplicateJsonKeysAndLenientSyntax() throws IOException {
        Path source =
                Files.writeString(temporary.resolve("request.json"), "{\"id\":\"a\",\"id\":\"b\"}");
        assertEquals(
                "scenario-schema",
                assertThrows(
                                ScenarioDefinition.ConfigurationException.class,
                                () -> ScenarioDefinition.load(source, project))
                        .code());
        Files.writeString(source, "{id:'a'}");
        assertEquals(
                "scenario-schema",
                assertThrows(
                                ScenarioDefinition.ConfigurationException.class,
                                () -> ScenarioDefinition.load(source, project))
                        .code());
    }

    @Test
    void bundledCannotSilentlyBecomeAnOverridingPriorityPack() throws IOException {
        JsonObject input = request("bundled-defaults");
        pack("priority", 12);
        input.getAsJsonArray("additionalDatapacks").add(packReference("server-earth", "priority"));
        assertCode("scenario-schema", input);
        input.add("additionalDatapacks", new JsonArray());
        input.getAsJsonArray("additionalDatapacks").add(packReference("priority", "priority"));
        assertCode("scenario-schema", input);
    }

    @Test
    void acceptsOmittedPlayerFieldsWithoutFillingThemIntoTheSource() throws IOException {
        JsonObject input = request("edited-vanilla");
        JsonObject preset = overridePreset(10);
        JsonObject profile = ScenarioDefinition.profile(preset);
        for (String key : List.copyOf(profile.keySet())) {
            if (!key.equals("type") && !key.equals("biome_integration")) {
                profile.remove(key);
            }
        }
        String bytes = preset.toString();
        Files.writeString(temporary.resolve("legacy.json"), bytes);
        JsonObject settings = input.getAsJsonObject("settings");
        settings.remove("base");
        settings.remove("presetOverrides");
        settings.addProperty("presetFile", "legacy.json");
        ScenarioDefinition scenario = load(input);
        assertFalse(ScenarioDefinition.profile(scenario.resolvedPreset()).has("generation"));
        assertFalse(ScenarioDefinition.profile(scenario.resolvedPreset()).has("inland_water"));
        Path run = Files.createDirectory(temporary.resolve("run"));
        scenario.stage(run);
        assertEquals(
                bytes, Files.readString(run.resolve("configuration/resolved-earth-preset.json")));
        assertEquals(bytes, Files.readString(temporary.resolve("legacy.json")));
    }

    @Test
    void playerSchemaAcceptsEveryDeclaredEnumAndRejectsEveryOutOfRangeBoundary()
            throws IOException {
        JsonObject schema =
                JsonParser.parseString(
                                Files.readString(
                                        project.resolve(
                                                "datapacks/server-earth/schema/earth-world-preset.schema.json")))
                        .getAsJsonObject();
        checkPlayerSchemaLeaves(schema, "$preset");
    }

    @Test
    void shippedCoverageLedgerTracksTheExactCurrentPlayerSchemaAndEveryOptionLeaf()
            throws IOException {
        String source = "datapacks/server-earth/schema/earth-world-preset.schema.json";
        Path schemaFile = project.resolve(source);
        JsonObject ledger =
                JsonParser.parseString(
                                Files.readString(
                                        project.resolve(
                                                "fabric/src/gametest/resources/player-option-coverage.json")))
                        .getAsJsonObject();
        assertEquals(source, ledger.get("source").getAsString());
        assertEquals(
                FoundationFiles.sha256(schemaFile),
                ledger.get("sourceSha256").getAsString(),
                "Regenerate and review the player-option ledger when the shipped player schema changes");

        JsonObject schema = JsonParser.parseString(Files.readString(schemaFile)).getAsJsonObject();
        JsonObject biomeSource =
                schema.getAsJsonObject("properties")
                        .getAsJsonObject("dimensions")
                        .getAsJsonObject("properties")
                        .getAsJsonObject("minecraft:overworld")
                        .getAsJsonObject("properties")
                        .getAsJsonObject("generator")
                        .getAsJsonObject("properties")
                        .getAsJsonObject("biome_source");
        java.util.Set<String> schemaFields = new java.util.TreeSet<>();
        collectPropertyLeaves(biomeSource, "", schemaFields);
        schemaFields.remove("type");
        java.util.Set<String> ledgerFields = new java.util.TreeSet<>();
        for (var entry : ledger.getAsJsonArray("entries")) {
            assertTrue(
                    ledgerFields.add(entry.getAsJsonObject().get("field").getAsString()),
                    "Each player option must occur exactly once in the coverage ledger");
        }
        assertEquals(
                schemaFields,
                ledgerFields,
                "Every shipped biome_source option needs a ledger entry");
    }

    private void collectPropertyLeaves(
            JsonObject schema, String prefix, java.util.Set<String> leaves) {
        for (var entry : schema.getAsJsonObject("properties").entrySet()) {
            String field = prefix + entry.getKey();
            JsonObject child = entry.getValue().getAsJsonObject();
            if (child.has("properties")) {
                collectPropertyLeaves(child, field + ".", leaves);
            } else {
                leaves.add(field);
            }
        }
    }

    private void checkPlayerSchemaLeaves(JsonObject schema, String path) {
        if (schema.has("enum")) {
            for (var value : schema.getAsJsonArray("enum")) {
                assertDoesNotThrow(
                        () -> ScenarioDefinition.validate(value, schema, path, "player-schema"),
                        path);
            }
            assertThrows(
                    ScenarioDefinition.ConfigurationException.class,
                    () ->
                            ScenarioDefinition.validate(
                                    new com.google.gson.JsonPrimitive("unknown-option"),
                                    schema,
                                    path,
                                    "player-schema"),
                    path);
        }
        if (schema.has("minimum")) {
            var minimum = schema.get("minimum").getAsBigDecimal();
            assertDoesNotThrow(
                    () ->
                            ScenarioDefinition.validate(
                                    new com.google.gson.JsonPrimitive(minimum),
                                    schema,
                                    path,
                                    "player-schema"),
                    path);
            assertThrows(
                    ScenarioDefinition.ConfigurationException.class,
                    () ->
                            ScenarioDefinition.validate(
                                    new com.google.gson.JsonPrimitive(
                                            minimum.subtract(java.math.BigDecimal.ONE)),
                                    schema,
                                    path,
                                    "player-schema"),
                    path);
        }
        if (schema.has("maximum")) {
            var maximum = schema.get("maximum").getAsBigDecimal();
            assertDoesNotThrow(
                    () ->
                            ScenarioDefinition.validate(
                                    new com.google.gson.JsonPrimitive(maximum),
                                    schema,
                                    path,
                                    "player-schema"),
                    path);
            assertThrows(
                    ScenarioDefinition.ConfigurationException.class,
                    () ->
                            ScenarioDefinition.validate(
                                    new com.google.gson.JsonPrimitive(
                                            maximum.add(java.math.BigDecimal.ONE)),
                                    schema,
                                    path,
                                    "player-schema"),
                    path);
        }
        if (schema.has("properties")) {
            for (var entry : schema.getAsJsonObject("properties").entrySet()) {
                checkPlayerSchemaLeaves(
                        entry.getValue().getAsJsonObject(), path + "." + entry.getKey());
            }
        }
    }

    private ScenarioDefinition load(JsonObject input) throws IOException {
        Path source = temporary.resolve("request.json");
        Files.writeString(source, input.toString());
        return ScenarioDefinition.load(source, project);
    }

    private JsonObject request(String id) throws IOException {
        return JsonParser.parseString(
                        Files.readString(
                                project.resolve(
                                        "fabric/src/gametest/resources/scenarios/" + id + ".json")))
                .getAsJsonObject();
    }

    private void assertCode(String code, JsonObject input) {
        assertEquals(
                code,
                assertThrows(ScenarioDefinition.ConfigurationException.class, () -> load(input))
                        .code());
    }

    private Path pack(String name, int zoom) throws IOException {
        Path folder = Files.createDirectories(temporary.resolve(name));
        Files.copy(
                project.resolve("datapacks/server-earth/pack.mcmeta"),
                folder.resolve("pack.mcmeta"));
        Path target = folder.resolve(ScenarioDefinition.PRESET_PATH);
        Files.createDirectories(target.getParent());
        Files.writeString(target, overridePreset(zoom).toString());
        return folder;
    }

    private JsonObject overridePreset(int zoom) throws IOException {
        JsonObject preset =
                JsonParser.parseString(
                                Files.readString(
                                        project.resolve(
                                                "datapacks/server-earth/"
                                                        + ScenarioDefinition.PRESET_PATH)))
                        .getAsJsonObject();
        ScenarioDefinition.profile(preset).addProperty("biome_integration", "vanilla");
        ScenarioDefinition.profile(preset).addProperty("zoom", zoom);
        return preset;
    }

    private Path zipPack(String name, int zoom, boolean unsafe) throws IOException {
        Path target = temporary.resolve(name);
        try (ZipOutputStream output = new ZipOutputStream(Files.newOutputStream(target))) {
            output.putNextEntry(new ZipEntry("pack.mcmeta"));
            output.write(Files.readAllBytes(project.resolve("datapacks/server-earth/pack.mcmeta")));
            output.closeEntry();
            output.putNextEntry(new ZipEntry(ScenarioDefinition.PRESET_PATH));
            output.write(
                    overridePreset(zoom)
                            .toString()
                            .getBytes(java.nio.charset.StandardCharsets.UTF_8));
            output.closeEntry();
            if (unsafe) {
                output.putNextEntry(new ZipEntry("../outside.json"));
                output.write(1);
                output.closeEntry();
            }
        }
        return target;
    }

    private JsonObject packReference(String id, String path) {
        JsonObject item = new JsonObject();
        item.addProperty("id", id);
        item.addProperty("path", path);
        return item;
    }

    private static Path projectRoot() {
        Path path = Path.of("").toAbsolutePath();
        while (path != null && !Files.exists(path.resolve("datapacks/server-earth"))) {
            path = path.getParent();
        }
        return java.util.Objects.requireNonNull(path, "Tests must run within this repository");
    }
}
