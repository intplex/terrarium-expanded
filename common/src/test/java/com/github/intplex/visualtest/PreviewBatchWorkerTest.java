package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.terrain.TerrainServices;
import com.github.intplex.earth.terrain.TerrariumRuntimeConfig;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.sun.net.httpserver.HttpServer;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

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

class PreviewBatchWorkerTest {
    @TempDir Path temporary;
    private final java.util.List<PreviewTestLeaseProcess> controllerLeases =
            new java.util.ArrayList<>();

    @AfterEach
    void releaseControllerLeases() throws Exception {
        for (var lease : controllerLeases) {
            lease.close();
        }
    }

    @Test
    void sampledDenseBatchInheritsSeedAndPublishesMeasuredSelectedColumns() throws Exception {
        HttpServer server = fixtureServer(new AtomicInteger());
        try {
            Path batch =
                    batch(
                            "sampled",
                            scenario(server),
                            temporary.resolve("runtime-data"),
                            8,
                            4,
                            true);
            Path requestPath = batch.resolve("request.json");
            JsonObject request = read(requestPath);
            request.addProperty("samplePercent", 25);
            request.addProperty("samplingSeed", "-893");
            Files.writeString(requestPath, request.toString());
            PreviewSelection selection = PreviewSelection.fromRequest(request);
            assertEquals(0, PreviewWorker.run(requestPath));
            JsonObject result = read(batch.resolve("batch-result.json"));
            int selected = 0, unselected = 0;
            for (int tile = 0; tile < 4; tile++) {
                Path output = temporary.resolve("sampled-tile-" + tile);
                JsonObject worker = read(output.resolve("worker-result.json"));
                JsonObject receipt =
                        read(
                                output.resolve(
                                        worker.getAsJsonObject("tile").get("path").getAsString()));
                assertEquals(selection.toJson(), worker.getAsJsonObject("selection"));
                assertEquals(selection.toJson(), receipt.getAsJsonObject("selection"));
                assertEquals(
                        selection.toJson(),
                        read(output.resolve("inputs/input-inventory.json"))
                                .getAsJsonObject("selection"));
                JsonObject bounds = receipt.getAsJsonObject("blockBounds");
                byte[] validity = decode(output, receipt, "columnValid");
                int expected = 0, index = 0;
                for (int z = bounds.get("minZ").getAsInt();
                        z < bounds.get("maxZExclusive").getAsInt();
                        z++) {
                    for (int x = bounds.get("minX").getAsInt();
                            x < bounds.get("maxXExclusive").getAsInt();
                            x++) {
                        boolean chosen = selection.selected(x, z);
                        if (chosen) {
                            expected++;
                            assertNotEquals(0, validity[index]);
                        } else {
                            assertEquals(0, validity[index]);
                        }
                        index++;
                    }
                }
                assertEquals(
                        expected,
                        worker.getAsJsonObject("statistics").get("selectedColumns").getAsInt());
                selected += expected;
                unselected += validity.length - expected;
            }
            assertEquals(selected, result.get("selectedColumns").getAsInt());
            assertEquals(unselected, result.get("unselectedColumns").getAsInt());
            assertTrue(selected > 0 && unselected > 0);
        } finally {
            server.stop(0);
            reset();
        }
    }

    @Test
    void mismatchedTaskSelectionFailsBeforeTerrainOrPayloadProduction() throws Exception {
        AtomicInteger downloads = new AtomicInteger();
        HttpServer server = fixtureServer(downloads);
        try {
            Path batch =
                    batch(
                            "mismatch-selection",
                            scenario(server),
                            temporary.resolve("runtime-data"),
                            8,
                            4,
                            true);
            Path taskPath = temporary.resolve("mismatch-selection-tile-0/request.json");
            JsonObject task = read(taskPath);
            task.addProperty("samplePercent", 25);
            task.addProperty("samplingSeed", "-893");
            Files.writeString(taskPath, task.toString());
            assertEquals(1, PreviewWorker.run(batch.resolve("request.json")));
            assertEquals(0, downloads.get());
            assertFalse(
                    Files.exists(temporary.resolve("mismatch-selection-tile-0/task-started.json")));
            assertEquals(
                    0, read(batch.resolve("batch-result.json")).get("selectedColumns").getAsInt());
        } finally {
            server.stop(0);
            reset();
        }
    }

