package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

class InlandLakeResolverTest {
    @Test
    void disjointScanCanFinishWhileTwoQueriesOfTheSameLakeShareOneScan() throws Exception {
        InlandLakeResolver resolver = resolver();
        CountDownLatch started = new CountDownLatch(1), release = new CountDownLatch(1);
        var source = broadKnownSource(new AtomicInteger());
        var first =
                new FutureTask<>(() ->
                        resolver.resolve(
                                -16,
                                -16,
                                (x, z) -> {
                                    started.countDown();
                                    await(release);
                                    return source.sample(x, z);
                                }));
        var sameLake =
                new FutureTask<>(() ->
                        resolver.resolve(
                                8,
                                8,
                                (x, z) -> {
                                    throw new AssertionError(
                                            "The second seed must reuse the completed lake");
                                }));
        Thread.ofPlatform().daemon().start(first);
        try {
            await(started);
            awaitWaiting(Thread.ofPlatform().daemon().start(sameLake));
            int offset = 2 * InlandLakeResolver.MAX_SPAN + 1;
            var distant =
                    new FutureTask<>(() ->
                            resolver.resolve(
                                    -16 + offset, -16, (x, z) -> source.sample(x - offset, z)));
            Thread.ofPlatform().daemon().start(distant);
            var other = distant.get(5, TimeUnit.SECONDS);
            assertEquals(WaterBodyKind.LAKE, other.kind());
            assertEquals(-16 + offset, other.canonicalX());
            assertFalse(sameLake.isDone());
        } finally {
            release.countDown();
        }
        var decision = first.get(5, TimeUnit.SECONDS);
        assertSame(decision, sameLake.get(5, TimeUnit.SECONDS));
        assertTrue(decision.supportsSubmersionAt(-4, -4));
        assertTrue(resolver.currentWeightBytes() <= resolver.maxWeightBytes());
    }

    @Test
    void failedScanReleasesEvenTheLastOverlappingBoundaryAndPublishesNothing() throws Exception {
        InlandLakeResolver resolver = resolver();
        CountDownLatch started = new CountDownLatch(1), release = new CountDownLatch(1);
        IllegalStateException failure = new IllegalStateException("source unavailable");
        var first =
                new FutureTask<>(() ->
                        resolver.resolve(
                                0,
                                0,
                                (x, z) -> {
                                    if (x == 0 && z == 0) {
                                        return probe(true, 90);
                                    }
                                    started.countDown();
                                    await(release);
                                    throw failure;
                                }));
        var boundary =
                new FutureTask<>(() ->
                        resolver.resolve(
                                0, 2 * InlandLakeResolver.MAX_SPAN, (x, z) -> probe(false, 90)));
        Thread.ofPlatform().daemon().start(first);
        try {
            await(started);
            awaitWaiting(Thread.ofPlatform().daemon().start(boundary));
        } finally {
            release.countDown();
        }
        assertSame(
                failure,
                assertThrows(ExecutionException.class, () -> first.get(5, TimeUnit.SECONDS))
                        .getCause());
        assertEquals(WaterBodyKind.RIVER, boundary.get(5, TimeUnit.SECONDS).kind());
        assertEquals(0, resolver.currentWeightBytes());
        assertEquals(
                WaterBodyKind.LAKE,
                resolver.resolve(0, 0, broadKnownSource(new AtomicInteger())).kind());
    }

