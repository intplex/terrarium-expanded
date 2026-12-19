package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.TerrainChunkView;
import com.github.intplex.earth.terrain.WaterBodyKind;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashSet;
import java.util.Set;
import java.util.zip.GZIPInputStream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.*;

class PreviewPlanesTest {
    @TempDir
    Path output;

    @Test
    void clippedNegativeGridVisitsEachRetainedSnapshotOnceAndPreservesDryZero() throws Exception {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(-5, -3, 5, 4), 4);
        Set<String> snapshots = new HashSet<>();
        planes.sample((x, z) -> {
            assertTrue(snapshots.add(Math.floorDiv(x, 16) + "," + Math.floorDiv(z, 16)), "Snapshot acquired more than once");
            return new FixtureSnapshot(Math.floorDiv(x, 16) * 16, Math.floorDiv(z, 16) * 16);
        }, 63);
        assertEquals(3, planes.width);
        assertEquals(2, planes.height);
        assertArrayEquals(new int[] {-3, 1, 4}, new int[] {planes.sampleX(0), planes.sampleX(1), planes.sampleX(2)});
        assertArrayEquals(new int[] {-1, 3}, new int[] {planes.sampleZ(0), planes.sampleZ(1)});
        assertEquals(4, snapshots.size());
        assertArrayEquals(new int[] {-31, 0, 39, -27, 13, 0}, planes.integers.get("terrainY"));
        assertArrayEquals(new byte[] {1, 1, 1, 1, 1, 0}, planes.bytes.get("columnValid"));
        assertArrayEquals(new byte[] {2, 2, 2, 2, 2, 0}, planes.bytes.get("mappedWaterSurfaceYValid"));
        assertEquals(1, planes.statistics().get("degradedSamples").getAsInt());
        assertEquals(-31, planes.statistics().getAsJsonObject("terrainY").get("min").getAsInt());
        assertEquals(39, planes.statistics().getAsJsonObject("terrainY").get("max").getAsInt());
        JsonObject reference = new PreviewBundleWriter(output).writeTile(planes, 0.25);
        JsonObject tile = JsonParser.parseString(Files.readString(output.resolve(reference.get("path").getAsString()))).getAsJsonObject();
        JsonObject field = tile.getAsJsonObject("fields").getAsJsonObject("terrainY");
        assertEquals("int32", field.get("type").getAsString());
        try (var stream = new GZIPInputStream(Files.newInputStream(output.resolve(field.get("path").getAsString())))) {
            byte[] decoded = stream.readAllBytes();
            assertEquals(24, decoded.length);
            ByteBuffer values = ByteBuffer.wrap(decoded).order(ByteOrder.LITTLE_ENDIAN);
            for (int expected : planes.integers.get("terrainY")) assertEquals(expected, values.getInt());
        }
        assertThrows(Exception.class, () -> new PreviewBundleWriter(output).writeTile(planes, 1));
    }

    @Test
    void biomeDictionaryIsSortedAndUnsignedPlaneRetainsIdsAndMissingSamples() throws Exception {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(-5, -3, 5, 4), 4);
        planes.sample((x, z) -> new FixtureSnapshot(Math.floorDiv(x, 16) * 16, Math.floorDiv(z, 16) * 16), 63);
        planes.sampleBiomes((x, z) -> x < 0 ? "minecraft:river" : "minecraft:forest");
        assertEquals(java.util.List.of("minecraft:forest", "minecraft:river"), planes.biomeDictionary);
        assertArrayEquals(new int[] {1, 0, 0, 1, 0, 0}, planes.integers.get("biomeId"));
        assertArrayEquals(new byte[] {1, 1, 1, 1, 1, 0}, planes.bytes.get("biomeIdValid"));
        JsonObject reference = new PreviewBundleWriter(output).writeTile(planes, 0.25);
        JsonObject tile = JsonParser.parseString(Files.readString(output.resolve(reference.get("path").getAsString()))).getAsJsonObject();
        JsonObject field = tile.getAsJsonObject("fields").getAsJsonObject("biomeId");
        assertEquals("uint32", field.get("type").getAsString());
        assertEquals("registry-id-index", field.get("units").getAsString());
        assertEquals("biomeIdValid", field.get("validity").getAsString());
        assertEquals("minecraft:forest", field.getAsJsonArray("dictionary").get(0).getAsString());
        assertEquals(5, tile.getAsJsonObject("statistics").get("biomeValidSamples").getAsInt());
        assertEquals(2, tile.getAsJsonObject("statistics").getAsJsonObject("biomeSampleCounts").get("minecraft:river").getAsInt());
        assertEquals("surface-only-quart-v1", tile.getAsJsonObject("biomeSampling").get("policy").getAsString());
        try (var stream = new GZIPInputStream(Files.newInputStream(output.resolve(field.get("path").getAsString())))) {
            ByteBuffer values = ByteBuffer.wrap(stream.readAllBytes()).order(ByteOrder.LITTLE_ENDIAN);
            for (int expected : planes.integers.get("biomeId")) assertEquals(expected, values.getInt());
        }
    }

    @Test
    void samplingExceptionsNeverProduceATileReceipt() {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 1, 1), 1);
        assertThrows(IllegalStateException.class, () -> planes.sample((x, z) -> {
            throw new IllegalStateException("Required terrain tile download failed");
        }, 63));
        assertFalse(Files.exists(output.resolve("tiles/0000/attempt-1/tile.json")));
    }

    @Test
    void sharedAsymmetricFixtureRoundTripsEveryPlaneAcrossJavaAndPython() throws Exception {
        Path project = Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        Path fixtureRoot = project.resolve("scripts/visualtest/tests/fixtures/preview-v1");
        JsonObject fixture = JsonParser.parseString(Files.readString(fixtureRoot.resolve("fixture.json"))).getAsJsonObject();
        assertEquals(9007199254740993L, Long.parseLong(fixture.get("seed").getAsString()));
        PreviewPlanes planes = new PreviewPlanes(PreviewPlanes.Bounds.fromJson(fixture.getAsJsonObject("blockBounds")),
            fixture.get("blocksPerPixel").getAsInt());
        JsonObject expected = fixture.getAsJsonObject("planes");
        for (var plane : planes.integers.entrySet()) {
            for (int i = 0; i < plane.getValue().length; i++) plane.getValue()[i] = expected.getAsJsonArray(plane.getKey()).get(i).getAsInt();
        }
        for (var plane : planes.bytes.entrySet()) {
            for (int i = 0; i < plane.getValue().length; i++) plane.getValue()[i] = (byte) expected.getAsJsonArray(plane.getKey()).get(i).getAsInt();
        }
        planes.snapshots = 4;
        PreviewBundleWriter writer = new PreviewBundleWriter(output);
        JsonObject reference = writer.writeTile(planes, 0);
        JsonObject actual = JsonParser.parseString(Files.readString(output.resolve(reference.get("path").getAsString()))).getAsJsonObject();
        JsonObject checked = JsonParser.parseString(Files.readString(fixtureRoot.resolve("tiles/0000/attempt-1/tile.json"))).getAsJsonObject();
        assertEquals(checked.get("statistics"), actual.get("statistics"));
        for (String name : actual.getAsJsonObject("fields").keySet()) {
            JsonObject field = actual.getAsJsonObject("fields").getAsJsonObject(name);
            JsonObject checkedField = checked.getAsJsonObject("fields").getAsJsonObject(name);
            for (String key : new String[] {"shape", "type", "decodedLength", "validity", "codes"}) {
                assertEquals(checkedField.get(key), field.get(key), name + ":" + key);
            }
            byte[] decoded;
            try (var input = new GZIPInputStream(Files.newInputStream(output.resolve(field.get("path").getAsString())))) {
                decoded = input.readAllBytes();
            }
            try (var input = new GZIPInputStream(Files.newInputStream(fixtureRoot.resolve(checkedField.get("path").getAsString())))) {
                assertArrayEquals(input.readAllBytes(), decoded, name);
            }
            assertEquals(field.get("sha256").getAsString(), PreviewBundleWriter.sha256(output.resolve(field.get("path").getAsString())));
        }
    }

    @Test
    void invalidExtentsSpacingAndFractionalIntegersAreRejected() {
        assertThrows(IllegalArgumentException.class, () -> new PreviewPlanes.Bounds(Integer.MIN_VALUE, 0, Integer.MAX_VALUE, 1));
        assertThrows(IllegalArgumentException.class, () -> new PreviewPlanes.Bounds(0, 0, 513, 1));
        assertThrows(IllegalArgumentException.class, () -> new PreviewPlanes.Bounds(0, 0, 0, 1));
        assertThrows(IllegalArgumentException.class, () -> new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 10, 1), 3));
        JsonObject bounds = JsonParser.parseString("{\"minX\":1.5,\"minZ\":0,\"maxXExclusive\":2,\"maxZExclusive\":1}").getAsJsonObject();
        assertThrows(IllegalArgumentException.class, () -> PreviewPlanes.Bounds.fromJson(bounds));
    }

    @Test
    void cancellationStopsBeforeAcquiringAnotherSnapshot() {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(0, 0, 32, 32), 1);
        Thread.currentThread().interrupt();
        try {
            assertThrows(java.util.concurrent.CancellationException.class, () -> planes.sample((x, z) -> {
                fail("Cancelled sampling must not acquire a snapshot");
                return null;
            }, 63));
        } finally {
            Thread.interrupted();
        }
    }

    private record FixtureSnapshot(int chunkMinX, int chunkMinZ) implements TerrainChunkView {
        public boolean containsBlock(int x, int z) { return x >= chunkMinX && x < chunkMinX + 16 && z >= chunkMinZ && z < chunkMinZ + 16; }
        public boolean inBounds(int x, int z) { return containsBlock(x, z) && !(x == 4 && z == 3); }
        public int terrainY(int x, int z) { return x == 1 && z == -1 ? 0 : x * 10 + z; }
        public int effectiveSolidTopY(int x, int z) { return terrainY(x, z); }
        public boolean oceanAt(int x, int z) { return false; }
        public boolean inlandWaterInteriorAt(int x, int z) { return false; }
        public int inlandWaterSurfaceY(int x, int z) { return -64; }
        public WaterBodyKind waterBodyKind(int x, int z) { return WaterBodyKind.NONE; }
        public boolean inlandWaterEnabled() { return true; }
        public boolean waterDataComplete() { return true; }
        public boolean sourceWaterDataAvailableAt(int x, int z) { return true; }
        public boolean sourceWaterPixelKnownAt(int x, int z) { return !(x == 1 && z == 3); }
    }
}