    @Test
    void denseBatchPublishesEveryOwnedBlockWithNativeStorageMetadata() throws Exception {
        HttpServer server = fixtureServer(new AtomicInteger());
        try {
            Path batch =
                    batch("dense", scenario(server), temporary.resolve("runtime-data"), 8, 4, true);
            assertEquals(0, PreviewWorker.run(batch.resolve("request.json")));
            JsonObject result = read(batch.resolve("batch-result.json"));
            assertEquals(PreviewGrid.DENSE_MODE, result.get("generationMode").getAsString());
            int columns = 0;
            for (int tile = 0; tile < 4; tile++) {
                Path output = temporary.resolve("dense-tile-" + tile);
                JsonObject worker = read(output.resolve("worker-result.json"));
                JsonObject receipt =
                        read(
                                output.resolve(
                                        worker.getAsJsonObject("tile").get("path").getAsString()));
                JsonObject grid = receipt.getAsJsonObject("grid");
                assertEquals(PreviewGrid.DENSE_MODE, worker.get("generationMode").getAsString());
                assertEquals(PreviewGrid.DENSE_MODE, receipt.get("generationMode").getAsString());
                assertEquals(PreviewGrid.DENSE_STORAGE, grid.get("storagePolicy").getAsString());
                assertEquals(1, grid.get("blocksPerPixel").getAsInt());
                assertEquals(16, grid.get("width").getAsInt());
                assertEquals(16, grid.get("height").getAsInt());
                assertEquals(256 * Integer.BYTES, decode(output, receipt, "terrainY").length);
                columns +=
                        worker.getAsJsonObject("statistics").get("retainedBlockColumns").getAsInt();
            }
            assertEquals(32 * 32, columns);
        } finally {
            server.stop(0);
            reset();
        }
    }