    @Test
    void clearDrainsScansBeforeAllowingNewMisses() throws Exception {
        InlandLakeResolver resolver = resolver();
        CountDownLatch started = new CountDownLatch(1), release = new CountDownLatch(1);
        var source = broadKnownSource(new AtomicInteger());
        var first =
                new FutureTask<>(() ->
                        resolver.resolve(
                                0,
                                0,
                                (x, z) -> {
                                    started.countDown();
                                    await(release);
                                    return source.sample(x, z);
                                }));
        var clear = new FutureTask<>(resolver::clear, null);
        var next = new FutureTask<>(() -> resolver.resolve(-512, 0, (x, z) -> probe(false, 90)));
        Thread.ofPlatform().daemon().start(first);
        try {
            await(started);
            awaitWaiting(Thread.ofPlatform().daemon().start(clear));
            awaitWaiting(Thread.ofPlatform().daemon().start(next));
        } finally {
            release.countDown();
        }
        assertEquals(WaterBodyKind.LAKE, first.get(5, TimeUnit.SECONDS).kind());
        clear.get(5, TimeUnit.SECONDS);
        assertEquals(WaterBodyKind.RIVER, next.get(5, TimeUnit.SECONDS).kind());
        assertEquals(
                0,
                resolver.currentWeightBytes(),
                "Pre-clear scans cannot repopulate the cleared cache");
    }

    private static void await(CountDownLatch latch) {
        try {
            assertTrue(latch.await(20, TimeUnit.SECONDS), "Timed out waiting for sampler");
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new AssertionError(interrupted);
        }
    }

