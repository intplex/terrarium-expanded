package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import com.github.intplex.earth.terrain.TerrainChunkView;
import com.github.intplex.earth.terrain.WaterBodyKind;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashSet;
import java.util.Set;
import java.util.zip.GZIPInputStream;

class PreviewPlanesTest {
    @TempDir Path output;

    @Test
    void denseTileRetainsEveryBlockAndVisitsEachChunkOnceAcrossWorkerCounts() {
        PreviewPlanes.Bounds bounds = new PreviewPlanes.Bounds(-257, -255, 255, 257);
        JsonObject global =
                JsonParser.parseString(
                                "{\"blockBounds\":{\"minX\":-16384,\"minZ\":-16384,\"maxXExclusive\":16384,\"maxZExclusive\":16384},\"width\":32768,\"height\":32768,\"blocksPerPixel\":1,\"storagePolicy\":\"tiled-block-columns-v1\"}")
                        .getAsJsonObject();
        JsonObject window =
                JsonParser.parseString(
                                "{\"minColumn\":16127,\"maxColumnExclusive\":16639,\"minRow\":16129,\"maxRowExclusive\":16641}")
                        .getAsJsonObject();
        PreviewGrid grid = PreviewGrid.create(bounds, 1, global, window, PreviewGrid.DENSE_MODE);
        PreviewPlanes reference = null;
        for (int workers : new int[] {1, 8, 32}) {
            PreviewPlanes planes = new PreviewPlanes(grid);
            Set<String> visited = java.util.concurrent.ConcurrentHashMap.newKeySet();
            planes.sample(
                    (x, z) -> {
                        int cx = Math.floorDiv(x, 16) * 16, cz = Math.floorDiv(z, 16) * 16;
                        assertTrue(
                                visited.add(cx + "," + cz),
                                "Every touched chunk must have one model acquisition per tile");
                        return new FixtureSnapshot(cx, cz);
                    },
                    63,
                    workers);
            assertEquals(512, planes.width);
            assertEquals(512, planes.height);
            assertEquals(33 * 33, visited.size());
            assertEquals(33 * 33, planes.snapshots);
            assertEquals(262143, planes.statistics().get("validSamples").getAsInt());
            if (reference == null) {
                reference = planes;
            } else {
                for (var plane : reference.integers.entrySet()) {
                    assertArrayEquals(
                            plane.getValue(), planes.integers.get(plane.getKey()), plane.getKey());
                }
                for (var plane : reference.bytes.entrySet()) {
                    assertArrayEquals(
                            plane.getValue(), planes.bytes.get(plane.getKey()), plane.getKey());
                }
            }
        }
        for (int row = 0; row < reference.height; row++) {
            for (int column = 0; column < reference.width; column++) {
                int x = bounds.minX() + column, z = bounds.minZ() + row;
                assertEquals(x, reference.sampleX(column));
                assertEquals(z, reference.sampleZ(row));
                if (x == 4 && z == 3) {
                    continue;
                }
                assertEquals(
                        x == 1 && z == -1 ? 0 : x * 10 + z,
                        reference.integers.get("terrainY")[row * reference.width + column]);
            }
        }
    }

