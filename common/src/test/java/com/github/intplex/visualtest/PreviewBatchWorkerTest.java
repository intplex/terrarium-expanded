package com.github.intplex.visualtest;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.terrain.TerrainServices;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.sun.net.httpserver.HttpServer;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.net.InetSocketAddress;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.zip.GZIPInputStream;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.*;

class PreviewBatchWorkerTest {
    @TempDir Path temporary;

    @Test
    void realProductionBatchRetainsFourTilesAndReusesDiskInputsWithNoWorld() throws Exception {
        AtomicInteger downloads = new AtomicInteger();
        HttpServer server = fixtureServer(downloads);
        try {
            Path source = scenario(server);
            Path runtime = temporary.resolve("shared-data");
            Path batch = batch("cold", source, runtime, 4);
            assertEquals(0, PreviewWorker.run(batch.resolve("request.json")));
            JsonObject result = read(batch.resolve("batch-result.json"));
            assertEquals("complete", result.get("status").getAsString());
            assertEquals(4, result.getAsJsonArray("completedTaskIds").size());
            assertTrue(result.get("startupSeconds").getAsDouble() > 0);
            assertTrue(result.get("steadyWorkSeconds").getAsDouble() > 0);
            assertTrue(result.get("peakHeapBytes").getAsLong() > 0);
            assertTrue(downloads.get() > 0, "The cold fixture must read real production inputs");
            int coldDownloads = downloads.get();
            Path warm = batch("warm", source, runtime, 1);
            assertEquals(0, PreviewWorker.run(warm.resolve("request.json")));
            assertEquals(coldDownloads, downloads.get(), "A matched profile must reuse its valid disk inputs on the warm batch");
            assertTrue(read(warm.resolve("batch-result.json")).get("existingDiskCache").getAsBoolean());
            for (int tile = 0; tile < 4; tile++) {
                Path cold = temporary.resolve("cold-tile-" + tile), warmed = temporary.resolve("warm-tile-" + tile);
                JsonObject coldResult = read(cold.resolve("worker-result.json"));
                JsonObject started = read(cold.resolve("task-started.json"));
                assertEquals("preview-task-started", started.get("kind").getAsString());
                assertEquals(coldResult.get("id"), started.get("id"));
                assertEquals(ProcessHandle.current().pid(), started.get("processId").getAsLong());
                assertDoesNotThrow(() -> java.time.Instant.parse(started.get("startedAt").getAsString()));
                JsonObject tileReceipt = read(cold.resolve(coldResult.getAsJsonObject("tile").get("path").getAsString()));
                JsonObject warmResult = read(warmed.resolve("worker-result.json"));
                JsonObject warmReceipt = read(warmed.resolve(warmResult.getAsJsonObject("tile").get("path").getAsString()));
                assertEquals(-5, tileReceipt.getAsJsonObject("grid").get("anchorX").getAsInt());
                assertEquals(-3, tileReceipt.getAsJsonObject("grid").get("anchorZ").getAsInt());
                for (String name : tileReceipt.getAsJsonObject("fields").keySet()) {
                    assertArrayEquals(decode(cold, tileReceipt, name), decode(warmed, warmReceipt, name), name);
                }
            }
            try (var paths = Files.walk(temporary)) {
                assertFalse(paths.anyMatch(path -> path.getFileName().toString().equals("level.dat") || path.toString().endsWith(".mca")));
            }
        } finally { server.stop(0); reset(); }
    }

