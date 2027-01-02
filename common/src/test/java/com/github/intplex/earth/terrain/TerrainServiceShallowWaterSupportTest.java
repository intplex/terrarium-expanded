package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.atomic.AtomicInteger;

class TerrainServiceShallowWaterSupportTest {
    private static final int HEAD = 63;
    private static final InlandWaterSettings ENABLED =
            new InlandWaterSettings(true, 10, false, true);

    @Test
    void disabledMasterOrInfillDoesNotSampleAnyRawSource() {
        for (InlandWaterSettings settings :
                List.of(
                        new InlandWaterSettings(true, 10, false, false),
                        new InlandWaterSettings(false, 10, false, true))) {
            assertFalse(
                    TerrainService.hasRawShallowWaterSupport(
                            5,
                            8,
                            HEAD,
                            settings,
                            (x, z) -> {
                                throw new AssertionError("Disabled support must not sample");
                            }));
        }
    }

    @Test
    void knownCenterAndOpposedEqualHeadPeersUseOnlyThreeRawSamples() {
        Set<String> sampled = new HashSet<>();
        assertTrue(
                TerrainService.hasRawShallowWaterSupport(
                        5,
                        8,
                        HEAD,
                        ENABLED,
                        (x, z) -> {
                            sampled.add(x + "," + z);
                            return wet(HEAD);
                        }));
        assertEquals(Set.of("5,8", "4,8", "6,8"), sampled);
    }

    @Test
    void secondOpposedAxisIsAllowedWithoutDiagonalsOrMoreThanFiveProbes() {
        Set<String> sampled = new HashSet<>();
        assertTrue(
                TerrainService.hasRawShallowWaterSupport(
                        5,
                        8,
                        HEAD,
                        ENABLED,
                        (x, z) -> {
                            sampled.add(x + "," + z);
                            return x == 6 ? wet(HEAD + 1) : wet(HEAD);
                        }));
        assertEquals(Set.of("5,8", "4,8", "6,8", "5,7", "5,9"), sampled);
    }

    @Test
    void unavailableUnknownDryOceanWrongHeadAndLegacyCentersCannotAuthorizeRepair() {
        for (EarthSamplingResult.TerrainProbe center :
                List.of(
                        new EarthSamplingResult.TerrainProbe(false, HEAD, false, true, true, true),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, true, false, true),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, true, true, false),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, false, true, true),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, true, true, true, true),
                        wet(HEAD + 1),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, true, true))) {
            AtomicInteger sampled = new AtomicInteger();
            assertFalse(
                    TerrainService.hasRawShallowWaterSupport(
                            5,
                            8,
                            HEAD,
                            ENABLED,
                            (x, z) -> {
                                sampled.incrementAndGet();
                                return x == 5 && z == 8 ? center : wet(HEAD);
                            }));
            assertEquals(
                    1,
                    sampled.get(),
                    "Rejected center must not infer support from surrounding wet pixels");
        }
    }

    @Test
    void adjacentWetPeersAndDiagonalsCannotReplaceAnOpposedPair() {
        assertFalse(
                TerrainService.hasRawShallowWaterSupport(
                        5,
                        8,
                        HEAD,
                        ENABLED,
                        (x, z) -> {
                            boolean center = x == 5 && z == 8;
                            boolean eastPeer = x == 6 && z == 8;
                            boolean northPeer = x == 5 && z == 7;
                            boolean wet = center || eastPeer || northPeer;
                            return new EarthSamplingResult.TerrainProbe(
                                    true, HEAD, false, wet, true, true);
                        }));
    }

    @Test
    void everySupportingPeerMustBeKnownRawWaterWithTheSameHeadAndNoOcean() {
        for (EarthSamplingResult.TerrainProbe rejected :
                List.of(
                        new EarthSamplingResult.TerrainProbe(false, HEAD, false, true, true, true),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, true, false, true),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, true, true, false),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, false, false, true, true),
                        new EarthSamplingResult.TerrainProbe(true, HEAD, true, true, true, true),
                        wet(HEAD - 1))) {
            assertFalse(
                    TerrainService.hasRawShallowWaterSupport(
                            5,
                            8,
                            HEAD,
                            ENABLED,
                            (x, z) -> x == 5 && z == 8 ? wet(HEAD) : rejected));
        }
    }

    @Test
    void requiredRawSourceErrorsArePropagated() {
        IllegalStateException failure = new IllegalStateException("Required source unavailable");
        assertSame(
                failure,
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                TerrainService.hasRawShallowWaterSupport(
                                        5,
                                        8,
                                        HEAD,
                                        ENABLED,
                                        (x, z) -> {
                                            throw failure;
                                        })));
    }

    private static EarthSamplingResult.TerrainProbe wet(int head) {
        return new EarthSamplingResult.TerrainProbe(true, head, false, true, true, true);
    }
}