    @Test
    void completedSlotsAreRefilledWhileAnEarlierSourceLookupStillWaits() {
        var thirdStarted = new java.util.concurrent.CountDownLatch(1);
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 64, 16), 16);
        planes.sample(
                (x, z) -> {
                    if (x == 8) {
                        try {
                            assertTrue(
                                    thirdStarted.await(5, java.util.concurrent.TimeUnit.SECONDS),
                                    "The idle slot must accept the third snapshot before the first completes");
                        } catch (InterruptedException cancelled) {
                            Thread.currentThread().interrupt();
                            throw new java.util.concurrent.CancellationException();
                        }
                    }
                    if (x == 24) {
                        thirdStarted.countDown();
                    }
                    return new FixtureSnapshot(Math.floorDiv(x, 16) * 16, 0);
                },
                63,
                2);
        assertEquals(4, planes.snapshots);
    }

    @Test
    void firstEightBlockedRequestsCoverAllFourTileQuadrants() throws Exception {
        var firstWave = new java.util.concurrent.CountDownLatch(8);
        var release = new java.util.concurrent.CountDownLatch(1);
        var arrivals = new java.util.concurrent.atomic.AtomicInteger();
        Set<Integer> quadrants = java.util.concurrent.ConcurrentHashMap.newKeySet();
        var coordinator = java.util.concurrent.Executors.newSingleThreadExecutor();
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 512, 512), 32);
        var sampling =
                coordinator.submit(() ->
                        planes.sample(
                                (x, z) -> {
                                    if (arrivals.incrementAndGet() <= 8) {
                                        quadrants.add((x >= 256 ? 1 : 0) | (z >= 256 ? 2 : 0));
                                        firstWave.countDown();
                                        try {
                                            assertTrue(
                                                    release.await(
                                                            10,
                                                            java.util.concurrent.TimeUnit.SECONDS));
                                        } catch (InterruptedException cancelled) {
                                            Thread.currentThread().interrupt();
                                            throw new java.util.concurrent.CancellationException();
                                        }
                                    }
                                    return new FixtureSnapshot(
                                            Math.floorDiv(x, 16) * 16, Math.floorDiv(z, 16) * 16);
                                },
                                63,
                                8));
        try {
            assertTrue(firstWave.await(5, java.util.concurrent.TimeUnit.SECONDS));
            assertEquals(Set.of(0, 1, 2, 3), quadrants);
            assertEquals(
                    8,
                    arrivals.get(),
                    "The scheduler must keep the initial in-flight bound while every source is gated");
            release.countDown();
            sampling.get(10, java.util.concurrent.TimeUnit.SECONDS);
            assertEquals(256, planes.snapshots);
        } finally {
            release.countDown();
            sampling.cancel(true);
            coordinator.shutdownNow();
            assertTrue(coordinator.awaitTermination(10, java.util.concurrent.TimeUnit.SECONDS));
        }
    }

    @Test
    void spatialOrderRetainsEveryCoordinateExactlyOnceForRectanglesAndClippedEdges() {
        for (var bounds :
                new PreviewPlanes.Bounds[] {
                    new PreviewPlanes.Bounds(-21, -19, 300, 45),
                    new PreviewPlanes.Bounds(-5, 0, 504, 1),
                    new PreviewPlanes.Bounds(0, 0, 17, 65)
                }) {
            for (int spacing : new int[] {1, 4, 16, 32}) {
                PreviewPlanes serial = new PreviewPlanes(bounds, spacing),
                        parallel = new PreviewPlanes(bounds, spacing);
                serial.sample(
                        (x, z) ->
                                new FixtureSnapshot(
                                        Math.floorDiv(x, 16) * 16, Math.floorDiv(z, 16) * 16),
                        63);
                Set<String> visited = java.util.concurrent.ConcurrentHashMap.newKeySet();
                parallel.sample(
                        (x, z) -> {
                            int cx = Math.floorDiv(x, 16) * 16, cz = Math.floorDiv(z, 16) * 16;
                            assertTrue(
                                    visited.add(cx + "," + cz),
                                    "A chunk job must never be scheduled twice");
                            return new FixtureSnapshot(cx, cz);
                        },
                        63,
                        8);
                assertEquals(serial.snapshots, parallel.snapshots);
                assertEquals(serial.snapshots, visited.size());
                serial.integers.forEach((name, values) ->
                        assertArrayEquals(values, parallel.integers.get(name), name));
                serial.bytes.forEach((name, values) ->
                        assertArrayEquals(values, parallel.bytes.get(name), name));
            }
        }
    }

    @Test
    void onePoolReusesItsThreadsAcrossTilesAndClosesEveryWorker() {
        Set<Thread> threads = java.util.concurrent.ConcurrentHashMap.newKeySet();
        try (var pool = new PreviewSnapshotPool(2)) {
            for (int tile = 0; tile < 3; tile++) {
                PreviewPlanes planes =
                        new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 32, 16), 16);
                planes.sample(
                        (x, z) -> {
                            threads.add(Thread.currentThread());
                            return new FixtureSnapshot(Math.floorDiv(x, 16) * 16, 0);
                        },
                        63,
                        pool);
            }
            assertEquals(2, threads.size());
        }
        assertTrue(threads.stream().noneMatch(Thread::isAlive));
    }

    @Test
    void clippedNegativeGridVisitsEachRetainedSnapshotOnceAndPreservesDryZero() throws Exception {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(-5, -3, 5, 4), 4);
        Set<String> snapshots = new HashSet<>();
        planes.sample(
                (x, z) -> {
                    assertTrue(
                            snapshots.add(Math.floorDiv(x, 16) + "," + Math.floorDiv(z, 16)),
                            "Snapshot acquired more than once");
                    return new FixtureSnapshot(
                            Math.floorDiv(x, 16) * 16, Math.floorDiv(z, 16) * 16);
                },
                63);
        assertEquals(3, planes.width);
        assertEquals(2, planes.height);
        assertArrayEquals(
                new int[] {-3, 1, 4},
                new int[] {planes.sampleX(0), planes.sampleX(1), planes.sampleX(2)});
        assertArrayEquals(new int[] {-1, 3}, new int[] {planes.sampleZ(0), planes.sampleZ(1)});
        assertEquals(4, snapshots.size());
        assertArrayEquals(new int[] {-31, 0, 39, -27, 13, 0}, planes.integers.get("terrainY"));
        assertArrayEquals(new byte[] {1, 1, 1, 1, 1, 2}, planes.bytes.get("columnValid"));
        assertArrayEquals(
                new byte[] {2, 2, 2, 2, 2, 0}, planes.bytes.get("mappedWaterSurfaceYValid"));
        assertEquals(1, planes.statistics().get("degradedSamples").getAsInt());
        assertEquals(-31, planes.statistics().getAsJsonObject("terrainY").get("min").getAsInt());
        assertEquals(39, planes.statistics().getAsJsonObject("terrainY").get("max").getAsInt());
        JsonObject reference = new PreviewBundleWriter(output).writeTile(planes, 0.25);
        JsonObject tile =
                JsonParser.parseString(
                                Files.readString(
                                        output.resolve(reference.get("path").getAsString())))
                        .getAsJsonObject();
        JsonObject field = tile.getAsJsonObject("fields").getAsJsonObject("terrainY");
        assertEquals("int32", field.get("type").getAsString());
        try (var stream =
                new GZIPInputStream(
                        Files.newInputStream(output.resolve(field.get("path").getAsString())))) {
            byte[] decoded = stream.readAllBytes();
            assertEquals(24, decoded.length);
            ByteBuffer values = ByteBuffer.wrap(decoded).order(ByteOrder.LITTLE_ENDIAN);
            for (int expected : planes.integers.get("terrainY")) {
                assertEquals(expected, values.getInt());
            }
        }
        assertThrows(Exception.class, () -> new PreviewBundleWriter(output).writeTile(planes, 1));
    }

    @Test
    void biomeDictionaryIsSortedAndUnsignedPlaneRetainsIdsAndMissingSamples() throws Exception {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(-5, -3, 5, 4), 4);
        planes.sample(
                (x, z) -> new FixtureSnapshot(Math.floorDiv(x, 16) * 16, Math.floorDiv(z, 16) * 16),
                63);
        planes.sampleBiomes((x, z) -> x < 0 ? "minecraft:river" : "minecraft:forest");
        assertEquals(
                java.util.List.of("minecraft:forest", "minecraft:river"), planes.biomeDictionary);
        assertArrayEquals(new int[] {1, 0, 0, 1, 0, 0}, planes.integers.get("biomeId"));
        assertArrayEquals(new byte[] {1, 1, 1, 1, 1, 0}, planes.bytes.get("biomeIdValid"));
        JsonObject reference = new PreviewBundleWriter(output).writeTile(planes, 0.25);
        JsonObject tile =
                JsonParser.parseString(
                                Files.readString(
                                        output.resolve(reference.get("path").getAsString())))
                        .getAsJsonObject();
        JsonObject field = tile.getAsJsonObject("fields").getAsJsonObject("biomeId");
        assertEquals("uint32", field.get("type").getAsString());
        assertEquals("registry-id-index", field.get("units").getAsString());
        assertEquals("biomeIdValid", field.get("validity").getAsString());
        assertEquals("minecraft:forest", field.getAsJsonArray("dictionary").get(0).getAsString());
        assertEquals(5, tile.getAsJsonObject("statistics").get("biomeValidSamples").getAsInt());
        assertEquals(
                2,
                tile.getAsJsonObject("statistics")
                        .getAsJsonObject("biomeSampleCounts")
                        .get("minecraft:river")
                        .getAsInt());
        assertEquals(
                "surface-only-quart-v1",
                tile.getAsJsonObject("biomeSampling").get("policy").getAsString());
        try (var stream =
                new GZIPInputStream(
                        Files.newInputStream(output.resolve(field.get("path").getAsString())))) {
            ByteBuffer values =
                    ByteBuffer.wrap(stream.readAllBytes()).order(ByteOrder.LITTLE_ENDIAN);
            for (int expected : planes.integers.get("biomeId")) {
                assertEquals(expected, values.getInt());
            }
        }
    }

    @Test
    void sparseAndClippedBiomeGridsReadOnlyTheFirstValidBlockPerQuart() {
        for (int spacing : new int[] {1, 2, 4, 8}) {
            PreviewPlanes planes =
                    new PreviewPlanes(new PreviewPlanes.Bounds(-11, -6, 12, 9), spacing);
            byte[] valid = planes.bytes.get("columnValid");
            var firstBlocks = new java.util.LinkedHashMap<String, String>();
            for (int i = 0; i < valid.length; i++) {
                int x = planes.sampleX(i % planes.width), z = planes.sampleZ(i / planes.width);
                int qx = Math.floorDiv(x, 4), qz = Math.floorDiv(z, 4);
                if (qx == 0 && qz == 0 || i % 5 == 0) {
                    continue;
                }
                valid[i] = (byte) (i % 7 == 0 ? 2 : 1);
                if (valid[i] == 1) {
                    firstBlocks.putIfAbsent(qx + "," + qz, x + "," + z);
                }
            }
            var visits = new java.util.ArrayList<String>();
            planes.sampleBiomes((x, z) -> {
                visits.add(x + "," + z);
                return Math.floorDiv(x, 4) < Math.floorDiv(z, 4)
                        ? "minecraft:river"
                        : "minecraft:forest";
            });
            assertEquals(java.util.List.copyOf(firstBlocks.values()), visits);
            int[] ids = planes.integers.get("biomeId");
            for (int i = 0; i < valid.length; i++) {
                assertEquals(valid[i] == 1 ? 1 : 0, planes.bytes.get("biomeIdValid")[i]);
                if (valid[i] != 1) {
                    assertEquals(0, ids[i]);
                    continue;
                }
                int qx = Math.floorDiv(planes.sampleX(i % planes.width), 4);
                int qz = Math.floorDiv(planes.sampleZ(i / planes.width), 4);
                assertEquals(
                        qx < qz ? "minecraft:river" : "minecraft:forest",
                        planes.biomeDictionary.get(ids[i]));
            }
        }
    }

    @Test
    void emptyAndInvalidBiomeSourcesCannotFabricateAnId() {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(-2, -1, 2, 3), 1);
        planes.sampleBiomes((x, z) -> fail("Missing columns must not be sampled"));
        assertTrue(planes.biomeDictionary.isEmpty());
        assertEquals(0, planes.statistics().get("biomeValidSamples").getAsInt());
        planes.bytes.get("columnValid")[1] = 1;
        assertThrows(IllegalArgumentException.class, () -> planes.sampleBiomes((x, z) -> "bad id"));
        assertThrows(IllegalArgumentException.class, () -> planes.sampleBiomes((x, z) -> null));
    }

    @Test
    void samplingExceptionsNeverProduceATileReceipt() {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 1, 1), 1);
        assertThrows(
                IllegalStateException.class,
                () ->
                        planes.sample(
                                (x, z) -> {
                                    throw new IllegalStateException(
                                            "Required terrain tile download failed");
                                },
                                63));
        assertFalse(Files.exists(output.resolve("tiles/0000/attempt-1/tile.json")));
    }

    @Test
    void sharedAsymmetricFixtureRoundTripsEveryPlaneAcrossJavaAndPython() throws Exception {
        Path project =
                Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        Path fixtureRoot = project.resolve("scripts/visualtest/tests/fixtures/preview-v1");
        JsonObject fixture =
                JsonParser.parseString(Files.readString(fixtureRoot.resolve("fixture.json")))
                        .getAsJsonObject();
        assertEquals(9007199254740993L, Long.parseLong(fixture.get("seed").getAsString()));
        PreviewPlanes planes =
                new PreviewPlanes(
                        PreviewPlanes.Bounds.fromJson(fixture.getAsJsonObject("blockBounds")),
                        fixture.get("blocksPerPixel").getAsInt());
        JsonObject expected = fixture.getAsJsonObject("planes");
        for (var plane : planes.integers.entrySet()) {
            for (int i = 0; i < plane.getValue().length; i++) {
                plane.getValue()[i] = expected.getAsJsonArray(plane.getKey()).get(i).getAsInt();
            }
        }
        for (var plane : planes.bytes.entrySet()) {
            for (int i = 0; i < plane.getValue().length; i++) {
                plane.getValue()[i] =
                        (byte) expected.getAsJsonArray(plane.getKey()).get(i).getAsInt();
            }
        }
        planes.snapshots = 4;
        PreviewBundleWriter writer = new PreviewBundleWriter(output);
        JsonObject reference = writer.writeTile(planes, 0);
        JsonObject actual =
                JsonParser.parseString(
                                Files.readString(
                                        output.resolve(reference.get("path").getAsString())))
                        .getAsJsonObject();
        JsonObject checked =
                JsonParser.parseString(
                                Files.readString(
                                        fixtureRoot.resolve("tiles/0000/attempt-1/tile.json")))
                        .getAsJsonObject();
        JsonObject actualStatistics = actual.getAsJsonObject("statistics");
        checked.getAsJsonObject("statistics")
                .entrySet()
                .forEach(entry ->
                        assertEquals(
                                entry.getValue(),
                                actualStatistics.get(entry.getKey()),
                                entry.getKey()));
        assertEquals(6, actualStatistics.get("selectedColumns").getAsInt());
        assertEquals(0, actualStatistics.get("unselectedColumns").getAsInt());
        assertEquals(100, actualStatistics.get("samplePercent").getAsDouble());
        for (String name : actual.getAsJsonObject("fields").keySet()) {
            JsonObject field = actual.getAsJsonObject("fields").getAsJsonObject(name);
            JsonObject checkedField = checked.getAsJsonObject("fields").getAsJsonObject(name);
            for (String key :
                    new String[] {"shape", "type", "decodedLength", "validity", "codes"}) {
                assertEquals(checkedField.get(key), field.get(key), name + ":" + key);
            }
            byte[] decoded;
            try (var input =
                    new GZIPInputStream(
                            Files.newInputStream(
                                    output.resolve(field.get("path").getAsString())))) {
                decoded = input.readAllBytes();
            }
            try (var input =
                    new GZIPInputStream(
                            Files.newInputStream(
                                    fixtureRoot.resolve(checkedField.get("path").getAsString())))) {
                assertArrayEquals(input.readAllBytes(), decoded, name);
            }
            assertEquals(
                    field.get("sha256").getAsString(),
                    PreviewBundleWriter.sha256(output.resolve(field.get("path").getAsString())));
        }
    }

    @Test
    void invalidExtentsSpacingAndFractionalIntegersAreRejected() {
        assertThrows(
                IllegalArgumentException.class,
                () -> new PreviewPlanes.Bounds(Integer.MIN_VALUE, 0, Integer.MAX_VALUE, 1));
        assertThrows(IllegalArgumentException.class, () -> new PreviewPlanes.Bounds(0, 0, 513, 1));
        assertThrows(IllegalArgumentException.class, () -> new PreviewPlanes.Bounds(0, 0, 0, 1));
        assertThrows(
                IllegalArgumentException.class,
                () -> new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 10, 1), 3));
        JsonObject bounds =
                JsonParser.parseString(
                                "{\"minX\":1.5,\"minZ\":0,\"maxXExclusive\":2,\"maxZExclusive\":1}")
                        .getAsJsonObject();
        assertThrows(IllegalArgumentException.class, () -> PreviewPlanes.Bounds.fromJson(bounds));
    }

    @Test
    void globalGridMatchesFourSplitTilesForNegativeUnalignedBoundsCoarseSpacingAndWorkerOrders()
            throws Exception {
        PreviewPlanes.Bounds full = new PreviewPlanes.Bounds(-21, -19, 43, 45);
        for (int spacing : new int[] {1, 4, 64}) {
            PreviewPlanes whole = new PreviewPlanes(full, spacing);
            whole.sample(
                    (x, z) ->
                            new FixtureSnapshot(
                                    Math.floorDiv(x, 16) * 16, Math.floorDiv(z, 16) * 16),
                    63);
            JsonObject global = new JsonObject();
            global.add("blockBounds", full.toJson());
            global.addProperty("width", whole.width);
            global.addProperty("height", whole.height);
            global.addProperty("blocksPerPixel", spacing);
            for (int workers : new int[] {1, 4, 8, 32}) {
                Set<Integer> owners = new HashSet<>();
                // Reverse the execution order, as when pending tiles resume out of order.
                for (int tile = 3; tile >= 0; tile--) {
                    int minX = full.minX() + (tile % 2) * 32, minZ = full.minZ() + (tile / 2) * 32;
                    int c0 = 0, c1 = 0, r0 = 0, r1 = 0;
                    while (c0 < whole.width && whole.sampleX(c0) < minX) {
                        c0++;
                    }
                    c1 = c0;
                    while (c1 < whole.width && whole.sampleX(c1) < minX + 32) {
                        c1++;
                    }
                    while (r0 < whole.height && whole.sampleZ(r0) < minZ) {
                        r0++;
                    }
                    r1 = r0;
                    while (r1 < whole.height && whole.sampleZ(r1) < minZ + 32) {
                        r1++;
                    }
                    if (c0 == c1 || r0 == r1) {
                        continue;
                    }
                    JsonObject window = new JsonObject();
                    window.addProperty("minColumn", c0);
                    window.addProperty("maxColumnExclusive", c1);
                    window.addProperty("minRow", r0);
                    window.addProperty("maxRowExclusive", r1);
                    PreviewPlanes split =
                            new PreviewPlanes(
                                    new PreviewPlanes.Bounds(minX, minZ, minX + 32, minZ + 32),
                                    spacing,
                                    global,
                                    window);
                    split.sample(
                            (x, z) ->
                                    new FixtureSnapshot(
                                            Math.floorDiv(x, 16) * 16, Math.floorDiv(z, 16) * 16),
                            63,
                            workers);
                    for (int v = 0; v < split.height; v++) {
                        for (int u = 0; u < split.width; u++) {
                            int local = v * split.width + u,
                                    scored = (v + r0) * whole.width + u + c0;
                            assertTrue(
                                    owners.add(scored),
                                    "A retained global sample has multiple tile owners");
                            assertEquals(whole.sampleX(u + c0), split.sampleX(u));
                            assertEquals(whole.sampleZ(v + r0), split.sampleZ(v));
                            whole.integers.forEach((name, values) ->
                                    assertEquals(
                                            values[scored], split.integers.get(name)[local], name));
                            whole.bytes.forEach((name, values) ->
                                    assertEquals(
                                            values[scored], split.bytes.get(name)[local], name));
                        }
                    }
                    if (spacing == 4 && workers == 4 && tile == 0) {
                        JsonObject reference = new PreviewBundleWriter(output).writeTile(split, 0);
                        JsonObject receipt =
                                JsonParser.parseString(
                                                Files.readString(
                                                        output.resolve(
                                                                reference
                                                                        .get("path")
                                                                        .getAsString())))
                                        .getAsJsonObject();
                        assertEquals(global, receipt.getAsJsonObject("globalGrid"));
                        assertEquals(window, receipt.getAsJsonObject("sampleWindow"));
                        assertEquals(
                                -21, receipt.getAsJsonObject("grid").get("anchorX").getAsInt());
                    }
                }
                assertEquals(whole.width * whole.height, owners.size());
            }
        }
    }

    @Test
    void regionalWindowsRejectOutOfOwnerSamplesAndMismatchedDimensions() {
        JsonObject global =
                JsonParser.parseString(
                                "{\"blockBounds\":{\"minX\":-21,\"minZ\":-19,\"maxXExclusive\":43,\"maxZExclusive\":45},\"width\":16,\"height\":16,\"blocksPerPixel\":4}")
                        .getAsJsonObject();
        JsonObject window =
                JsonParser.parseString(
                                "{\"minColumn\":0,\"maxColumnExclusive\":8,\"minRow\":0,\"maxRowExclusive\":8}")
                        .getAsJsonObject();
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new PreviewPlanes(
                                new PreviewPlanes.Bounds(11, 13, 43, 45), 4, global, window));
        global.addProperty("width", 17);
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new PreviewPlanes(
                                new PreviewPlanes.Bounds(-21, -19, 11, 13), 4, global, window));
        PreviewPlanes local = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 1, 1), 1);
        assertThrows(IllegalArgumentException.class, () -> local.sample((x, z) -> null, 63, 0));
        assertThrows(IllegalArgumentException.class, () -> local.sample((x, z) -> null, 63, 33));
    }

    @Test
    void cancellationStopsBeforeAcquiringAnotherSnapshot() {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 32, 32), 1);
        Thread.currentThread().interrupt();
        try {
            assertThrows(
                    java.util.concurrent.CancellationException.class,
                    () ->
                            planes.sample(
                                    (x, z) -> {
                                        fail("Cancelled sampling must not acquire a snapshot");
                                        return null;
                                    },
                                    63));
        } finally {
            Thread.interrupted();
        }
    }

    @Test
    void oceanClassificationAndOneBlockBandRemainDistinctAtDifferentSeaLevels() {
        for (int seaLevel : new int[] {63, 81}) {
            PreviewPlanes shallow =
                    waterColumn(
                            new WaterColumnSnapshot(
                                    seaLevel - 1,
                                    true,
                                    false,
                                    WaterBodyKind.NONE,
                                    0,
                                    true,
                                    true,
                                    true,
                                    true),
                            seaLevel);
            assertEquals(1, shallow.bytes.get("oceanMask")[0]);
            assertEquals(2, shallow.bytes.get("mappedWaterSurfaceYValid")[0]);
            PreviewPlanes deeper =
                    waterColumn(
                            new WaterColumnSnapshot(
                                    seaLevel - 2,
                                    true,
                                    false,
                                    WaterBodyKind.NONE,
                                    0,
                                    true,
                                    true,
                                    true,
                                    true),
                            seaLevel);
            assertEquals(1, deeper.bytes.get("oceanMask")[0]);
            assertEquals(1, deeper.bytes.get("mappedWaterSurfaceYValid")[0]);
            assertEquals(seaLevel - 1, deeper.integers.get("mappedWaterSurfaceY")[0]);
        }
    }

    @Test
    void overlappingOutOfRangeHeadsAndMissingSupportAreRetainedWithoutErasingOcean() {
        PreviewPlanes planes =
                waterColumn(
                        new WaterColumnSnapshot(
                                40, true, true, WaterBodyKind.LAKE, 320, true, false, false, false),
                        63);
        assertEquals(1, planes.bytes.get("oceanMask")[0]);
        assertEquals(1, planes.bytes.get("inlandWaterInterior")[0]);
        assertEquals(1, planes.bytes.get("waterBodyKind")[0]);
        assertEquals(320, planes.integers.get("inlandWaterY")[0]);
        assertEquals(320, planes.integers.get("mappedWaterSurfaceY")[0]);
        assertEquals(1, planes.bytes.get("mappedWaterSurfaceYValid")[0]);
        assertEquals(0, planes.bytes.get("waterDataComplete")[0]);
        assertEquals(0, planes.bytes.get("sourceWaterDataAvailable")[0]);
        assertEquals(0, planes.bytes.get("sourceWaterPixelKnown")[0]);
        assertEquals(1, planes.statistics().get("degradedSamples").getAsInt());
    }

    @Test
    void dryInteriorDepressionAndDisabledInlandWaterDoNotInventAHead() {
        PreviewPlanes depression =
                waterColumn(
                        new WaterColumnSnapshot(
                                -20, false, true, WaterBodyKind.NONE, -64, true, true, true, true),
                        63);
        assertEquals(1, depression.bytes.get("inlandWaterInterior")[0]);
        assertEquals(2, depression.bytes.get("inlandWaterYValid")[0]);
        assertEquals(2, depression.bytes.get("mappedWaterSurfaceYValid")[0]);
        PreviewPlanes disabled =
                waterColumn(
                        new WaterColumnSnapshot(
                                40, true, true, WaterBodyKind.LAKE, 75, false, true, true, true),
                        63);
        assertEquals(0, disabled.bytes.get("inlandWaterEnabled")[0]);
        assertEquals(2, disabled.bytes.get("inlandWaterYValid")[0]);
        assertEquals(62, disabled.integers.get("mappedWaterSurfaceY")[0]);
        assertEquals(0, disabled.statistics().get("degradedSamples").getAsInt());
    }

    @Test
    void anApplicableInlandCandidateIsRetainedEvenWhenBedHasNoEligibleBand() {
        PreviewPlanes planes =
                waterColumn(
                        new WaterColumnSnapshot(
                                80, false, true, WaterBodyKind.RIVER, 75, true, true, true, false),
                        63);
        assertEquals(2, planes.bytes.get("waterBodyKind")[0]);
        assertEquals(75, planes.integers.get("inlandWaterY")[0]);
        assertEquals(75, planes.integers.get("mappedWaterSurfaceY")[0]);
        assertEquals(1, planes.bytes.get("inlandWaterYValid")[0]);
        assertEquals(1, planes.bytes.get("mappedWaterSurfaceYValid")[0]);
        assertEquals(1, planes.bytes.get("sourceWaterDataAvailable")[0]);
        assertEquals(0, planes.bytes.get("sourceWaterPixelKnown")[0]);
    }

    private static PreviewPlanes waterColumn(TerrainChunkView snapshot, int seaLevel) {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 1, 1), 1);
        planes.sample((x, z) -> snapshot, seaLevel);
        return planes;
    }

    private record WaterColumnSnapshot(
            int bed,
            boolean ocean,
            boolean interior,
            WaterBodyKind kind,
            int head,
            boolean enabled,
            boolean complete,
            boolean available,
            boolean known)
            implements TerrainChunkView {
        public int chunkMinX() {
            return 0;
        }

        public int chunkMinZ() {
            return 0;
        }

        public boolean containsBlock(int x, int z) {
            return x >= 0 && x < 16 && z >= 0 && z < 16;
        }

        public boolean inBounds(int x, int z) {
            return containsBlock(x, z);
        }

        public int terrainY(int x, int z) {
            return bed;
        }

        public int effectiveSolidTopY(int x, int z) {
            return bed;
        }

        public boolean oceanAt(int x, int z) {
            return ocean;
        }

        public boolean inlandWaterInteriorAt(int x, int z) {
            return interior;
        }

        public int inlandWaterSurfaceY(int x, int z) {
            return head;
        }

        public WaterBodyKind waterBodyKind(int x, int z) {
            return kind;
        }

        public boolean inlandWaterEnabled() {
            return enabled;
        }

        public boolean waterDataComplete() {
            return complete;
        }

        public boolean sourceWaterDataAvailableAt(int x, int z) {
            return available;
        }

        public boolean sourceWaterPixelKnownAt(int x, int z) {
            return known;
        }
    }

    private record FixtureSnapshot(int chunkMinX, int chunkMinZ) implements TerrainChunkView {
        public boolean containsBlock(int x, int z) {
            return x >= chunkMinX && x < chunkMinX + 16 && z >= chunkMinZ && z < chunkMinZ + 16;
        }

        public boolean inBounds(int x, int z) {
            return containsBlock(x, z) && !(x == 4 && z == 3);
        }

        public int terrainY(int x, int z) {
            return x == 1 && z == -1 ? 0 : x * 10 + z;
        }

        public int effectiveSolidTopY(int x, int z) {
            return terrainY(x, z);
        }

        public boolean oceanAt(int x, int z) {
            return false;
        }

        public boolean inlandWaterInteriorAt(int x, int z) {
            return false;
        }

        public int inlandWaterSurfaceY(int x, int z) {
            return -64;
        }

        public WaterBodyKind waterBodyKind(int x, int z) {
            return WaterBodyKind.NONE;
        }

        public boolean inlandWaterEnabled() {
            return true;
        }

        public boolean waterDataComplete() {
            return true;
        }

        public boolean sourceWaterDataAvailableAt(int x, int z) {
            return true;
        }

        public boolean sourceWaterPixelKnownAt(int x, int z) {
            return !(x == 1 && z == 3);
        }
    }
}
