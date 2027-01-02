package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthContext;
import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.EarthProjection;
import com.github.intplex.earth.TerrariumAPI;
import com.github.intplex.earth.biome.EcoregionApiTestSources;
import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.mojang.serialization.MapCodec;

import net.minecraft.SharedConstants;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Holder;
import net.minecraft.server.Bootstrap;
import net.minecraft.server.level.WorldGenRegion;
import net.minecraft.world.level.LevelHeightAccessor;
import net.minecraft.world.level.NoiseColumn;
import net.minecraft.world.level.StructureManager;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.biome.BiomeManager;
import net.minecraft.world.level.biome.BiomeSource;
import net.minecraft.world.level.biome.FixedBiomeSource;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.ChunkGenerator;
import net.minecraft.world.level.levelgen.GenerationStep;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.blending.Blender;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.AbstractExecutorService;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import javax.imageio.ImageIO;

class TerrariumAPIContractTest {
    private static final int KNOWN_COLOR = 0x004928;
    private static final String KNOWN_NAME = "Changjiang Plain evergreen forests";
    private static final double MERCATOR_LIMIT = 85.0511287798066;

    @TempDir Path tempDir;

    @BeforeAll
    static void bootstrapMinecraftRegistries() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
    }

    @BeforeEach
    @AfterEach
    void resetRuntime() {
        TerrainServices.resetForTesting();
    }

    @Test
    void discoversEarthThroughANonNoiseGeneratorWithoutInitializingTileServices() {
        EcoregionBiomeSource source = source(10, Map.of());
        long generation = TerrainServices.runtimeGeneration();

        EarthContext context =
                TerrariumAPI.findEarthContext(new ForwardingGenerator(source)).orElseThrow();

        assertEquals(10, context.projection().zoom());
        assertEquals(0.0, context.projection().blockToGeo(0, 0).orElseThrow().latitude());
        assertEquals(generation, TerrainServices.runtimeGeneration());
        assertEquals(10, EarthGenConfig.activeZoom());
        assertNull(TerrainServices.requireContext().services().tileService());
        assertNull(TerrainServices.requireContext().services().ecoregionTileService());
        CompletionException unavailable =
                assertThrows(
                        CompletionException.class,
                        () -> context.getEcoregion(0, 0).toCompletableFuture().join());
        assertInstanceOf(TerrariumAPI.DataUnavailableException.class, unavailable.getCause());
        assertNull(TerrainServices.requireContext().services().ecoregionTileService());
        assertEquals(generation, TerrainServices.runtimeGeneration());
        assertTrue(
                TerrariumAPI.findEarthContext(
                                new ForwardingGenerator(new FixedBiomeSource(dummyBiome())))
                        .isEmpty());
    }

    @Test
    void discoversAnUnderlyingBiomeSourceWithoutChangingTheActiveRuntime() throws IOException {
        Holder<Biome> capturedBiome = dummyBiome();
        EcoregionBiomeSource underlyingSource = source(8, Map.of(KNOWN_COLOR, capturedBiome));
        source(12, Map.of(KNOWN_COLOR, dummyBiome()));
        long generation = TerrainServices.runtimeGeneration();

        EarthContext context =
                TerrariumAPI.findEarthContextFromBiomeSource(underlyingSource).orElseThrow();

        assertEquals(8, context.projection().zoom());
        assertEquals(12, EarthGenConfig.activeZoom());
        assertEquals(generation, TerrainServices.runtimeGeneration());
        assertNull(TerrainServices.requireContext().services().tileService());
        assertNull(TerrainServices.requireContext().services().ecoregionTileService());
        assertNull(TerrainServices.requireContext().services().surfaceWaterTileService());

        ManualExecutor executor = new ManualExecutor();
        byte[] png = png(KNOWN_COLOR);
        AtomicInteger unwantedDownloads = new AtomicInteger();
        installServices(executor, key -> png, unwantedDownloads);
        var biome = context.getMappedBiome(0, 0).toCompletableFuture();
        executor.runAll();

        assertSame(capturedBiome, biome.join().orElseThrow());
        assertEquals(0, unwantedDownloads.get());
    }

    @Test
    void biomeSourceDiscoveryRejectsNullAndReturnsEmptyForNonEarthSources() {
        long generation = TerrainServices.runtimeGeneration();

        assertTrue(
                TerrariumAPI.findEarthContextFromBiomeSource(new FixedBiomeSource(dummyBiome()))
                        .isEmpty());
        assertThrows(
                NullPointerException.class,
                () -> TerrariumAPI.findEarthContextFromBiomeSource(null));
        assertThrows(NullPointerException.class, () -> TerrariumAPI.findEarthContext(null));
        assertEquals(generation, TerrainServices.runtimeGeneration());
    }

    @Test
    void knownCoordinatesAndInputLimitsWorkAtEveryWorldZoom() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            EarthProjection projection = context(zoom, Map.of()).projection();
            int halfSpan = EarthGenConfig.halfSpanForZoom(zoom);
            int quarterSpan = halfSpan / 2;

            var origin = projection.blockToGeo(0, 0).orElseThrow();
            assertEquals(0.0, origin.latitude());
            assertEquals(0.0, origin.longitude());
            assertEquals(90.0, projection.blockToGeo(quarterSpan, 0).orElseThrow().longitude());
            assertEquals(-90.0, projection.blockToGeo(-quarterSpan, 0).orElseThrow().longitude());
            assertEquals(
                    -66.51326044311186,
                    projection.blockToGeo(0, quarterSpan).orElseThrow().latitude(),
                    1.0e-12);
            assertEquals(
                    66.51326044311186,
                    projection.blockToGeo(0, -quarterSpan).orElseThrow().latitude(),
                    1.0e-12);
            assertEquals(-180.0, projection.blockToGeo(-halfSpan, 0).orElseThrow().longitude());
            assertEquals(halfSpan - 1, projection.geoToBlock(0.0, 180.0).orElseThrow().x());
            assertTrue(projection.blockToGeo(halfSpan, 0).isEmpty());
            assertTrue(projection.blockToGeo(0, -halfSpan - 1).isEmpty());
            assertTrue(projection.blockToGeo(Integer.MAX_VALUE, Integer.MIN_VALUE).isEmpty());

            var toronto = projection.geoToBlock(43.6532, -79.3832).orElseThrow();
            var geographic = projection.blockToGeo(toronto.x(), toronto.z()).orElseThrow();
            double cellDegrees = 360.0 / (halfSpan * 2);
            assertEquals(43.6532, geographic.latitude(), cellDegrees);
            assertEquals(-79.3832, geographic.longitude(), cellDegrees);
            var roundTrip =
                    projection
                            .geoToBlock(geographic.latitude(), geographic.longitude())
                            .orElseThrow();
            assertTrue(Math.abs(roundTrip.x() - toronto.x()) <= 1);
            assertTrue(Math.abs(roundTrip.z() - toronto.z()) <= 1);

            assertTrue(projection.geoToBlock(Double.NaN, 0.0).isEmpty());
            assertTrue(projection.geoToBlock(0.0, Double.POSITIVE_INFINITY).isEmpty());
            assertTrue(projection.geoToBlock(90.0, 0.0).isEmpty());
            assertTrue(projection.geoToBlock(0.0, 180.01).isEmpty());
        }
    }

    @Test
    void geographicRoundTripsPreserveExactBlockOriginsAndTheirTileRows() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            EarthProjection projection = context(zoom, Map.of()).projection();
            int halfSpan = EarthGenConfig.halfSpanForZoom(zoom);
            int formerlyDriftingZ = -14336 * (1 << (zoom - 8));
            for (int x : new int[] {-halfSpan, -halfSpan + 1, -256, 0, 256, halfSpan - 1}) {
                for (int z : new int[] {-halfSpan + 1, formerlyDriftingZ, -1, 0, 1, halfSpan - 1}) {
                    var geographic = projection.blockToGeo(x, z).orElseThrow();
                    assertEquals(
                            new EarthProjection.BlockCoordinates(x, z),
                            projection
                                    .geoToBlock(geographic.latitude(), geographic.longitude())
                                    .orElseThrow());
                }
            }
        }

        EarthProjection projection = context(8, Map.of()).projection();
        var geographic = projection.blockToGeo(0, -14336).orElseThrow();
        var block =
                projection.geoToBlock(geographic.latitude(), geographic.longitude()).orElseThrow();
        var tile = projection.projectToTile(block.x(), block.z(), 8).orElseThrow();
        assertEquals(72, tile.tileY());
        assertEquals(0.0, tile.v());
        assertEquals(
                -14337,
                projection.geoToBlock(geographic.latitude() + 1.0e-7, 0.0).orElseThrow().z());
        assertEquals(
                -14336,
                projection.geoToBlock(geographic.latitude() - 1.0e-7, 0.0).orElseThrow().z());
    }

    @Test
    void projectionSnapshotsRemainIndependentOfOtherContextsAndGlobalZoom() {
        EarthProjection small = context(8, Map.of()).projection();
        var before = small.blockToGeo(1000, 1000).orElseThrow();
        EarthProjection large = context(12, Map.of()).projection();
        EarthGenConfig.setActiveZoom(9);

        assertEquals(before, small.blockToGeo(1000, 1000).orElseThrow());
        assertNotEquals(before, large.blockToGeo(1000, 1000).orElseThrow());
        assertEquals(8, small.zoom());
        assertEquals(12, large.zoom());
        assertEquals(9, EarthGenConfig.activeZoom());
    }

    @Test
    void chunkFootprintsIncludeExactOuterEdgesAndShareAdjacentEdges() {
        for (int zoom = 8; zoom <= 12; zoom++) {
            EarthProjection projection = context(zoom, Map.of()).projection();
            int halfChunks = EarthGenConfig.halfSpanForZoom(zoom) / 16;
            for (int x : new int[] {-halfChunks, halfChunks - 1}) {
                for (int z : new int[] {-halfChunks, halfChunks - 1}) {
                    var bounds = projection.chunkBounds(x, z).orElseThrow();
                    if (x < 0) {
                        assertEquals(-180.0, bounds.westLongitude());
                    } else {
                        assertEquals(180.0, bounds.eastLongitude());
                    }
                    if (z < 0) {
                        assertEquals(MERCATOR_LIMIT, bounds.northLatitude(), 1.0e-12);
                    } else {
                        assertEquals(-MERCATOR_LIMIT, bounds.southLatitude(), 1.0e-12);
                    }
                    assertTrue(bounds.westLongitude() < bounds.eastLongitude());
                    assertTrue(bounds.southLatitude() < bounds.northLatitude());
                }
            }

            var northwest = projection.chunkBounds(-1, -1).orElseThrow();
            var northeast = projection.chunkBounds(0, -1).orElseThrow();
            var southwest = projection.chunkBounds(-1, 0).orElseThrow();
            assertEquals(northwest.eastLongitude(), northeast.westLongitude());
            assertEquals(northwest.southLatitude(), southwest.northLatitude());
            assertEquals(0.0, northeast.westLongitude());
            assertEquals(0.0, southwest.northLatitude());
            assertTrue(projection.chunkBounds(-halfChunks - 1, 0).isEmpty());
            assertTrue(projection.chunkBounds(0, halfChunks).isEmpty());
            assertTrue(projection.chunkBounds(Integer.MAX_VALUE, 0).isEmpty());
            assertTrue(projection.chunkBounds(0, Integer.MIN_VALUE).isEmpty());
        }
    }

    @Test
    void xyzCoordinatesUseTheRequestedDatasetZoomAndWorldScaleSeparately() {
        EarthProjection small = context(8, Map.of()).projection();
        EarthProjection large = context(12, Map.of()).projection();

        for (EarthProjection projection : List.of(small, large)) {
            for (int tileZoom : new int[] {0, 7, 18, 30}) {
                var tile = projection.projectToTile(0, 0, tileZoom).orElseThrow();
                assertEquals(tileZoom, tile.zoom());
                assertEquals(tileZoom == 0 ? 0 : 1 << (tileZoom - 1), tile.tileX());
                assertEquals(tile.tileX(), tile.tileY());
                assertEquals(tileZoom == 0 ? 0.5 : 0.0, tile.u());
                assertEquals(tile.u(), tile.v());
            }
            int halfSpan = EarthGenConfig.halfSpanForZoom(projection.zoom());
            var northwest = projection.projectToTile(-halfSpan, -halfSpan, 7).orElseThrow();
            assertEquals(0, northwest.tileX());
            assertEquals(0, northwest.tileY());
            assertEquals(0.0, northwest.u());
            assertEquals(0.0, northwest.v());
            assertTrue(projection.projectToTile(halfSpan, 0, 7).isEmpty());
            assertThrows(IllegalArgumentException.class, () -> projection.projectToTile(0, 0, -1));
            assertThrows(IllegalArgumentException.class, () -> projection.projectToTile(0, 0, 31));
        }

        var westernPixel = small.projectToTile(-1, 0, 8).orElseThrow();
        assertEquals(127, westernPixel.tileX());
        assertEquals(128, westernPixel.tileY());
        assertEquals(255.0 / 256.0, westernPixel.u());
        assertEquals(1.0 / 512.0, small.projectToTile(1, 1, 7).orElseThrow().u());
        assertEquals(1.0 / 8192.0, large.projectToTile(1, 1, 7).orElseThrow().u());
    }

    @Test
    void xyzOffsetsSelectIndependentPixelsOnBothAxesAndAtTheSoutheastWorldEdge() {
        EarthProjection projection = context(8, Map.of()).projection();
        var offAxis = projection.projectToTile(-1, 1, 8).orElseThrow();
        assertEquals(127, offAxis.tileX());
        assertEquals(128, offAxis.tileY());
        assertEquals(255.0 / 256.0, offAxis.u());
        assertEquals(1.0 / 256.0, offAxis.v());

        var southeast = projection.projectToTile(32767, 32767, 8).orElseThrow();
        assertEquals(255, southeast.tileX());
        assertEquals(255, southeast.tileY());
        assertEquals(255.0 / 256.0, southeast.u());
        assertEquals(255.0 / 256.0, southeast.v());

        // Independent expected image indices for the documented consumer-side conversion.
        int[][] pixelCases = {{256, 255, 1}, {512, 510, 2}, {1024, 1020, 4}};
        for (int[] expected : pixelCases) {
            int imageSize = expected[0];
            assertEquals(expected[1], (int) Math.floor(offAxis.u() * imageSize));
            assertEquals(expected[2], (int) Math.floor(offAxis.v() * imageSize));
            assertEquals(expected[1], (int) Math.floor(southeast.u() * imageSize));
            assertEquals(expected[1], (int) Math.floor(southeast.v() * imageSize));
        }
    }

    @Test
    void southeastLastBlockAtDatasetZoomThirtyProducesValidTileAddressesAndPixels() {
        int[][] positions = {{8, 32767, 1_073_725_440}, {12, 524287, 1_073_740_800}};
        for (int[] expected : positions) {
            EarthProjection projection = context(expected[0], Map.of()).projection();
            var tile = projection.projectToTile(expected[1], expected[1], 30).orElseThrow();
            assertEquals(30, tile.zoom());
            assertEquals(expected[2], tile.tileX());
            assertEquals(expected[2], tile.tileY());
            assertEquals(0.0, tile.u());
            assertEquals(0.0, tile.v());
            for (int imageSize : new int[] {256, 512, 1024}) {
                assertEquals(0, (int) Math.floor(tile.u() * imageSize));
                assertEquals(0, (int) Math.floor(tile.v() * imageSize));
            }
        }
    }

    @Test
    void asynchronousQueriesShareOneTileAndReturnNamesAndSourceMappedBiomes() throws Exception {
        Holder<Biome> mappedBiome = dummyBiome();
        EarthContext context = context(8, Map.of(KNOWN_COLOR, mappedBiome));
        ManualExecutor executor = new ManualExecutor();
        AtomicInteger downloads = new AtomicInteger();
        AtomicInteger unwantedDownloads = new AtomicInteger();
        byte[] png = png(KNOWN_COLOR);
        installServices(
                executor,
                key -> {
                    downloads.incrementAndGet();
                    return png;
                },
                unwantedDownloads);
        long generation = TerrainServices.runtimeGeneration();

        var sample = context.sampleEcoregion(0, 0).toCompletableFuture();
        var name = context.getEcoregion(0, 0).toCompletableFuture();
        var biome = context.getMappedBiome(0, 0).toCompletableFuture();
        var cancelled = context.getEcoregion(0, 0).toCompletableFuture();
        assertFalse(sample.isDone());
        assertFalse(name.isDone());
        assertFalse(biome.isDone());
        assertEquals(1, executor.queuedTasks());
        cancelled.cancel(false);

        executor.runAll();

        assertEquals(KNOWN_NAME, sample.join().orElseThrow().ecoregionName().orElseThrow());
        assertSame(mappedBiome, sample.join().orElseThrow().mappedBiome().orElseThrow());
        assertEquals(KNOWN_NAME, name.join().orElseThrow());
        assertSame(mappedBiome, biome.join().orElseThrow());
        assertEquals(
                KNOWN_NAME, context.getEcoregion(0, 0).toCompletableFuture().join().orElseThrow());
        assertEquals(1, downloads.get());
        assertEquals(
                0,
                unwantedDownloads.get(),
                "ecoregion queries must not fetch elevation or surface water");
        assertEquals(generation, TerrainServices.runtimeGeneration());
    }

    @Test
    void dataQueriesKeepCapturedZoomAndBiomeMappingWhenTheActiveZoomChanges() throws Exception {
        Holder<Biome> smallBiome = dummyBiome();
        Holder<Biome> largeBiome = dummyBiome();
        EarthContext small = context(8, Map.of(KNOWN_COLOR, smallBiome));
        EarthContext large = context(12, Map.of(KNOWN_COLOR, largeBiome));
        ManualExecutor executor = new ManualExecutor();
        List<TileKey> requested = new ArrayList<>();
        byte[] png = png(KNOWN_COLOR);
        installServices(
                executor,
                key -> {
                    requested.add(key);
                    return png;
                },
                new AtomicInteger());

        var smallResult = small.getMappedBiome(1024, 0).toCompletableFuture();
        var largeResult = large.getMappedBiome(1024, 0).toCompletableFuture();
        executor.runAll();

        assertSame(smallBiome, smallResult.join().orElseThrow());
        assertSame(largeBiome, largeResult.join().orElseThrow());
        assertEquals(Set.of(new TileKey(33, 32), new TileKey(32, 32)), Set.copyOf(requested));
        assertEquals(12, EarthGenConfig.activeZoom());
    }

    @Test
    void replacingAnActiveServiceFailsQueuedQueriesAndRetainedContextsUseTheReplacement()
            throws Exception {
        EarthContext context = context(8, Map.of(KNOWN_COLOR, dummyBiome()));
        byte[] png = png(KNOWN_COLOR);
        AtomicInteger oldDownloads = new AtomicInteger();
        AtomicInteger replacementDownloads = new AtomicInteger();
        AtomicInteger unwantedDownloads = new AtomicInteger();
        ManualExecutor oldExecutor = new ManualExecutor();
        installServices(
                oldExecutor,
                key -> {
                    oldDownloads.incrementAndGet();
                    return png;
                },
                unwantedDownloads);

        var oldQuery = context.getEcoregion(0, 0).toCompletableFuture();
        assertFalse(oldQuery.isDone());
        assertEquals(1, oldExecutor.queuedTasks());

        ManualExecutor replacementExecutor = new ManualExecutor();
        installServices(
                replacementExecutor,
                key -> {
                    replacementDownloads.incrementAndGet();
                    return png;
                },
                unwantedDownloads);

        assertTrue(oldQuery.isDone(), "replacing a service must complete its queued API requests");
        CompletionException failure = assertThrows(CompletionException.class, oldQuery::join);
        assertInstanceOf(TerrariumAPI.DataUnavailableException.class, failure.getCause());
        oldExecutor.runAll();
        assertEquals(0, oldDownloads.get(), "discarded service work must not fetch after closure");

        var replacementQuery = context.getEcoregion(0, 0).toCompletableFuture();
        assertFalse(replacementQuery.isDone());
        assertEquals(1, replacementExecutor.queuedTasks());
        replacementExecutor.runAll();
        assertEquals(KNOWN_NAME, replacementQuery.join().orElseThrow());
        assertEquals(1, replacementDownloads.get());
        assertEquals(0, unwantedDownloads.get());
    }

    @Test
    void unknownColorsAndOutsideBoundsRemainDistinctFromDownloadFailures() throws Exception {
        EarthContext context = context(8, Map.of(KNOWN_COLOR, dummyBiome()));
        ManualExecutor executor = new ManualExecutor();
        AtomicInteger downloads = new AtomicInteger();
        byte[] unknown = png(0x123456);
        installServices(
                executor,
                key -> {
                    downloads.incrementAndGet();
                    if (key.x() == 32) {
                        return unknown;
                    }
                    throw new IOException("synthetic outage");
                },
                new AtomicInteger());

        var outside = context.sampleEcoregion(32768, 0).toCompletableFuture();
        assertTrue(outside.isDone());
        assertTrue(outside.join().isEmpty());
        assertEquals(0, executor.queuedTasks());

        var unknownResult = context.sampleEcoregion(0, 0).toCompletableFuture();
        var failedResult = context.getEcoregion(1024, 0).toCompletableFuture();
        executor.runAll();

        var sampled = unknownResult.join().orElseThrow();
        assertTrue(sampled.ecoregionName().isEmpty());
        assertTrue(sampled.mappedBiome().isEmpty());
        CompletionException failure = assertThrows(CompletionException.class, failedResult::join);
        assertInstanceOf(TerrariumAPI.DataUnavailableException.class, failure.getCause());
        assertEquals(2, downloads.get());
    }

    @Test
    void incompatibleOrStoppedRuntimeFailsWithoutFetchingOrChangingTheProfile() throws Exception {
        EarthContext first = context(8, Map.of(KNOWN_COLOR, dummyBiome()));
        EarthGenerationProfile otherProfile =
                profile(12, "https://example.invalid/other-ecoregions/");
        EarthContext other =
                TerrariumAPI.findEarthContext(
                                new ForwardingGenerator(
                                        source(otherProfile, Map.of(KNOWN_COLOR, dummyBiome()))))
                        .orElseThrow();
        ManualExecutor executor = new ManualExecutor();
        AtomicInteger downloads = new AtomicInteger();
        byte[] png = png(KNOWN_COLOR);
        installServices(
                executor,
                key -> {
                    downloads.incrementAndGet();
                    return png;
                },
                new AtomicInteger());
        long generation = TerrainServices.runtimeGeneration();

        CompletionException mismatch =
                assertThrows(
                        CompletionException.class,
                        () -> first.getEcoregion(0, 0).toCompletableFuture().join());
        assertInstanceOf(TerrariumAPI.DataUnavailableException.class, mismatch.getCause());
        assertEquals(0, executor.queuedTasks());
        assertEquals(0, downloads.get());
        assertEquals(generation, TerrainServices.runtimeGeneration());
        assertEquals(12, EarthGenConfig.activeZoom());

        TerrainServices.shutdown();
        CompletionException stopped =
                assertThrows(
                        CompletionException.class,
                        () -> other.getEcoregion(0, 0).toCompletableFuture().join());
        assertInstanceOf(TerrariumAPI.DataUnavailableException.class, stopped.getCause());
        assertEquals(0.0, other.projection().blockToGeo(0, 0).orElseThrow().longitude());
        assertEquals(0, downloads.get());
    }

    private EarthContext context(int zoom, Map<Integer, Holder<Biome>> biomes) {
        return TerrariumAPI.findEarthContext(new ForwardingGenerator(source(zoom, biomes)))
                .orElseThrow();
    }

    private static EcoregionBiomeSource source(int zoom, Map<Integer, Holder<Biome>> biomes) {
        return source(profile(zoom, EarthGenerationProfile.DEFAULT_BIOMES_BASE_URL), biomes);
    }

    private static EcoregionBiomeSource source(
            EarthGenerationProfile profile, Map<Integer, Holder<Biome>> biomes) {
        return EcoregionApiTestSources.create(profile, biomes);
    }

    private static EarthGenerationProfile profile(int zoom, String ecoregionUrl) {
        return new EarthGenerationProfile(
                zoom,
                256,
                0,
                63,
                TerrainHeightMode.EVEN_SCALE,
                TerrainHeightMode.EVEN_SCALE,
                EarthGenerationProfile.DEFAULT_TERRAIN_BASE_URL,
                ecoregionUrl,
                EarthGenerationProfile.DEFAULT_SURFACE_WATER_BASE_URL,
                EarthGenerationProfile.TERRAIN_FIXES_NONE,
                EarthWorldgenToggles.defaults(),
                false,
                EarthGenerationProfile.DEFAULT_SPAWN_LATITUDE,
                EarthGenerationProfile.DEFAULT_SPAWN_LONGITUDE);
    }

    private void installServices(
            ManualExecutor executor,
            EcoregionTileService.TileDownloader downloader,
            AtomicInteger unwantedDownloads) {
        EcoregionTileService ecoregions =
                new EcoregionTileService(
                        new EcoregionTileService.Config(
                                tempDir.resolve("ecoregions"),
                                executor,
                                downloader,
                                8L * 1024 * 1024,
                                0,
                                0,
                                false));
        TerrariumTileService elevation =
                new TerrariumTileService(
                        new TerrariumTileService.Config(
                                tempDir.resolve("elevation"),
                                executor,
                                key -> {
                                    unwantedDownloads.incrementAndGet();
                                    throw new AssertionError("unexpected elevation download");
                                },
                                1,
                                0,
                                0,
                                8,
                                false));
        SurfaceWaterTileService water =
                new SurfaceWaterTileService(
                        new SurfaceWaterTileService.Config(
                                tempDir.resolve("water"),
                                executor,
                                key -> {
                                    unwantedDownloads.incrementAndGet();
                                    throw new AssertionError("unexpected surface-water download");
                                },
                                1,
                                0,
                                0,
                                8,
                                false));
        TerrainServices.overrideServicesForTesting(elevation, null, ecoregions, water);
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private static Holder<Biome> dummyBiome() {
        return (Holder<Biome>) (Holder) Holder.direct(new Object());
    }

    private static byte[] png(int rgb) throws IOException {
        int size = 1024;
        BufferedImage image = new BufferedImage(size, size, BufferedImage.TYPE_INT_RGB);
        int[] pixels = new int[size * size];
        Arrays.fill(pixels, rgb);
        image.setRGB(0, 0, size, size, pixels, 0, size);
        try (ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            ImageIO.write(image, "png", output);
            return output.toByteArray();
        }
    }

    private static final class ManualExecutor extends AbstractExecutorService {
        private final ArrayDeque<Runnable> queued = new ArrayDeque<>();
        private boolean shutdown;

        @Override
        public void execute(Runnable command) {
            if (shutdown) {
                throw new RejectedExecutionException("executor closed");
            }
            queued.add(command);
        }

        int queuedTasks() {
            return queued.size();
        }

        void runAll() {
            while (!queued.isEmpty()) {
                queued.remove().run();
            }
        }

        @Override
        public void shutdown() {
            shutdown = true;
        }

        @Override
        public List<Runnable> shutdownNow() {
            shutdown();
            List<Runnable> abandoned = List.copyOf(queued);
            queued.clear();
            return abandoned;
        }

        @Override
        public boolean isShutdown() {
            return shutdown;
        }

        @Override
        public boolean isTerminated() {
            return shutdown && queued.isEmpty();
        }

        @Override
        public boolean awaitTermination(long timeout, TimeUnit unit) {
            return isTerminated();
        }
    }

    /** A wrapper that forwards its biome source but never generates or inspects terrain. */
    private static final class ForwardingGenerator extends ChunkGenerator {
        ForwardingGenerator(BiomeSource source) {
            super(source);
        }

        @Override
        protected MapCodec<? extends ChunkGenerator> codec() {
            throw unexpected();
        }

        @Override
        public int getGenDepth() {
            throw unexpected();
        }

        @Override
        public int getSeaLevel() {
            throw unexpected();
        }

        @Override
        public int getMinY() {
            throw unexpected();
        }

        @Override
        public void applyCarvers(
                WorldGenRegion region,
                long seed,
                RandomState randomState,
                BiomeManager biomeManager,
                StructureManager structureManager,
                ChunkAccess chunk,
                GenerationStep.Carving carving) {
            throw unexpected();
        }

        @Override
        public void buildSurface(
                WorldGenRegion region,
                StructureManager structureManager,
                RandomState randomState,
                ChunkAccess chunk) {
            throw unexpected();
        }

        @Override
        public void spawnOriginalMobs(WorldGenRegion region) {
            throw unexpected();
        }

        @Override
        public CompletableFuture<ChunkAccess> fillFromNoise(
                Blender blender,
                RandomState randomState,
                StructureManager structureManager,
                ChunkAccess chunk) {
            throw unexpected();
        }

        @Override
        public int getBaseHeight(
                int x,
                int z,
                Heightmap.Types type,
                LevelHeightAccessor heightAccessor,
                RandomState randomState) {
            throw unexpected();
        }

        @Override
        public NoiseColumn getBaseColumn(
                int x, int z, LevelHeightAccessor heightAccessor, RandomState randomState) {
            throw unexpected();
        }

        @Override
        public void addDebugScreenInfo(
                List<String> lines, RandomState randomState, BlockPos position) {
            throw unexpected();
        }

        private static AssertionError unexpected() {
            return new AssertionError("API must not call chunk generation or terrain sampling");
        }
    }
}