    @Test
    void realProductionBatchRetainsFourTilesAndReusesDiskInputsWithNoWorld() throws Exception {
        AtomicInteger downloads = new AtomicInteger();
        HttpServer server = fixtureServer(downloads);
        try {
            Path source = scenario(server);
            Path runtime = temporary.resolve("runtime-data");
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
            Path configuration =
                    runtime.resolve("config").resolve(TerrariumRuntimeConfig.FILE_NAME);
            byte[] retainedConfiguration = Files.readAllBytes(configuration);
            Path warm = batch("warm", source, runtime, 32, 7);
            for (var task : read(warm.resolve("request.json")).getAsJsonArray("tasks")) {
                Path taskRequest = Path.of(task.getAsJsonObject().get("request").getAsString());
                JsonObject legacy = read(taskRequest);
                legacy.remove("workers");
                legacy.addProperty("ioWorkers", 99);
                Files.writeString(taskRequest, legacy.toString());
            }
            assertEquals(0, PreviewWorker.run(warm.resolve("request.json")));
            assertEquals(
                    coldDownloads,
                    downloads.get(),
                    "A matched profile must reuse its valid disk inputs on the warm batch");
            JsonObject warmBatchResult = read(warm.resolve("batch-result.json"));
            assertTrue(warmBatchResult.get("existingDiskCache").getAsBoolean());
            assertEquals(
                    32, warmBatchResult.getAsJsonObject("execution").get("workers").getAsInt());
            assertFalse(warmBatchResult.getAsJsonObject("execution").has("ioWorkers"));
            assertEquals(
                    4,
                    warmBatchResult
                            .getAsJsonObject("taskPhaseTotals")
                            .getAsJsonObject("resultPublication")
                            .get("count")
                            .getAsInt());
            assertTrue(
                    read(warm.resolve("batch-timings.json"))
                            .getAsJsonObject("timings")
                            .getAsJsonObject("phases")
                            .has("batchPublication"));
            assertArrayEquals(
                    retainedConfiguration,
                    Files.readAllBytes(configuration),
                    "Runtime tuning must preserve frozen configuration bytes");
            for (int tile = 0; tile < 4; tile++) {
                Path cold = temporary.resolve("cold-tile-" + tile),
                        warmed = temporary.resolve("warm-tile-" + tile);
                JsonObject coldResult = read(cold.resolve("worker-result.json"));
                JsonObject started = read(cold.resolve("task-started.json"));
                assertEquals("preview-task-started", started.get("kind").getAsString());
                assertEquals(coldResult.get("id"), started.get("id"));
                assertEquals(ProcessHandle.current().pid(), started.get("processId").getAsLong());
                assertDoesNotThrow(
                        () -> java.time.Instant.parse(started.get("startedAt").getAsString()));
                JsonObject tileReceipt =
                        read(
                                cold.resolve(
                                        coldResult
                                                .getAsJsonObject("tile")
                                                .get("path")
                                                .getAsString()));
                JsonObject warmResult = read(warmed.resolve("worker-result.json"));
                assertEquals(32, warmResult.getAsJsonObject("execution").get("workers").getAsInt());
                JsonObject phases =
                        read(warmed.resolve("worker-timings.json"))
                                .getAsJsonObject("timings")
                                .getAsJsonObject("phases");
                for (String phase :
                        new String[] {
                            "sampling",
                            "biomes",
                            "sourceInventoryArchive",
                            "numericEncodeWrite",
                            "cachePrune",
                            "inputMetadata",
                            "resultPublication"
                        }) {
                    assertTrue(
                            phases.getAsJsonObject(phase).get("elapsedSeconds").getAsDouble() >= 0,
                            phase);
                }
                JsonObject warmReceipt =
                        read(
                                warmed.resolve(
                                        warmResult
                                                .getAsJsonObject("tile")
                                                .get("path")
                                                .getAsString()));
                assertEquals(-5, tileReceipt.getAsJsonObject("grid").get("anchorX").getAsInt());
                assertEquals(-3, tileReceipt.getAsJsonObject("grid").get("anchorZ").getAsInt());
                for (String name : tileReceipt.getAsJsonObject("fields").keySet()) {
                    assertArrayEquals(
                            decode(cold, tileReceipt, name),
                            decode(warmed, warmReceipt, name),
                            name);
                }
            }
            try (var paths = Files.walk(temporary)) {
                assertFalse(
                        paths.anyMatch(path ->
                                path.getFileName().toString().equals("level.dat")
                                        || path.toString().endsWith(".mca")));
            }
        } finally {
            server.stop(0);
            reset();
        }
    }

    @Test
    void laterFailurePreservesEarlierPayloadReceiptAndRefusesRepublishingAttempt()
            throws Exception {
        HttpServer server = fixtureServer(new AtomicInteger());
        try {
            Path source = scenario(server);
            Path batch = batch("failure", source, temporary.resolve("runtime-data"), 2);
            Path first = temporary.resolve("failure-tile-0");
            Path broken = temporary.resolve("failure-tile-1/inputs");
            Files.createDirectories(broken);
            Files.writeString(
                    broken.resolve("resolved-preset.json"), "unexpected retained artifact");
            assertEquals(1, PreviewWorker.run(batch.resolve("request.json")));
            assertEquals(
                    "complete",
                    read(first.resolve("worker-result.json")).get("status").getAsString());
            assertEquals(
                    "failed",
                    read(temporary.resolve("failure-tile-1/worker-result.json"))
                            .get("status")
                            .getAsString());
            assertTrue(Files.isRegularFile(first.resolve("task-started.json")));
            assertTrue(Files.isRegularFile(temporary.resolve("failure-tile-1/task-started.json")));
            assertFalse(
                    Files.exists(temporary.resolve("failure-tile-2/task-started.json")),
                    "Queued tasks must not be counted as started");
            String before = PreviewBundleWriter.sha256(first.resolve("worker-result.json"));
            assertEquals(1, PreviewWorker.run(batch.resolve("request.json")));
            assertEquals(before, PreviewBundleWriter.sha256(first.resolve("worker-result.json")));
            assertEquals(
                    1,
                    read(batch.resolve("batch-result.json"))
                            .getAsJsonArray("completedTaskIds")
                            .size());
            assertFalse(Files.exists(temporary.resolve("failure-tile-2/worker-result.json")));
        } finally {
            server.stop(0);
            reset();
        }
    }