    @Test
    void laterFailurePreservesEarlierPayloadReceiptAndRefusesRepublishingAttempt() throws Exception {
        HttpServer server = fixtureServer(new AtomicInteger());
        try {
            Path source = scenario(server);
            Path batch = batch("failure", source, temporary.resolve("shared-data"), 2);
            Path first = temporary.resolve("failure-tile-0");
            Path broken = temporary.resolve("failure-tile-1/inputs");
            Files.createDirectories(broken);
            Files.writeString(broken.resolve("resolved-preset.json"), "unexpected retained artifact");
            assertEquals(1, PreviewWorker.run(batch.resolve("request.json")));
            assertEquals("complete", read(first.resolve("worker-result.json")).get("status").getAsString());
            assertEquals("failed", read(temporary.resolve("failure-tile-1/worker-result.json")).get("status").getAsString());
            assertTrue(Files.isRegularFile(first.resolve("task-started.json")));
            assertTrue(Files.isRegularFile(temporary.resolve("failure-tile-1/task-started.json")));
            assertFalse(Files.exists(temporary.resolve("failure-tile-2/task-started.json")), "Queued tasks must not be counted as started");
            String before = PreviewBundleWriter.sha256(first.resolve("worker-result.json"));
            assertEquals(1, PreviewWorker.run(batch.resolve("request.json")));
            assertEquals(before, PreviewBundleWriter.sha256(first.resolve("worker-result.json")));
            assertEquals(1, read(batch.resolve("batch-result.json")).getAsJsonArray("completedTaskIds").size());
            assertFalse(Files.exists(temporary.resolve("failure-tile-2/worker-result.json")));
        } finally { server.stop(0); reset(); }
    }

    @Test
    void sharedJvmLockRejectsAnotherWriterBeforeItCanTouchTaskInputs() throws Exception {
        HttpServer server = fixtureServer(new AtomicInteger());
        try {
            Path source = scenario(server);
            Path runtime = Files.createDirectory(temporary.resolve("shared-data"));
            Path batch = batch("locked", source, runtime, 1);
            try (FileChannel channel = FileChannel.open(runtime.resolve("worker.lock"), StandardOpenOption.CREATE, StandardOpenOption.WRITE);
                 var lock = channel.lock()) {
                assertEquals(1, PreviewWorker.run(batch.resolve("request.json")));
                assertEquals("failed", read(batch.resolve("batch-result.json")).get("status").getAsString());
                assertTrue(Files.isRegularFile(batch.resolve("owner.json")));
                assertFalse(Files.exists(temporary.resolve("locked-tile-0/worker-result.json")));
                assertFalse(Files.exists(temporary.resolve("locked-tile-0/task-started.json")));
            }
        } finally { server.stop(0); reset(); }
    }

    @Test
    void replacedControllerTokenFencesDelayedJvmLaunchBeforeRuntimeInitialization() throws Exception {
        HttpServer server = fixtureServer(new AtomicInteger());
        try {
            Path source = scenario(server);
            Path batch = batch("fenced", source, temporary.resolve("shared-data"), 1);
            JsonObject request = read(batch.resolve("request.json"));
            Path ownershipPath = Path.of(request.getAsJsonObject("ownership").get("path").getAsString());
            JsonObject replacement = read(ownershipPath);
            replacement.addProperty("token", "new-controller-token");
            Files.writeString(ownershipPath, replacement.toString());
            assertEquals(1, PreviewWorker.run(batch.resolve("request.json")));
            assertFalse(Files.exists(temporary.resolve("fenced-tile-0/worker-result.json")));
            assertFalse(Files.exists(temporary.resolve("fenced-tile-0/task-started.json")));
            assertFalse(Files.exists(temporary.resolve("shared-data/config")));
            assertTrue(read(batch.resolve("batch-result.json")).get("error").getAsString().contains("ownership changed"));
        } finally { server.stop(0); reset(); }
    }

    private Path scenario(HttpServer server) throws Exception {
        Path project = project();
        JsonObject document = read(project.resolve("fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json"));
        JsonObject overrides = document.getAsJsonObject("settings").getAsJsonObject("presetOverrides");
        String endpoint = "http://127.0.0.1:" + server.getAddress().getPort();
        for (String key : new String[] {"terrain_base_url", "biomes_base_url", "surface_water_base_url", "coastline_base_url"})
            overrides.addProperty(key, endpoint);
        overrides.getAsJsonObject("inland_water").addProperty("enabled", false);
        Path source = temporary.resolve("scenario.json");
        PreviewBundleWriter.writeJson(source, document);
        return source;
    }

