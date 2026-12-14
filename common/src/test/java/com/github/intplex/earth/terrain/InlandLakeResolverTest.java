package com.github.intplex.earth.terrain;

import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.assertThrows;

class InlandLakeResolverTest {
    @Test
    void completeBroadBodyUsesOneMedianAcrossChunkAndNegativeCoordinateBoundaries() {
        InlandLakeResolver.SourceSampler source = (x, z) -> {
            boolean wet = x >= -20 && x < 20 && z >= -12 && z < 12;
            return probe(wet, wet ? (x < 0 ? 90 : 91) : 100);
        };
        InlandLakeResolver.Decision west = resolver().resolve(-19, -11, source);
        InlandLakeResolver.Decision east = resolver().resolve(19, 11, source);

        assertEquals(WaterBodyKind.LAKE, west.kind());
        assertEquals(91, west.surfaceY());
        assertEquals(-20, west.canonicalX());
        assertEquals(-12, west.canonicalZ());
        assertEquals(west, east, "Cold caches and opposite query order must choose the same whole-body plan");
    }

    @Test
    void cachedBodyAvoidsRepeatingRawSourceSampling() {
        AtomicInteger calls = new AtomicInteger();
        InlandLakeResolver.SourceSampler source = (x, z) -> {
            calls.incrementAndGet();
            return probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90);
        };
        InlandLakeResolver resolver = resolver();
        InlandLakeResolver.Decision first = resolver.resolve(0, 0, source);
        int sampled = calls.get();
        assertEquals(first, resolver.resolve(9, 9, source));
        assertEquals(sampled, calls.get());
        assertTrue(sampled <= 140, "Each wet/shore column is sampled only once");
    }

    @Test
    void narrowDescendingRiverKeepsItsOriginalPerColumnLevels() {
        InlandLakeResolver.SourceSampler source = (x, z) -> probe(x >= 0 && x < 50 && z >= 0 && z < 3, 150 - x);
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(0, 0, source).kind());
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(49, 2, source).kind());
    }

    @Test
    void broadSteepWaterAndLowDryBanksAreConservativeRiverFallbacks() {
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(1, 1,
            (x, z) -> probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90 + x)).kind());
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(1, 1,
            (x, z) -> {
                boolean wet = x >= 0 && x < 10 && z >= 0 && z < 10;
                return probe(wet, wet ? 90 : 89);
            }).kind());
    }

    @Test
    void spanLimitRejectsFromEitherEndAndTheMiddle() {
        InlandLakeResolver.SourceSampler source = (x, z) -> probe(x >= 0 && x < 129 && z >= 0 && z < 8, 90);
        for (int seed : new int[] {0, 64, 128}) {
            assertEquals(WaterBodyKind.RIVER, resolver().resolve(seed, 3, source).kind());
        }
    }

    @Test
    void cellLimitRejectsFromOppositeCornersWithoutPublishingPartialLakes() {
        InlandLakeResolver.SourceSampler source = (x, z) -> probe(x >= 0 && x < 65 && z >= 0 && z < 65, 90);
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(0, 0, source).kind());
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(64, 64, source).kind());
    }

    @Test
    void unknownOutOfBoundsAndOceanBoundariesCannotBecomeClosedLakeShores() {
        for (int boundaryType = 0; boundaryType < 3; boundaryType++) {
            int type = boundaryType;
            InlandLakeResolver.SourceSampler source = (x, z) -> {
                if (x == -1 && z == 4) {
                    return switch (type) {
                        case 0 -> new EarthSamplingResult.TerrainProbe(true, 90, false, false, false);
                        case 1 -> EarthSamplingResult.TerrainProbe.OUT_OF_BOUNDS;
                        default -> new EarthSamplingResult.TerrainProbe(true, 10, true, true, true);
                    };
                }
                return probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90);
            };
            assertEquals(WaterBodyKind.RIVER, resolver().resolve(9, 9, source).kind());
        }
    }

    @Test
    void sourceFailurePropagatesWithoutCachingAResult() {
        InlandLakeResolver resolver = resolver();
        assertThrows(IllegalStateException.class, () -> resolver.resolve(1, 1, (x, z) -> {
            if (x == 4) {
                throw new IllegalStateException("source failed");
            }
            return probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90);
        }));
        assertEquals(0, resolver.currentWeightBytes());
        assertEquals(WaterBodyKind.LAKE, resolver.resolve(1, 1,
            (x, z) -> probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90)).kind());
    }

    @Test
    void boundedEvictionAndClearRecomputeIdenticalPlans() {
        InlandLakeResolver resolver = new InlandLakeResolver(1024, 0);
        InlandLakeResolver.SourceSampler source = (x, z) -> probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90);
        InlandLakeResolver.Decision first = resolver.resolve(0, 0, source);
        assertTrue(resolver.currentWeightBytes() <= resolver.maxWeightBytes());
        assertEquals(first, resolver.resolve(9, 9, source));
        resolver.clear();
        assertEquals(0, resolver.currentWeightBytes());
        assertEquals(first, resolver.resolve(5, 5, source));
    }

    private static InlandLakeResolver resolver() {
        return new InlandLakeResolver(1_048_576, 0);
    }

    private static EarthSamplingResult.TerrainProbe probe(boolean wet, int y) {
        return new EarthSamplingResult.TerrainProbe(true, y, false, wet, true);
    }
}
