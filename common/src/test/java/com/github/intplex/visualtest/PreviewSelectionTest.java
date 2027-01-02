package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import com.github.intplex.earth.terrain.TerrainChunkView;
import com.github.intplex.earth.terrain.WaterBodyKind;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;
import java.util.Set;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ConcurrentHashMap;

class PreviewSelectionTest {
    @TempDir Path temporary;

    @Test
    void validatesPercentAndSignedStringSeedWhilePreservingLegacyDefault() {
        assertTrue(PreviewSelection.fromRequest(new JsonObject()).full());
        for (String percent : new String[] {"0", "-1", "100.01", "\"25\"", "null", "true"}) {
            assertThrows(
                    IllegalArgumentException.class,
                    () ->
                            PreviewSelection.fromRequest(
                                    json(
                                            "{\"samplePercent\":"
                                                    + percent
                                                    + ",\"samplingSeed\":\"1\"}")),
                    percent);
        }
        assertThrows(
                IllegalArgumentException.class,
                () -> PreviewSelection.fromRequest(json("{\"samplePercent\":25}")));
        for (String seed :
                new String[] {
                    "1",
                    "null",
                    "true",
                    "\"1.0\"",
                    "\"9223372036854775808\"",
                    "\"-9223372036854775809\""
                }) {
            assertThrows(
                    IllegalArgumentException.class,
                    () ->
                            PreviewSelection.fromRequest(
                                    json("{\"samplePercent\":25,\"samplingSeed\":" + seed + "}")),
                    seed);
        }
        for (String seed : new String[] {"-9223372036854775808", "9223372036854775807", "0"}) {
            assertEquals(seed, selection(25, seed).toJson().get("samplingSeed").getAsString());
        }
        assertThrows(IllegalArgumentException.class, () -> selection(25, "1").requireSpacing(2));
        assertDoesNotThrow(() -> selection(100, "1").requireSpacing(32));
    }

    @Test
    void batchInheritanceIsExactAndDoesNotRerollTasks() {
        PreviewSelection batch = selection(17.5, "-893");
        assertSame(batch, PreviewSelection.fromTaskRequest(new JsonObject(), batch));
        assertSame(
                batch, PreviewSelection.fromTaskRequest(json("{\"samplePercent\":17.5}"), batch));
        assertSame(
                batch,
                PreviewSelection.fromTaskRequest(
                        json("{\"samplePercent\":17.5,\"samplingSeed\":\"-893\"}"), batch));
        assertThrows(
                IllegalArgumentException.class,
                () -> PreviewSelection.fromTaskRequest(json("{\"samplePercent\":17.6}"), batch));
        assertThrows(
                IllegalArgumentException.class,
                () -> PreviewSelection.fromTaskRequest(json("{\"samplingSeed\":\"894\"}"), batch));
    }

    @Test
    void thresholdsAreMonotonicAcrossNegativeChunksAndWorldSeeds() {
        for (String seed :
                new String[] {"0", "-1", "-9223372036854775808", "9223372036854775807"}) {
            PreviewSelection low = selection(5, seed),
                    medium = selection(25, seed),
                    high = selection(75, seed);
            PreviewSelection recreated = selection(25, seed);
            int count = 0, differences = 0;
            PreviewSelection alternative =
                    selection(25, Long.toString(Long.parseLong(seed) ^ 893L));
            for (int z = -65; z < 65; z++) {
                for (int x = -65; x < 65; x++) {
                    if (low.selected(x, z)) {
                        assertTrue(medium.selected(x, z));
                    }
                    if (medium.selected(x, z)) {
                        assertTrue(high.selected(x, z));
                        count++;
                    }
                    if (medium.selected(x, z) != alternative.selected(x, z)) {
                        differences++;
                    }
                    assertEquals(medium.selected(x, z), recreated.selected(x, z));
                }
            }
            assertTrue(
                    count > 3500 && count < 5000,
                    "A fixed deterministic fixture should cover a plausible Bernoulli distribution");
            assertTrue(differences > 3000, "The signed seed must affect selection");
        }
    }

    @Test
    void fixedCoordinateMaskPinsTheVersionedHashPolicy() {
        Set<String> chosen = new java.util.HashSet<>();
        PreviewSelection selection = selection(25, "19");
        for (int z = -2; z < 3; z++) {
            for (int x = -2; x < 3; x++) {
                if (selection.selected(x, z)) {
                    chosen.add(x + "," + z);
                }
            }
        }
        assertEquals(Set.of("-1,-2", "1,-2", "-2,-1", "1,-1", "0,0", "1,0", "0,2"), chosen);
    }