    @Test
    void sharedJvmLockRejectsAnotherWriterBeforeItCanTouchTaskInputs() throws Exception {
        HttpServer server = fixtureServer(new AtomicInteger());
        try {
            Path source = scenario(server);
            Path runtime = Files.createDirectory(temporary.resolve("runtime-data"));
            Path batch = batch("locked", source, runtime, 1);
            try (FileChannel channel =
                            FileChannel.open(
                                    runtime.resolve("worker.lock"),
                                    StandardOpenOption.CREATE,
                                    StandardOpenOption.WRITE);
                    var lock = channel.lock()) {
                assertEquals(1, PreviewWorker.run(batch.resolve("request.json")));
                assertEquals(
                        "failed",
                        read(batch.resolve("batch-result.json")).get("status").getAsString());
                assertTrue(Files.isRegularFile(batch.resolve("owner.json")));
                assertFalse(Files.exists(temporary.resolve("locked-tile-0/worker-result.json")));
                assertFalse(Files.exists(temporary.resolve("locked-tile-0/task-started.json")));
            }
        } finally {
            server.stop(0);
            reset();
        }
    }

    @Test
    void replacedControllerTokenFencesDelayedJvmLaunchBeforeRuntimeInitialization()
            throws Exception {
        HttpServer server = fixtureServer(new AtomicInteger());
        try {
            Path source = scenario(server);
            Path batch = batch("fenced", source, temporary.resolve("runtime-data"), 1);
            JsonObject request = read(batch.resolve("request.json"));
            Path ownershipPath =
                    Path.of(request.getAsJsonObject("ownership").get("path").getAsString());
            JsonObject replacement = read(ownershipPath);
            replacement.addProperty("token", "new-controller-token");
            Files.writeString(ownershipPath, replacement.toString());
            assertEquals(1, PreviewWorker.run(batch.resolve("request.json")));
            assertFalse(Files.exists(temporary.resolve("fenced-tile-0/worker-result.json")));
            assertFalse(Files.exists(temporary.resolve("fenced-tile-0/task-started.json")));
            assertFalse(Files.exists(temporary.resolve("runtime-data/config")));
            assertTrue(
                    read(batch.resolve("batch-result.json"))
                            .get("error")
                            .getAsString()
                            .contains("ownership changed"));
        } finally {
            server.stop(0);
            reset();
        }
    }

    private Path scenario(HttpServer server) throws Exception {
        Path project = project();
        JsonObject document =
                read(
                        project.resolve(
                                "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json"));
        JsonObject overrides =
                document.getAsJsonObject("settings").getAsJsonObject("presetOverrides");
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
        PreviewBundleWriter.writeJson(source, document);
        return source;
    }

    private Path batch(String name, Path scenario, Path runtime, int workers) throws Exception {
        return batch(name, scenario, runtime, workers, 4);
    }

    private Path batch(String name, Path scenario, Path runtime, int workers, int ioWorkers)
            throws Exception {
        return batch(name, scenario, runtime, workers, ioWorkers, false);
    }

