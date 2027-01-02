package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.biome.BiomeIntegrationMode;
import com.github.intplex.earth.biome.EcoregionBiomeMappings;
import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.TerrainServices;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.sun.net.httpserver.HttpServer;

import net.minecraft.core.QuartPos;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.net.InetSocketAddress;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.zip.GZIPInputStream;

import javax.imageio.ImageIO;

class PreviewWorkerTest {
    @TempDir Path temporary;

    @Test
    void reliefAndWaterLayersUseBasePlanesAndOnlyBiomesRequestsTheBiomeProducer() {
        JsonObject request = new JsonObject();
        assertFalse(PreviewWorker.biomesRequested(request));
        request.add(
                "layers",
                JsonParser.parseString(
                        "[\"topography\",\"height\",\"hillshade\",\"slope\",\"water\",\"water-height\",\"coastline\",\"bathymetry\"]"));
        assertFalse(PreviewWorker.biomesRequested(request));
        request.getAsJsonArray("layers").add("biomes");
        assertTrue(PreviewWorker.biomesRequested(request));
        request.add("layers", JsonParser.parseString("[\"quality\"]"));
        assertFalse(PreviewWorker.biomesRequested(request));
        request.add("layers", JsonParser.parseString("[\"unknown\"]"));
        assertThrows(IllegalArgumentException.class, () -> PreviewWorker.biomesRequested(request));
    }

    @Test
    void previewRejectsIncompatibleStarterPackMetadataBeforeSampling() throws Exception {
        Path project =
                Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        Path scenario =
                project.resolve(
                        "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json");
        for (String file :
                List.of(
                        "fabric/src/gametest/resources/scenario.schema.json",
                        "datapacks/server-earth/schema/earth-world-preset.schema.json",
                        "datapacks/server-earth/" + ScenarioDefinition.PRESET_PATH)) {
            Files.createDirectories(temporary.resolve(file).getParent());
            Files.copy(project.resolve(file), temporary.resolve(file));
        }
        Path metadata = temporary.resolve("datapacks/server-earth/pack.mcmeta");
        Files.copy(project.resolve("datapacks/server-earth/pack.mcmeta"), metadata);
        assertDoesNotThrow(() -> ScenarioDefinition.loadPreview(scenario, temporary));
        for (String version :
                List.of(
                        "\"min_format\":[94,1],\"max_format\":[94,1]",
                        "\"pack_format\":47",
                        "\"pack_format\":48.1",
                        "\"pack_format\":\"48\"")) {
            Files.writeString(metadata, "{\"pack\":{\"description\":\"test\"," + version + "}}");
            var error =
                    assertThrows(
                            ScenarioDefinition.ConfigurationException.class,
                            () -> ScenarioDefinition.loadPreview(scenario, temporary));
            assertEquals("pack-metadata", error.code());
        }
    }

    @Test
    void invalidScenarioPublishesAFailedReceiptWithoutASuccessIndex() throws Exception {
        Path project =
                Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        Path source = temporary.resolve("invalid.json");
        Files.writeString(
                source, "{\"schemaVersion\":1,\"id\":\"invalid\",\"seed\":\"9007199254740993\"}");
        Path output = Files.createDirectory(temporary.resolve("invalid-preview"));
        JsonObject request =
                PreviewBundleWriter.record("preview-request", "invalid-scenario-fixture");
        request.addProperty("projectRoot", project.toString());
        request.addProperty("scenario", source.toString());
        request.addProperty("scenarioSha256", PreviewBundleWriter.sha256(source));
        request.addProperty("output", output.toString());
        Path path = temporary.resolve("request.json");
        PreviewBundleWriter.writeJson(path, request);
        assertEquals(1, PreviewWorker.run(path));
        JsonObject result =
                JsonParser.parseString(Files.readString(output.resolve("worker-result.json")))
                        .getAsJsonObject();
        assertEquals("failed", result.get("status").getAsString());
        assertTrue(Files.isRegularFile(output.resolve("inputs/scenario.json")));
        assertFalse(Files.exists(output.resolve("preview.json")));
        assertFalse(Files.exists(output.resolve("runtime-data")));
    }