    @Test
    void masksPlanesAndBiomesAgreeForOneEightAndThirtyTwoWorkers() {
        PreviewSelection selection = selection(2.5, "-312321");
        PreviewPlanes reference = null;
        for (int workers : new int[] {1, 8, 32}) {
            PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(-33, -17, 64, 72), 1);
            Set<String> visited = ConcurrentHashMap.newKeySet();
            planes.sample(
                    (x, z) -> {
                        int cx = Math.floorDiv(x, 16) * 16, cz = Math.floorDiv(z, 16) * 16;
                        assertTrue(visited.add(cx + "," + cz));
                        return new Snapshot(cx, cz);
                    },
                    63,
                    workers,
                    selection);
            planes.sampleBiomes((x, z) -> "minecraft:" + ((x & 1) == 0 ? "plains" : "forest"));
            int selected = 0;
            Set<String> selectedChunks = new java.util.HashSet<>();
            for (int row = 0; row < planes.height; row++) {
                for (int column = 0; column < planes.width; column++) {
                    int x = planes.sampleX(column),
                            z = planes.sampleZ(row),
                            index = row * planes.width + column;
                    boolean chosen = selection.selected(x, z);
                    assertEquals(chosen ? 1 : 0, planes.bytes.get("columnValid")[index]);
                    if (chosen) {
                        selected++;
                        selectedChunks.add(
                                Math.floorDiv(x, 16) * 16 + "," + Math.floorDiv(z, 16) * 16);
                    } else {
                        for (var field : planes.integers.values()) {
                            assertEquals(0, field[index]);
                        }
                        for (var field : planes.bytes.values()) {
                            assertEquals(0, field[index]);
                        }
                    }
                }
            }
            assertEquals(selectedChunks, visited);
            assertEquals(selectedChunks.size(), planes.snapshots);
            assertEquals(selected, planes.selectedColumns);
            assertEquals(selected, planes.statistics().get("biomeValidSamples").getAsInt());
            assertEquals(
                    planes.width * planes.height - selected,
                    planes.statistics().get("unselectedColumns").getAsInt());
            if (reference == null) {
                reference = planes;
            } else {
                assertPlanes(reference, planes);
            }
        }
    }

    @Test
    void fullSelectionHasIdenticalEncodedPlanesToLegacySampling() throws Exception {
        PreviewPlanes.Bounds bounds = new PreviewPlanes.Bounds(-19, -7, 43, 29);
        PreviewPlanes legacy = new PreviewPlanes(bounds, 1),
                explicit = new PreviewPlanes(bounds, 1);
        legacy.sample(PreviewSelectionTest::snapshot, 63, 1);
        explicit.sample(
                PreviewSelectionTest::snapshot, 63, 32, selection(100, "-9223372036854775808"));
        assertPlanes(legacy, explicit);
        assertEquals(legacy.width * legacy.height, explicit.selectedColumns);
        var left = new PreviewBundleWriter(temporary.resolve("legacy"));
        var right = new PreviewBundleWriter(temporary.resolve("explicit"));
        var l = left.writeTile(legacy, 0).get("path").getAsString();
        var r = right.writeTile(explicit, 0).get("path").getAsString();
        JsonObject lfields =
                JsonParser.parseString(
                                java.nio.file.Files.readString(
                                        temporary.resolve("legacy").resolve(l)))
                        .getAsJsonObject()
                        .getAsJsonObject("fields");
        JsonObject rfields =
                JsonParser.parseString(
                                java.nio.file.Files.readString(
                                        temporary.resolve("explicit").resolve(r)))
                        .getAsJsonObject()
                        .getAsJsonObject("fields");
        for (String name : lfields.keySet()) {
            assertEquals(
                    lfields.getAsJsonObject(name).get("sha256"),
                    rfields.getAsJsonObject(name).get("sha256"),
                    name);
        }
    }

    @Test
    void tinyAndLowPercentagesSkipEmptyChunksAndCancellationStillWins() {
        for (int workers : new int[] {1, 8, 32}) {
            PreviewPlanes empty = new PreviewPlanes(new PreviewPlanes.Bounds(-16, -16, 16, 16), 1);
            empty.sample(
                    (x, z) -> {
                        fail("No chunk with selected columns exists");
                        return null;
                    },
                    63,
                    workers,
                    selection(Double.MIN_VALUE, "4"));
            assertEquals(0, empty.snapshots);
            assertEquals(0, empty.selectedColumns);
            PreviewPlanes sparse = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 512, 512), 1);
            sparse.sample(PreviewSelectionTest::snapshot, 63, workers, selection(0.001, "4"));
            assertTrue(
                    sparse.snapshots < 16,
                    "Sparse sampling must avoid full snapshot acquisition for empty chunks");
            assertTrue(sparse.selectedColumns < 16);
        }
        Thread.currentThread().interrupt();
        try {
            PreviewPlanes empty = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 1, 1), 1);
            assertThrows(
                    CancellationException.class,
                    () ->
                            empty.sample(
                                    PreviewSelectionTest::snapshot,
                                    63,
                                    8,
                                    selection(Double.MIN_VALUE, "4")));
            assertTrue(Thread.currentThread().isInterrupted());
        } finally {
            Thread.interrupted();
        }
    }

    @Test
    void clippedAdjacentOwnersRetainTheSameWorldCoordinateMaskAsWholeTile() {
        PreviewSelection selection = selection(25, "19");
        PreviewPlanes whole = new PreviewPlanes(new PreviewPlanes.Bounds(-33, -17, 36, 39), 1);
        whole.sample(PreviewSelectionTest::snapshot, 63, 8, selection);
        for (var bounds :
                new PreviewPlanes.Bounds[] {
                    new PreviewPlanes.Bounds(-33, -17, -7, 39),
                    new PreviewPlanes.Bounds(-7, -17, 36, 39),
                    new PreviewPlanes.Bounds(-9, -1, 17, 23)
                }) {
            PreviewPlanes part = new PreviewPlanes(bounds, 1);
            part.sample(PreviewSelectionTest::snapshot, 63, 32, selection);
            for (int row = 0; row < part.height; row++) {
                for (int column = 0; column < part.width; column++) {
                    int index = row * part.width + column;
                    int original =
                            (part.sampleZ(row) - whole.bounds.minZ()) * whole.width
                                    + part.sampleX(column)
                                    - whole.bounds.minX();
                    for (String name : part.bytes.keySet()) {
                        assertEquals(
                                whole.bytes.get(name)[original], part.bytes.get(name)[index], name);
                    }
                    for (String name : part.integers.keySet()) {
                        assertEquals(
                                whole.integers.get(name)[original],
                                part.integers.get(name)[index],
                                name);
                    }
                }
            }
        }
    }

    private static PreviewSelection selection(double percent, String seed) {
        JsonObject request = new JsonObject();
        request.addProperty("samplePercent", percent);
        request.addProperty("samplingSeed", seed);
        return PreviewSelection.fromRequest(request);
    }

    private static JsonObject json(String source) {
        return JsonParser.parseString(source).getAsJsonObject();
    }

    private static Snapshot snapshot(int x, int z) {
        return new Snapshot(Math.floorDiv(x, 16) * 16, Math.floorDiv(z, 16) * 16);
    }

    private static void assertPlanes(PreviewPlanes expected, PreviewPlanes actual) {
        assertEquals(expected.snapshots, actual.snapshots);
        expected.integers.forEach(
                (name, values) -> assertArrayEquals(values, actual.integers.get(name), name));
        expected.bytes.forEach(
                (name, values) -> assertArrayEquals(values, actual.bytes.get(name), name));
        assertEquals(expected.biomeDictionary, actual.biomeDictionary);
    }

    private record Snapshot(int chunkMinX, int chunkMinZ) implements TerrainChunkView {
        public boolean containsBlock(int x, int z) {
            return x >= chunkMinX && x < chunkMinX + 16 && z >= chunkMinZ && z < chunkMinZ + 16;
        }

        public boolean inBounds(int x, int z) {
            return containsBlock(x, z);
        }

        public int terrainY(int x, int z) {
            return x * 17 + z;
        }

        public int effectiveSolidTopY(int x, int z) {
            return terrainY(x, z);
        }

        public boolean oceanAt(int x, int z) {
            return (x & 3) == 0;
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
            return true;
        }
    }
}
