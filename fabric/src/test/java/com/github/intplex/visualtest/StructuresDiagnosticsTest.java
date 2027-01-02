package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

class StructuresDiagnosticsTest {
    private final RegionBounds bounds =
            new RegionBounds(-17, -1, 16, 16, 1, 10, 0, 0, "block-bounds");

    @Test
    void deduplicatesByRegistryIdAndStartOriginAndSkipsInvalidSentinel() {
        var monument = candidate("minecraft:monument", -1, 0, -16, 0, 4, 4);
        var village = candidate("minecraft:village_plains", -1, 0, -16, 0, 4, 4);
        AtomicInteger reads = new AtomicInteger();
        var starts =
                StructuresDiagnostics.collect(
                        bounds,
                        chunk -> {
                            reads.incrementAndGet();
                            return new StructuresDiagnostics.ChunkRecords(
                                    true,
                                    List.of(
                                            monument,
                                            village,
                                            new StructuresDiagnostics.Candidate(
                                                    false, null, 0, 0, null)));
                        });
        assertEquals(bounds.requestedChunkCount(), reads.get());
        assertEquals(2, starts.size());
        assertTrue(starts.stream().allMatch(WorldDiagnostics.Structure::startInsideInterior));
        assertTrue(starts.stream().allMatch(WorldDiagnostics.Structure::intersectsInterior));
        assertEquals(-16, starts.getFirst().bounds().minX());
    }

    @Test
    void negativeUnalignedBoundsScoreTheChunkMinimumAndKeepIndependentBoxOverlap() {
        var starts =
                StructuresDiagnostics.collect(
                        bounds,
                        chunk ->
                                new StructuresDiagnostics.ChunkRecords(
                                        true,
                                        List.of(
                                                candidate(
                                                        "minecraft:monument",
                                                        -2,
                                                        0,
                                                        -17,
                                                        0,
                                                        -17,
                                                        0),
                                                candidate(
                                                        "minecraft:monument",
                                                        -1,
                                                        0,
                                                        60,
                                                        60,
                                                        70,
                                                        70),
                                                candidate("minecraft:monument", 1, 0, 15, 0, 18, 4),
                                                candidate(
                                                        "minecraft:monument", 0, 1, 16, 16, 20, 20),
                                                candidate(
                                                        "minecraft:monument", 0, 0, 0, 0, 5, 5))));
        var negative = starts.stream().filter(s -> s.startChunkX() == -2).findFirst().orElseThrow();
        assertFalse(negative.startInsideInterior());
        assertTrue(negative.intersectsInterior());
        var distantBox =
                starts.stream().filter(s -> s.startChunkX() == -1).findFirst().orElseThrow();
        assertTrue(distantBox.startInsideInterior());
        assertFalse(distantBox.intersectsInterior());
        var east = starts.stream().filter(s -> s.startChunkX() == 1).findFirst().orElseThrow();
        assertFalse(east.startInsideInterior());
        assertTrue(east.intersectsInterior());
        var south = starts.stream().filter(s -> s.startChunkZ() == 1).findFirst().orElseThrow();
        assertFalse(south.startInsideInterior());
        assertFalse(south.intersectsInterior());
        var footprint = StructuresDiagnostics.footprint(bounds);
        assertEquals(-48, footprint.get("minX").getAsInt());
        assertEquals(-32, footprint.get("minZ").getAsInt());
        assertEquals(32, footprint.get("maxXExclusive").getAsInt());
        assertEquals(32, footprint.get("maxZExclusive").getAsInt());
        assertEquals(bounds.requestedChunkCount(), footprint.get("chunkCount").getAsInt());
    }

    @Test
    void rejectsConflictingDuplicatesAndMissingInteriorOrHaloFullChunks() {
        var original = candidate("minecraft:monument", 0, 0, 0, 0, 5, 5);
        var conflict = candidate("minecraft:monument", 0, 0, 0, 0, 6, 5);
        var duplicate =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                StructuresDiagnostics.collect(
                                        bounds,
                                        chunk ->
                                                new StructuresDiagnostics.ChunkRecords(
                                                        true, List.of(original, conflict))));
        assertTrue(duplicate.getMessage().contains("Conflicting duplicate"));
        for (var missing :
                List.of(
                        new RegionBounds.Chunk(0, 0),
                        bounds.requestedChunks("sequential").getFirst())) {
            var failure =
                    assertThrows(
                            IllegalStateException.class,
                            () ->
                                    StructuresDiagnostics.collect(
                                            bounds,
                                            chunk ->
                                                    new StructuresDiagnostics.ChunkRecords(
                                                            !chunk.equals(missing), List.of())));
            assertTrue(failure.getMessage().contains("FULL"));
        }
    }

    @Test
    void serializedStartsKeepInclusiveBoundsAndSharedDiagnosticsPolicy() {
        var starts =
                StructuresDiagnostics.collect(
                        bounds,
                        chunk ->
                                new StructuresDiagnostics.ChunkRecords(
                                        true,
                                        List.of(
                                                candidate(
                                                        "minecraft:monument",
                                                        0,
                                                        0,
                                                        0,
                                                        0,
                                                        15,
                                                        15))));
        var record = StructuresDiagnostics.records(bounds, starts);
        assertEquals("structures-v1", record.get("policyVersion").getAsString());
        assertEquals(
                15,
                record.getAsJsonArray("starts")
                        .get(0)
                        .getAsJsonObject()
                        .getAsJsonObject("bounds")
                        .get("maxXInclusive")
                        .getAsInt());
    }

    private static StructuresDiagnostics.Candidate candidate(
            String id, int x, int z, int x0, int z0, int x1, int z1) {
        return new StructuresDiagnostics.Candidate(
                true, id, x, z, new WorldDiagnostics.Box(x0, 30, z0, x1, 50, z1));
    }
}