    @Test
    void productionDownloadFailureLeavesInspectableInputsAndNoCompleteTileOrWorld()
            throws Exception {
        Path project =
                Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        AtomicInteger requests = new AtomicInteger();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext(
                "/",
                exchange -> {
                    requests.incrementAndGet();
                    exchange.sendResponseHeaders(404, -1);
                    exchange.close();
                });
        server.start();
        try {
            JsonObject scenario =
                    JsonParser.parseString(
                                    Files.readString(
                                            project.resolve(
                                                    "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json")))
                            .getAsJsonObject();
            JsonObject overrides =
                    scenario.getAsJsonObject("settings").getAsJsonObject("presetOverrides");
            String endpoint = "http://127.0.0.1:" + server.getAddress().getPort();
            for (String key :
                    new String[] {
                        "terrain_base_url",
                        "biomes_base_url",
                        "surface_water_base_url",
                        "coastline_base_url"
                    }) {
                overrides.addProperty(key, endpoint);
            }
            overrides.getAsJsonObject("inland_water").addProperty("enabled", false);
            Path source = temporary.resolve("scenario.json");
            PreviewBundleWriter.writeJson(source, scenario);
            Path output = Files.createDirectory(temporary.resolve("failed-preview"));
            JsonObject request =
                    PreviewBundleWriter.record("preview-request", "failed-download-fixture");
            request.addProperty("projectRoot", project.toString());
            request.addProperty("scenario", source.toString());
            request.addProperty("scenarioSha256", PreviewBundleWriter.sha256(source));
            request.addProperty("output", output.toString());
            request.addProperty("blocksPerPixel", 1);
            request.add("blockBounds", new PreviewPlanes.Bounds(0, 0, 1, 1).toJson());
            Path path = temporary.resolve("request.json");
            PreviewBundleWriter.writeJson(path, request);
            assertEquals(1, PreviewWorker.run(path));
            assertTrue(
                    requests.get() > 0,
                    "The production service must actually attempt the required download");
            JsonObject result =
                    JsonParser.parseString(Files.readString(output.resolve("worker-result.json")))
                            .getAsJsonObject();
            assertEquals("failed", result.get("status").getAsString());
            assertTrue(Files.isRegularFile(output.resolve("inputs/resolved-preset.json")));
            JsonObject quality =
                    JsonParser.parseString(
                                    Files.readString(output.resolve("inputs/source-quality.json")))
                            .getAsJsonObject();
            assertEquals("failed", quality.get("generationStatus").getAsString());
            JsonObject consumed =
                    JsonParser.parseString(
                                    Files.readString(
                                            output.resolve(
                                                    "inputs/generation-source-inventory.json")))
                            .getAsJsonObject();
            assertEquals("partial", consumed.get("status").getAsString());
            assertFalse(
                    consumed.getAsJsonObject("inventory")
                            .get("stableBatchIdentity")
                            .getAsBoolean());
            assertFalse(Files.exists(output.resolve("preview.json")));
            assertFalse(Files.exists(output.resolve("tiles/0000/attempt-1/tile.json")));
            try (var files = Files.walk(output)) {
                assertFalse(
                        files.anyMatch(file ->
                                file.getFileName().toString().equals("level.dat")
                                        || file.getFileName().toString().endsWith(".mca")));
            }
        } finally {
            server.stop(0);
            TerrainServices.shutdown();
            EarthGenConfig.resetActiveTerrainProfile();
            EarthGenConfig.setActiveMaxTerrainY(EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y);
            EarthGenConfig.setActiveZoom(EarthGenConfig.DEFAULT_ZOOM);
        }
    }