    private static void awaitWaiting(Thread thread) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (thread.isAlive() && System.nanoTime() < deadline) {
            if (thread.getState() == Thread.State.WAITING) {
                return;
            }
            Thread.sleep(1);
        }
        throw new AssertionError("Expected caller to wait for another scan");
    }

    @Test
    void largeDiagonalCoordinateComponentKeepsItsMedianInteriorAndCachedDecision() {
        int minimum = -16031, maximum = -15969;
        AtomicInteger calls = new AtomicInteger();
        InlandLakeResolver.SourceSampler source =
                (x, z) -> {
                    calls.incrementAndGet();
                    boolean wet = x >= minimum && x <= maximum && z >= minimum && z <= maximum;
                    return new EarthSamplingResult.TerrainProbe(
                            true, wet ? 90 : 100, false, wet, true, true);
                };
        InlandLakeResolver resolver = new InlandLakeResolver(32L * 1024 * 1024, 0);
        InlandLakeResolver.Decision first = resolver.resolve(-16000, -16000, source);
        assertEquals(WaterBodyKind.LAKE, first.kind());
        assertEquals(90, first.surfaceY());
        assertEquals(minimum, first.canonicalX());
        assertEquals(minimum, first.canonicalZ());
        assertTrue(first.supportsSubmersionAt(-16000, -16000));
        assertFalse(first.supportsSubmersionAt(minimum, minimum));
        int sampled = calls.get();
        assertTrue(sampled <= 63 * 63 + 4 * 63);
        assertSame(first, resolver.resolve(maximum, maximum, source));
        assertEquals(
                sampled, calls.get(), "the complete cached body needs no further source sampling");
        assertEquals(
                first,
                new InlandLakeResolver(32L * 1024 * 1024, 0).resolve(maximum, maximum, source));
    }

    @Test
    void completeBroadBodyUsesOneMedianAcrossChunkAndNegativeCoordinateBoundaries() {
        InlandLakeResolver.SourceSampler source =
                (x, z) -> {
                    boolean wet = x >= -20 && x < 20 && z >= -12 && z < 12;
                    return probe(wet, wet ? (x < 0 ? 90 : 91) : 100);
                };
        InlandLakeResolver.Decision west = resolver().resolve(-19, -11, source);
        InlandLakeResolver.Decision east = resolver().resolve(19, 11, source);

        assertEquals(WaterBodyKind.LAKE, west.kind());
        assertEquals(91, west.surfaceY());
        assertEquals(-20, west.canonicalX());
        assertEquals(-12, west.canonicalZ());
        assertEquals(
                west,
                east,
                "Cold caches and opposite query order must choose the same whole-body plan");
    }

    @Test
    void cachedBodyAvoidsRepeatingRawSourceSampling() {
        AtomicInteger calls = new AtomicInteger();
        InlandLakeResolver.SourceSampler source =
                (x, z) -> {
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
        InlandLakeResolver.SourceSampler source =
                (x, z) -> probe(x >= 0 && x < 50 && z >= 0 && z < 3, 150 - x);
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(0, 0, source).kind());
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(49, 2, source).kind());
    }

    @Test
    void broadSteepWaterAndLowDryBanksAreConservativeRiverFallbacks() {
        assertEquals(
                WaterBodyKind.RIVER,
                resolver()
                        .resolve(
                                1, 1, (x, z) -> probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90 + x))
                        .kind());
        assertEquals(
                WaterBodyKind.RIVER,
                resolver()
                        .resolve(
                                1,
                                1,
                                (x, z) -> {
                                    boolean wet = x >= 0 && x < 10 && z >= 0 && z < 10;
                                    return probe(wet, wet ? 90 : 89);
                                })
                        .kind());
    }

    @Test
    void spanLimitRejectsFromEitherEndAndTheMiddle() {
        InlandLakeResolver.SourceSampler source =
                (x, z) -> probe(x >= 0 && x < 129 && z >= 0 && z < 8, 90);
        for (int seed : new int[] {0, 64, 128}) {
            assertEquals(WaterBodyKind.RIVER, resolver().resolve(seed, 3, source).kind());
        }
    }

    @Test
    void cellLimitRejectsFromOppositeCornersWithoutPublishingPartialLakes() {
        InlandLakeResolver.SourceSampler source =
                (x, z) -> probe(x >= 0 && x < 65 && z >= 0 && z < 65, 90);
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(0, 0, source).kind());
        assertEquals(WaterBodyKind.RIVER, resolver().resolve(64, 64, source).kind());
    }

    @Test
    void unknownOutOfBoundsAndOceanBoundariesCannotBecomeClosedLakeShores() {
        for (int boundaryType = 0; boundaryType < 3; boundaryType++) {
            int type = boundaryType;
            InlandLakeResolver.SourceSampler source =
                    (x, z) -> {
                        if (x == -1 && z == 4) {
                            return switch (type) {
                                case 0 ->
                                        new EarthSamplingResult.TerrainProbe(
                                                true, 90, false, false, false);
                                case 1 -> EarthSamplingResult.TerrainProbe.OUT_OF_BOUNDS;
                                default ->
                                        new EarthSamplingResult.TerrainProbe(
                                                true, 10, true, true, true);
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
        assertThrows(
                IllegalStateException.class,
                () ->
                        resolver.resolve(
                                1,
                                1,
                                (x, z) -> {
                                    if (x == 4) {
                                        throw new IllegalStateException("source failed");
                                    }
                                    return probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90);
                                }));
        assertEquals(0, resolver.currentWeightBytes());
        assertEquals(
                WaterBodyKind.LAKE,
                resolver.resolve(1, 1, (x, z) -> probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90))
                        .kind());
    }

    @Test
    void boundedEvictionAndClearRecomputeIdenticalPlans() {
        InlandLakeResolver resolver = new InlandLakeResolver(1024, 0);
        InlandLakeResolver.SourceSampler source =
                (x, z) -> probe(x >= 0 && x < 10 && z >= 0 && z < 10, 90);
        InlandLakeResolver.Decision first = resolver.resolve(0, 0, source);
        assertTrue(resolver.currentWeightBytes() <= resolver.maxWeightBytes());
        assertEquals(first, resolver.resolve(9, 9, source));
        resolver.clear();
        assertEquals(0, resolver.currentWeightBytes());
        assertEquals(first, resolver.resolve(5, 5, source));
    }

    @Test
    void shoreAndInteriorQueriesShareOneImmutableWholeBodyCertificate() {
        AtomicInteger calls = new AtomicInteger();
        InlandLakeResolver.SourceSampler source = broadKnownSource(calls);
        InlandLakeResolver resolver = resolver();
        InlandLakeResolver.Decision shore = resolver.resolve(-16, -16, source);
        int sampled = calls.get();
        InlandLakeResolver.Decision middle = resolver.resolve(-4, -4, source);

        assertEquals(WaterBodyKind.LAKE, shore.kind());
        assertSame(
                shore,
                middle,
                "The cache carries the shared body certificate, never a query-column boolean");
        assertFalse(shore.supportsSubmersionAt(-16, -16));
        assertTrue(shore.supportsSubmersionAt(-4, -4));
        assertEquals(
                sampled, calls.get(), "Certificate membership performs no additional source reads");
        assertTrue(shore.estimatedBytes() > 128);
    }

    @Test
    void coldCachesAndClearingRetainCoordinateSpecificMembershipAndCanonicalIdentity() {
        InlandLakeResolver.SourceSampler source = broadKnownSource(new AtomicInteger());
        InlandLakeResolver resolver = resolver();
        InlandLakeResolver.Decision first = resolver.resolve(-16, -16, source);
        InlandLakeResolver.Decision reverse = resolver().resolve(8, 8, source);

        assertEquals(first, reverse);
        assertEquals(-16, first.canonicalX());
        assertEquals(-16, first.canonicalZ());
        assertTrue(reverse.supportsSubmersionAt(-4, -4));
        assertFalse(reverse.supportsSubmersionAt(8, 8));
        resolver.clear();
        assertEquals(first, resolver.resolve(-4, -4, source));
    }

    @Test
    void partialCacheEvictionCannotSpreadAShoreDecisionOrLoseTheInteriorCertificate() {
        AtomicInteger calls = new AtomicInteger();
        InlandLakeResolver.SourceSampler source = broadKnownSource(calls);
        InlandLakeResolver.Decision expected = resolver().resolve(-4, -4, source);
        int coldSamples = calls.get();
        InlandLakeResolver resolver = new InlandLakeResolver(3L * expected.estimatedBytes(), 0);
        resolver.resolve(-4, -4, source);
        boolean partialReuseObserved = false;
        for (int[] point : new int[][] {{-16, -16}, {8, 8}, {-16, 8}, {8, -16}, {-4, -4}}) {
            int before = calls.get();
            InlandLakeResolver.Decision actual = resolver.resolve(point[0], point[1], source);
            int samples = calls.get() - before;
            boolean reusedDuringScan = samples > 0 && samples < coldSamples;
            partialReuseObserved |= reusedDuringScan;

            assertEquals(expected, actual);
            assertTrue(actual.supportsSubmersionAt(-4, -4));
            assertFalse(actual.supportsSubmersionAt(-16, -16));
            assertTrue(resolver.currentWeightBytes() <= resolver.maxWeightBytes());
        }
        assertTrue(
                partialReuseObserved,
                "Exercise the resolver's encounter-an-existing-component cache path");
    }

    @Test
    void legacyDecisionConstructionAndUnknownPixelsDoNotAuthorizeCompleteLakeSubmersion() {
        InlandLakeResolver.Decision legacy =
                new InlandLakeResolver.Decision(WaterBodyKind.LAKE, 90, 0, 0);
        assertFalse(legacy.supportsSubmersionAt(0, 0));

        InlandLakeResolver.Decision unknown =
                resolver()
                        .resolve(12, 12, (x, z) -> probe(x >= 0 && x < 25 && z >= 0 && z < 25, 90));
        assertEquals(WaterBodyKind.LAKE, unknown.kind());
        assertFalse(unknown.supportsSubmersionAt(12, 12));
    }

    private static InlandLakeResolver.SourceSampler broadKnownSource(AtomicInteger calls) {
        return (x, z) -> {
            calls.incrementAndGet();
            boolean wet = x >= -16 && x < 9 && z >= -16 && z < 9;
            return new EarthSamplingResult.TerrainProbe(true, 90, false, wet, true, true);
        };
    }

    private static InlandLakeResolver resolver() {
        return new InlandLakeResolver(1_048_576, 0);
    }

    private static EarthSamplingResult.TerrainProbe probe(boolean wet, int y) {
        return new EarthSamplingResult.TerrainProbe(true, y, false, wet, true);
    }
}
