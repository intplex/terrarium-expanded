package com.github.intplex.visualtest;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.terrain.TerrainServices;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.*;

class PreviewWorkerTest {
    @TempDir
    Path temporary;

    @Test
    void invalidScenarioPublishesAFailedReceiptWithoutASuccessIndex() throws Exception {
        Path project = Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        Path source = temporary.resolve("invalid.json");
        Files.writeString(source, "{\"schemaVersion\":1,\"id\":\"invalid\",\"seed\":\"9007199254740993\"}");
        Path output = Files.createDirectory(temporary.resolve("invalid-preview"));
        JsonObject request = PreviewBundleWriter.record("preview-request", "invalid-scenario-fixture");
        request.addProperty("projectRoot", project.toString());
        request.addProperty("scenario", source.toString());
        request.addProperty("scenarioSha256", PreviewBundleWriter.sha256(source));
        request.addProperty("output", output.toString());
        Path path = temporary.resolve("request.json");
        PreviewBundleWriter.writeJson(path, request);
        assertEquals(1, PreviewWorker.run(path));
        JsonObject result = JsonParser.parseString(Files.readString(output.resolve("worker-result.json"))).getAsJsonObject();
        assertEquals("failed", result.get("status").getAsString());
        assertTrue(Files.isRegularFile(output.resolve("inputs/scenario.json")));
        assertFalse(Files.exists(output.resolve("preview.json")));
        assertFalse(Files.exists(output.resolve("runtime-data")));
    }

    @Test
    void productionDownloadFailureLeavesInspectableInputsAndNoCompleteTileOrWorld() throws Exception {
        Path project = Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        AtomicInteger requests = new AtomicInteger();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            requests.incrementAndGet();
            exchange.sendResponseHeaders(404, -1);
            exchange.close();
        });
        server.start();
        try {
            JsonObject scenario = JsonParser.parseString(Files.readString(project.resolve(
                "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json"))).getAsJsonObject();
            JsonObject overrides = scenario.getAsJsonObject("settings").getAsJsonObject("presetOverrides");
            String endpoint = "http://127.0.0.1:" + server.getAddress().getPort();
            for (String key : new String[] {"terrain_base_url", "biomes_base_url", "surface_water_base_url", "coastline_base_url"}) {
                overrides.addProperty(key, endpoint);
            }
            overrides.getAsJsonObject("inland_water").addProperty("enabled", false);
            Path source = temporary.resolve("scenario.json");
            PreviewBundleWriter.writeJson(source, scenario);
            Path output = Files.createDirectory(temporary.resolve("failed-preview"));
            JsonObject request = PreviewBundleWriter.record("preview-request", "failed-download-fixture");
            request.addProperty("projectRoot", project.toString());
            request.addProperty("scenario", source.toString());
            request.addProperty("scenarioSha256", PreviewBundleWriter.sha256(source));
            request.addProperty("output", output.toString());
            request.addProperty("blocksPerPixel", 1);
            request.add("blockBounds", new PreviewPlanes.Bounds(0, 0, 1, 1).toJson());
            Path path = temporary.resolve("request.json");
            PreviewBundleWriter.writeJson(path, request);
            assertEquals(1, PreviewWorker.run(path));
            assertTrue(requests.get() > 0, "The production service must actually attempt the required download");
            JsonObject result = JsonParser.parseString(Files.readString(output.resolve("worker-result.json"))).getAsJsonObject();
            assertEquals("failed", result.get("status").getAsString());
            assertTrue(Files.isRegularFile(output.resolve("inputs/resolved-preset.json")));
            assertFalse(Files.exists(output.resolve("preview.json")));
            assertFalse(Files.exists(output.resolve("tiles/0000/attempt-1/tile.json")));
            try (var files = Files.walk(output)) {
                assertFalse(files.anyMatch(file -> file.getFileName().toString().equals("level.dat")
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
}