    private Path batch(
            String name, Path scenario, Path runtime, int workers, int ioWorkers, boolean dense)
            throws Exception {
        int spacing = dense ? 1 : 4;
        Path output = Files.createDirectory(temporary.resolve(name + "-batch"));
        JsonObject batch = PreviewBundleWriter.record("preview-batch-request", name);
        batch.addProperty("output", output.toString());
        batch.addProperty("scenario", scenario.toString());
        batch.addProperty("scenarioSha256", PreviewBundleWriter.sha256(scenario));
        batch.addProperty("projectRoot", project().toString());
        batch.addProperty("dataDirectory", runtime.toString());
        batch.addProperty("workers", workers);
        batch.addProperty("ioWorkers", ioWorkers);
        batch.addProperty("keepSourceCache", true);
        batch.add("layers", new JsonArray());
        batch.add("codeIdentity", new JsonObject());
        if (dense) {
            batch.addProperty("generationMode", PreviewGrid.DENSE_MODE);
        }
        Path fence = output.resolve(".run.lock");
        Path controllerLease = output.resolve(".controller.lock");
        controllerLeases.add(PreviewTestLeaseProcess.start("file", controllerLease));
        JsonObject owner = new JsonObject();
        owner.addProperty("token", name + "-token");
        owner.addProperty("processId", ProcessHandle.current().pid());
        PreviewBundleWriter.writeJson(fence, owner);
        JsonObject ownership = new JsonObject();
        ownership.addProperty("path", fence.toString());
        ownership.addProperty("token", name + "-token");
        ownership.addProperty("lockPath", controllerLease.toString());
        batch.add("ownership", ownership);
        JsonObject global = new JsonObject();
        global.add("blockBounds", new PreviewPlanes.Bounds(-5, -3, 27, 29).toJson());
        global.addProperty("width", 32 / spacing);
        global.addProperty("height", 32 / spacing);
        global.addProperty("blocksPerPixel", spacing);
        if (dense) {
            global.addProperty("storagePolicy", PreviewGrid.DENSE_STORAGE);
        }
        JsonArray tasks = new JsonArray();
        for (int tile = 0; tile < 4; tile++) {
            Path taskOutput = Files.createDirectory(temporary.resolve(name + "-tile-" + tile));
            JsonObject request = batch.deepCopy();
            request.addProperty("kind", "preview-request");
            request.addProperty("id", name + "-tile-" + tile);
            request.addProperty("output", taskOutput.toString());
            request.addProperty("blocksPerPixel", spacing);
            int tx = tile % 2, tz = tile / 2;
            request.add(
                    "blockBounds",
                    new PreviewPlanes.Bounds(-5 + tx * 16, -3 + tz * 16, 11 + tx * 16, 13 + tz * 16)
                            .toJson());
            request.add("globalGrid", global.deepCopy());
            JsonObject window = new JsonObject();
            window.addProperty("minColumn", tx * 16 / spacing);
            window.addProperty("maxColumnExclusive", (tx + 1) * 16 / spacing);
            window.addProperty("minRow", tz * 16 / spacing);
            window.addProperty("maxRowExclusive", (tz + 1) * 16 / spacing);
            request.add("sampleWindow", window);
            Path path = taskOutput.resolve("request.json");
            PreviewBundleWriter.writeJson(path, request);
            JsonObject task = new JsonObject();
            task.addProperty("request", path.toString());
            tasks.add(task);
        }
        batch.add("tasks", tasks);
        PreviewBundleWriter.writeJson(output.resolve("request.json"), batch);
        return output;
    }

    private static HttpServer fixtureServer(AtomicInteger downloads) throws Exception {
        BufferedImage image =
                new BufferedImage(
                        EarthGenConfig.TILE_SIZE,
                        EarthGenConfig.TILE_SIZE,
                        BufferedImage.TYPE_INT_RGB);
        for (int z = 0; z < image.getHeight(); z++) {
            for (int x = 0; x < image.getWidth(); x++) {
                image.setRGB(x, z, 0x81f400);
            }
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        ImageIO.write(image, "png", output);
        byte[] png = output.toByteArray();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext(
                "/",
                exchange -> {
                    downloads.incrementAndGet();
                    exchange.sendResponseHeaders(200, png.length);
                    try (var body = exchange.getResponseBody()) {
                        body.write(png);
                    }
                    exchange.close();
                });
        server.start();
        return server;
    }

    private static byte[] decode(Path root, JsonObject receipt, String name) throws Exception {
        Path plane =
                root.resolve(
                        receipt.getAsJsonObject("fields")
                                .getAsJsonObject(name)
                                .get("path")
                                .getAsString());
        try (var stream = new GZIPInputStream(Files.newInputStream(plane))) {
            return stream.readAllBytes();
        }
    }

    private static JsonObject read(Path path) throws Exception {
        return JsonParser.parseString(Files.readString(path)).getAsJsonObject();
    }

    private static Path project() {
        return Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
    }

    private static void reset() {
        TerrainServices.shutdown();
        EarthGenConfig.resetActiveTerrainProfile();
        EarthGenConfig.setActiveMaxTerrainY(EarthGenConfig.DEFAULT_MAX_MOUNTAIN_Y);
        EarthGenConfig.setActiveZoom(EarthGenConfig.DEFAULT_ZOOM);
    }
}