    @Test
    void offlineHttpFixtureProducesSurfaceBiomePlanesMatchingDirectProductionWithWaterDisabled()
            throws Exception {
        Path project =
                Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        byte[] terrain = solidPng(EarthGenConfig.TILE_SIZE, 0x81f400); // Terrarium 500 metres.
        byte[] plains =
                solidPng(
                        EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE,
                        colorForBiome("minecraft:plains"));
        byte[] snowy =
                solidPng(
                        EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE,
                        colorForBiome("minecraft:snowy_plains"));
        AtomicInteger terrainRequests = new AtomicInteger();
        AtomicInteger biomeRequests = new AtomicInteger();
        AtomicInteger unexpectedRequests = new AtomicInteger();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext(
                "/",
                exchange -> {
                    String path = exchange.getRequestURI().getPath();
                    byte[] bytes;
                    if (path.startsWith("/terrain/")) {
                        terrainRequests.incrementAndGet();
                        bytes = terrain;
                    } else if (path.startsWith("/biomes/")) {
                        biomeRequests.incrementAndGet();
                        String[] parts = path.split("/");
                        int tileX = Integer.parseInt(parts[parts.length - 2]);
                        bytes = (tileX & 1) == 0 ? plains : snowy;
                    } else {
                        unexpectedRequests.incrementAndGet();
                        exchange.sendResponseHeaders(404, -1);
                        exchange.close();
                        return;
                    }
                    exchange.getResponseHeaders().add("Content-Type", "image/png");
                    exchange.sendResponseHeaders(200, bytes.length);
                    try (var stream = exchange.getResponseBody()) {
                        stream.write(bytes);
                    }
                });
        server.start();
        try {
            JsonObject scenario =
                    JsonParser.parseString(
                                    Files.readString(
                                            project.resolve(
                                                    "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json")))
                            .getAsJsonObject();
            JsonObject overrides =
                    scenario.getAsJsonObject("settings").getAsJsonObject("presetOverrides");
            String endpoint = "http://127.0.0.1:" + server.getAddress().getPort();
            overrides.addProperty("terrain_base_url", endpoint + "/terrain");
            overrides.addProperty("biomes_base_url", endpoint + "/biomes");
            overrides.addProperty("surface_water_base_url", endpoint + "/water");
            overrides.addProperty("coastline_base_url", endpoint + "/coastline");
            overrides.addProperty("biome_integration", "vanilla");
            overrides.getAsJsonObject("inland_water").addProperty("enabled", false);
            Path source = temporary.resolve("biome-scenario.json");
            PreviewBundleWriter.writeJson(source, scenario);
            Path output = Files.createDirectory(temporary.resolve("successful-biome-preview"));
            JsonObject request =
                    PreviewBundleWriter.record("preview-request", "offline-biome-fixture");
            request.addProperty("projectRoot", project.toString());
            request.addProperty("scenario", source.toString());
            request.addProperty("scenarioSha256", PreviewBundleWriter.sha256(source));
            request.addProperty("output", output.toString());
            request.addProperty("blocksPerPixel", 1);
            request.add("blockBounds", new PreviewPlanes.Bounds(-5, -5, 5, 5).toJson());
            JsonArray layers = new JsonArray();
            layers.add("biomes");
            request.add("layers", layers);
            request.addProperty("workers", 32);
            request.addProperty("generationMode", PreviewGrid.DENSE_MODE);
            request.addProperty("samplePercent", 100);
            request.addProperty("samplingSeed", "9007199254740993");
            request.addProperty("ioWorkers", 7);
            request.addProperty("sourceCacheMb", 1);
            request.addProperty("keepSourceCache", true);
            Path requestPath = temporary.resolve("biome-request.json");
            PreviewBundleWriter.writeJson(requestPath, request);
            assertEquals(0, PreviewWorker.run(requestPath));
            JsonObject result =
                    JsonParser.parseString(Files.readString(output.resolve("worker-result.json")))
                            .getAsJsonObject();
            assertEquals("complete", result.get("status").getAsString());
            assertEquals(
                    "complete",
                    result.getAsJsonObject("components").get("surfaceBiomes").getAsString());
            assertFalse(result.get("worldCreated").getAsBoolean());
            JsonObject tile =
                    JsonParser.parseString(
                                    Files.readString(
                                            output.resolve(
                                                    result.getAsJsonObject("tile")
                                                            .get("path")
                                                            .getAsString())))
                            .getAsJsonObject();
            assertEquals(PreviewGrid.DENSE_MODE, result.get("generationMode").getAsString());
            assertEquals(
                    PreviewGrid.DENSE_STORAGE,
                    tile.getAsJsonObject("grid").get("storagePolicy").getAsString());
            JsonObject field = tile.getAsJsonObject("fields").getAsJsonObject("biomeId");
            assertEquals("uint32", field.get("type").getAsString());
            List<String> dictionary = new ArrayList<>();
            field.getAsJsonArray("dictionary")
                    .forEach(value -> dictionary.add(value.getAsString()));
            assertEquals(List.of("minecraft:plains", "minecraft:snowy_plains"), dictionary);
            assertEquals(dictionary.stream().sorted().toList(), dictionary);
            assertEquals(
                    100, tile.getAsJsonObject("statistics").get("biomeValidSamples").getAsInt());
            assertEquals(100, tile.getAsJsonObject("statistics").get("selectedColumns").getAsInt());
            assertEquals(0, tile.getAsJsonObject("statistics").get("unselectedColumns").getAsInt());
            assertEquals(
                    100, result.getAsJsonObject("selection").get("samplePercent").getAsDouble());
            assertEquals(
                    "9007199254740993",
                    result.getAsJsonObject("selection").get("samplingSeed").getAsString());
            assertEquals(result.get("selection"), tile.get("selection"));
            assertEquals(
                    16,
                    tile.getAsJsonObject("statistics").get("biomeQuartCellsSampled").getAsInt());
            assertEquals(
                    "surface-only-quart-v1",
                    tile.getAsJsonObject("biomeSampling").get("policy").getAsString());
            byte[] decoded;
            try (var gzip =
                    new GZIPInputStream(
                            Files.newInputStream(
                                    output.resolve(field.get("path").getAsString())))) {
                decoded = gzip.readAllBytes();
            }
            assertEquals(100 * Integer.BYTES, decoded.length);
            var indexes = ByteBuffer.wrap(decoded).order(ByteOrder.LITTLE_ENDIAN).asIntBuffer();
            JsonObject inventory =
                    JsonParser.parseString(
                                    Files.readString(output.resolve("inputs/input-inventory.json")))
                            .getAsJsonObject();
            assertEquals("1.21.1", inventory.get("minecraftVersion").getAsString());
            assertEquals(
                    inventory.get("minecraftVersion"),
                    inventory.getAsJsonObject("surfaceBiomes").get("minecraftVersion"));
            assertEquals(result.get("selection"), inventory.get("selection"));
            assertEquals(32, result.getAsJsonObject("execution").get("workers").getAsInt());
            assertEquals(32, inventory.getAsJsonObject("execution").get("workers").getAsInt());
            assertFalse(inventory.getAsJsonObject("execution").has("ioWorkers"));
            JsonObject timing =
                    JsonParser.parseString(Files.readString(output.resolve("worker-timings.json")))
                            .getAsJsonObject();
            assertTrue(
                    timing.getAsJsonObject("timings")
                            .getAsJsonObject("phases")
                            .has("resultPublication"));
            assertEquals(
                    1024 * 1024,
                    inventory.getAsJsonObject("sourceCache").get("maximumBytes").getAsInt());
            for (var retained : inventory.getAsJsonArray("retainedRuntimeInputs")) {
                String relative = retained.getAsJsonObject().get("path").getAsString();
                assertFalse(relative.endsWith(PreviewSourceCache.MARKER));
                assertFalse(relative.endsWith(PreviewRuntimeLease.FILE_NAME));
                assertFalse(relative.contains("cache/terrarium_expanded/terrarium/"));
                assertFalse(relative.contains("cache/terrarium_expanded/ecoregions/"));
            }
            assertEquals(
                    "vanilla",
                    inventory
                            .getAsJsonObject("surfaceBiomes")
                            .get("requestedIntegration")
                            .getAsString());
            assertEquals(
                    "vanilla",
                    inventory
                            .getAsJsonObject("surfaceBiomes")
                            .get("effectiveIntegration")
                            .getAsString());
            assertTrue(
                    Files.isRegularFile(output.resolve("inputs/generation-source-inventory.json")));
            assertFalse(Files.exists(output.resolve("inputs/replay-source-inventory.json")));
            assertFalse(Files.exists(output.resolve("inputs/source-provenance.json")));
            assertEquals(
                    "not-requested",
                    result.getAsJsonObject("components").get("sourceProvenance").getAsString());

            // Additional replay reads cannot change any retained snapshot or biome plane.
            Path replayOutput = Files.createDirectory(temporary.resolve("replayed-biome-preview"));
            JsonObject replayRequest = request.deepCopy();
            replayRequest.addProperty("output", replayOutput.toString());
            JsonObject replaySelection =
                    PreviewProvenanceTest.request(
                            new PreviewPlanes(new PreviewPlanes.Bounds(-5, -5, 5, 5), 1));
            replayRequest.addProperty("sourceProvenance", true);
            replayRequest.add("provenanceSampling", replaySelection.get("provenanceSampling"));
            Path replayPath = temporary.resolve("replay-request.json");
            PreviewBundleWriter.writeJson(replayPath, replayRequest);
            assertEquals(0, PreviewWorker.run(replayPath));
            Path configuration =
                    Path.of(
                            "runtime-data/config",
                            com.github.intplex.earth.terrain.TerrariumRuntimeConfig.FILE_NAME);
            assertArrayEquals(
                    Files.readAllBytes(output.resolve(configuration)),
                    Files.readAllBytes(replayOutput.resolve(configuration)),
                    "Runtime input bytes must be reproducible");
            assertTrue(
                    Files.readAllLines(output.resolve(configuration)).stream()
                            .noneMatch(line -> line.startsWith("#")),
                    "Configuration must omit Properties.store clock comments");
            for (var baseField : tile.getAsJsonObject("fields").entrySet()) {
                String relative = baseField.getValue().getAsJsonObject().get("path").getAsString();
                assertArrayEquals(
                        Files.readAllBytes(output.resolve(relative)),
                        Files.readAllBytes(replayOutput.resolve(relative)),
                        baseField.getKey());
            }
            JsonObject replay =
                    JsonParser.parseString(
                                    Files.readString(
                                            replayOutput.resolve("inputs/source-provenance.json")))
                            .getAsJsonObject();
            assertEquals("preview-replay", replay.get("phase").getAsString());
            assertEquals("complete", replay.get("status").getAsString());
            assertEquals(100, replay.get("completeSamples").getAsInt());
            assertEquals(0, replay.get("failedSamples").getAsInt());
            assertEquals(
                    "preview-replay",
                    replay.getAsJsonArray("observations")
                            .get(0)
                            .getAsJsonObject()
                            .getAsJsonObject("provenance")
                            .get("phase")
                            .getAsString());
            assertFalse(
                    replay.getAsJsonArray("observations")
                            .get(0)
                            .getAsJsonObject()
                            .getAsJsonObject("provenance")
                            .getAsJsonObject("primarySource")
                            .get("pngSha256")
                            .isJsonNull());
            JsonObject replayInventory =
                    JsonParser.parseString(
                                    Files.readString(
                                            replayOutput.resolve(
                                                    "inputs/replay-source-inventory.json")))
                            .getAsJsonObject();
            assertEquals("preview-replay", replayInventory.get("phase").getAsString());

            // An independent real production source using the same fixture/profile. This is a
            // surface-source check; final generated-chunk biome agreement is a separate check.
            PreviewScenario resolved = PreviewScenario.load(source, project);
            TerrainServices.bootstrap(temporary.resolve("direct-production-source"));
            EarthGenConfig.setActiveMaxTerrainY(resolved.maxTerrainY());
            TerrainServices.syncEarthProfile(resolved.profile());
            var registry = VanillaRegistries.createLookup().lookupOrThrow(Registries.BIOME);
            EcoregionBiomeSource direct =
                    new EcoregionBiomeSource(
                            registry, resolved.profile(), BiomeIntegrationMode.VANILLA);
            int matched = 0;
            for (int z = -5; z < 5; z++) {
                for (int x = -5; x < 5; x++) {
                    String expected =
                            direct.getNoiseBiome(
                                            QuartPos.fromBlock(x), 0, QuartPos.fromBlock(z), null)
                                    .unwrapKey()
                                    .orElseThrow()
                                    .location()
                                    .toString();
                    assertEquals(expected, dictionary.get(indexes.get()));
                    matched++;
                }
            }
            assertEquals(100, matched);
            assertTrue(terrainRequests.get() > 0);
            assertTrue(biomeRequests.get() > 0);
            assertEquals(
                    0,
                    unexpectedRequests.get(),
                    "Disabled inland water must not require water/coastline inputs on this dry land fixture");
            try (var files = Files.walk(output)) {
                assertFalse(
                        files.anyMatch(path ->
                                path.getFileName().toString().equals("level.dat")
                                        || path.getFileName().toString().endsWith(".mca")));
            }
        } finally {
            server.stop(0);
            TerrainServices.shutdown();
            EarthGenConfig.resetActiveTerrainProfile();
            EarthGenConfig.setActiveMaxTerrainY(EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y);
            EarthGenConfig.setActiveZoom(EarthGenConfig.DEFAULT_ZOOM);
        }
    }

    private static int colorForBiome(String biomeId) {
        return EcoregionBiomeMappings.requireColorToBiomeIds().entrySet().stream()
                .filter(entry -> entry.getValue().fallbackBiomeId().toString().equals(biomeId))
                .min(Map.Entry.comparingByKey())
                .orElseThrow()
                .getKey();
    }

    private static byte[] solidPng(int size, int rgb) throws Exception {
        BufferedImage image = new BufferedImage(size, size, BufferedImage.TYPE_INT_RGB);
        for (int z = 0; z < size; z++) {
            for (int x = 0; x < size; x++) {
                image.setRGB(x, z, rgb);
            }
        }
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        ImageIO.write(image, "png", bytes);
        return bytes.toByteArray();
    }
}
