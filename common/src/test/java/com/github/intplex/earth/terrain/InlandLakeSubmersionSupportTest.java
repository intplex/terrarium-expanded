package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

class InlandLakeSubmersionSupportTest {
    private static final int HEAD = 63;

    @Test
    void broadFlatAnchorCertifiesItsConnectedShoreSeparatedInterior() {
        Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(0, 0, 25, 25);
        InlandLakeSubmersionSupport support = support(wet, 0, 0, 25, 25);

        assertTrue(support.contains(12, 12));
        assertTrue(
                support.contains(4, 12),
                "A supported interior lobe can extend beyond the radius-eight anchor cells");
        assertTrue(support.contains(20, 12));
        assertFalse(support.contains(3, 12), "The shore zone remains outside the certificate");
        assertFalse(support.contains(0, 0));
    }

    @Test
    void narrowBodyWithoutABroadAnchorKeepsCavePriority() {
        Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(0, 0, 13, 13);
        InlandLakeSubmersionSupport support = support(wet, 0, 0, 13, 13);

        assertFalse(
                support.contains(6, 6),
                "A radius-four interior alone cannot certify a complete lake");
        assertEquals(InlandLakeSubmersionSupport.EMPTY, support);
    }

    @Test
    void narrowNeckDoesNotCarryAnAnchorIntoAnOtherwiseEligibleSeparateLobe() {
        Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(0, 0, 25, 25);
        wet.putAll(rectangle(25, 11, 8, 3));
        wet.putAll(rectangle(33, 6, 13, 13));
        InlandLakeSubmersionSupport support = support(wet, 0, 0, 46, 25);

        assertTrue(support.contains(12, 12));
        assertFalse(support.contains(29, 12));
        assertFalse(
                support.contains(39, 12),
                "The second lobe has its own radius-four core but no broad anchor");
    }

    @Test
    void aDifferentRawWaterHeadBlocksInteriorPropagation() {
        Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(0, 0, 25, 25);
        wet.putAll(rectangle(25, 8, 10, 9));
        wet.putAll(rectangle(35, 6, 13, 13));
        assertTrue(support(wet, 0, 0, 48, 25).contains(41, 12));

        for (int z = 8; z < 17; z++) {
            wet.put(key(30, z), probe(HEAD + 1));
        }
        InlandLakeSubmersionSupport support = support(wet, 0, 0, 48, 25);

        assertTrue(support.contains(12, 12));
        assertFalse(
                support.contains(41, 12), "A non-uniform neck cannot transfer the broad anchor");
    }

    @Test
    void missingUnknownUnavailableOceanAndDryPixelsCannotCertifyTheirNeighborhood() {
        List<EarthSamplingResult.TerrainProbe> invalid =
                List.of(
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, true, true),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, true, false, true),
                        new EarthSamplingResult.TerrainProbe(false, HEAD, false, true, true, true),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, true, true, true, true),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, false, true, true));
        for (EarthSamplingResult.TerrainProbe invalidProbe : invalid) {
            Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(0, 0, 40, 25);
            wet.put(key(20, 12), invalidProbe);
            InlandLakeSubmersionSupport support = support(wet, 0, 0, 40, 25);
            assertFalse(support.contains(20, 12));
            assertFalse(support.contains(19, 12));
            assertTrue(support.contains(9, 12), "Independent fully observed anchors remain usable");
        }
        Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(0, 0, 40, 25);
        wet.remove(key(20, 12));
        assertFalse(support(wet, 0, 0, 40, 25).contains(20, 12));
    }

    @Test
    void aMedianLakeLevelDoesNotTurnTwoNarrowDifferentHeadPlanesIntoAnAnchor() {
        Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(0, 0, 31, 25);
        for (int x = 15; x < 31; x++) {
            for (int z = 0; z < 25; z++) {
                wet.put(key(x, z), probe(HEAD + 1));
            }
        }
        InlandLakeSubmersionSupport support =
                InlandLakeSubmersionSupport.fromCompleteLake(wet, HEAD + 1, 0, 0, 31, 25);

        assertEquals(InlandLakeSubmersionSupport.EMPTY, support);
    }

    @Test
    void negativeCoordinatesAndExtremeQueriesDoNotWrapMembership() {
        Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(-45, -35, 25, 25);
        InlandLakeSubmersionSupport support = support(wet, -45, -35, 25, 25);

        assertTrue(support.contains(-33, -23));
        assertFalse(support.contains(-46, -23));
        assertFalse(support.contains(-33, -9));
        assertFalse(support.contains(Integer.MAX_VALUE, Integer.MIN_VALUE));
    }

    @Test
    void completedMembershipIsImmutableAndIndependentOfMapIterationOrder() {
        Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(-16, -16, 25, 25);
        ArrayList<Long> keys = new ArrayList<>(wet.keySet());
        Collections.reverse(keys);
        Map<Long, EarthSamplingResult.TerrainProbe> reversed = new LinkedHashMap<>();
        for (long coordinate : keys) {
            reversed.put(coordinate, wet.get(coordinate));
        }
        InlandLakeSubmersionSupport first = support(wet, -16, -16, 25, 25);
        InlandLakeSubmersionSupport second = support(reversed, -16, -16, 25, 25);
        wet.clear();
        reversed.clear();

        assertEquals(first, second);
        assertEquals(first.hashCode(), second.hashCode());
        assertTrue(first.contains(-4, -4));
        assertTrue(second.contains(-4, -4));
    }

    @Test
    void compactMembershipFitsTheBoundedBitPlaneAndRejectsInvalidLayouts() {
        Map<Long, EarthSamplingResult.TerrainProbe> wet = rectangle(0, 0, 25, 25);
        InlandLakeSubmersionSupport support = support(wet, 0, 0, 25, 25);
        int maximumPayloadBytes = 64 + Long.BYTES * ((25 * 25 + Long.SIZE - 1) / Long.SIZE);

        assertTrue(support.estimatedBytes() > 0);
        assertTrue(support.estimatedBytes() <= maximumPayloadBytes);
        assertEquals(0, InlandLakeSubmersionSupport.EMPTY.estimatedBytes());
        assertEquals(InlandLakeSubmersionSupport.EMPTY, support(wet, 0, 0, 0, 25));
        assertEquals(InlandLakeSubmersionSupport.EMPTY, support(wet, 0, 0, 129, 25));
        assertEquals(InlandLakeSubmersionSupport.EMPTY, support(wet, 1, 0, 25, 25));
    }

    private static InlandLakeSubmersionSupport support(
            Map<Long, EarthSamplingResult.TerrainProbe> wet,
            int minX,
            int minZ,
            int width,
            int depth) {
        return InlandLakeSubmersionSupport.fromCompleteLake(wet, HEAD, minX, minZ, width, depth);
    }

    private static Map<Long, EarthSamplingResult.TerrainProbe> rectangle(
            int minX, int minZ, int width, int depth) {
        Map<Long, EarthSamplingResult.TerrainProbe> result = new HashMap<>();
        for (int x = minX; x < minX + width; x++) {
            for (int z = minZ; z < minZ + depth; z++) {
                result.put(key(x, z), probe(HEAD));
            }
        }
        return result;
    }

    private static EarthSamplingResult.TerrainProbe probe(int head) {
        return new EarthSamplingResult.TerrainProbe(true, head, false, true, true, true);
    }

    private static long key(int x, int z) {
        return (long) x << Integer.SIZE | z & 0xffffffffL;
    }
}