    private Path batch(String name, Path scenario, Path runtime, int workers) throws Exception {
        Path output = Files.createDirectory(temporary.resolve(name + "-batch"));
        JsonObject batch = PreviewBundleWriter.record("preview-batch-request", name);
        batch.addProperty("output", output.toString()); batch.addProperty("scenario", scenario.toString());
        batch.addProperty("scenarioSha256", PreviewBundleWriter.sha256(scenario)); batch.addProperty("projectRoot", project().toString());
        batch.addProperty("dataDirectory", runtime.toString()); batch.addProperty("workers", workers);
        batch.add("layers", new JsonArray()); batch.add("codeIdentity", new JsonObject());
        Path fence = output.resolve("controller.lock");
        JsonObject owner = new JsonObject();
        owner.addProperty("token", name + "-token"); owner.addProperty("processId", ProcessHandle.current().pid());
        PreviewBundleWriter.writeJson(fence, owner);
        JsonObject ownership = new JsonObject();
        ownership.addProperty("path", fence.toString()); ownership.addProperty("token", name + "-token");
        batch.add("ownership", ownership);
        JsonObject global = new JsonObject();
        global.add("blockBounds", new PreviewPlanes.Bounds(-5, -3, 27, 29).toJson());
        global.addProperty("width", 8); global.addProperty("height", 8); global.addProperty("blocksPerPixel", 4);
        JsonArray tasks = new JsonArray();
        for (int tile = 0; tile < 4; tile++) {
            Path taskOutput = Files.createDirectory(temporary.resolve(name + "-tile-" + tile));
            JsonObject request = batch.deepCopy();
            request.addProperty("kind", "preview-request"); request.addProperty("id", name + "-tile-" + tile);
            request.addProperty("output", taskOutput.toString()); request.addProperty("blocksPerPixel", 4);
            int tx = tile % 2, tz = tile / 2;
            request.add("blockBounds", new PreviewPlanes.Bounds(-5 + tx * 16, -3 + tz * 16, 11 + tx * 16, 13 + tz * 16).toJson());
            request.add("globalGrid", global.deepCopy());
            JsonObject window = new JsonObject();
            window.addProperty("minColumn", tx * 4); window.addProperty("maxColumnExclusive", tx * 4 + 4);
            window.addProperty("minRow", tz * 4); window.addProperty("maxRowExclusive", tz * 4 + 4);
            request.add("sampleWindow", window);
            Path path = taskOutput.resolve("request.json");
            PreviewBundleWriter.writeJson(path, request);
            JsonObject task = new JsonObject(); task.addProperty("request", path.toString()); tasks.add(task);
        }
        batch.add("tasks", tasks);
        PreviewBundleWriter.writeJson(output.resolve("request.json"), batch);
        return output;
    }

    private static HttpServer fixtureServer(AtomicInteger downloads) throws Exception {
        BufferedImage image = new BufferedImage(EarthGenConfig.TILE_SIZE, EarthGenConfig.TILE_SIZE, BufferedImage.TYPE_INT_RGB);
        for (int z = 0; z < image.getHeight(); z++) for (int x = 0; x < image.getWidth(); x++) image.setRGB(x, z, 0x81f400);
        ByteArrayOutputStream output = new ByteArrayOutputStream(); ImageIO.write(image, "png", output);
        byte[] png = output.toByteArray();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            downloads.incrementAndGet(); exchange.sendResponseHeaders(200, png.length);
            try (var body = exchange.getResponseBody()) { body.write(png); }
            exchange.close();
        });
        server.start(); return server;
    }

    private static byte[] decode(Path root, JsonObject receipt, String name) throws Exception {
        Path plane = root.resolve(receipt.getAsJsonObject("fields").getAsJsonObject(name).get("path").getAsString());
        try (var stream = new GZIPInputStream(Files.newInputStream(plane))) { return stream.readAllBytes(); }
    }

    private static JsonObject read(Path path) throws Exception { return JsonParser.parseString(Files.readString(path)).getAsJsonObject(); }
    private static Path project() { return Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent(); }
    private static void reset() {
        TerrainServices.shutdown(); EarthGenConfig.resetActiveTerrainProfile();
        EarthGenConfig.setActiveMaxTerrainY(EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y); EarthGenConfig.setActiveZoom(EarthGenConfig.DEFAULT_ZOOM);
    }
}
