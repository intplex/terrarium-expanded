package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.function.IntBinaryOperator;

import javax.imageio.ImageIO;

class TerrainColumnRefinementIntegrationTest {
    private static final int WET = 0x700000AA;
    private static final int DRY = 0xFFFFFFFF;
    private static final int UNKNOWN = 0xFFCCCCCC;
    private static final int SEASONAL = seasonalColor(9);
    @TempDir Path tempDir;
    private int installations;

    @AfterEach
    void resetServices() {
        TerrainServices.resetForTesting();
    }

    @Test
    void explicitOffFlagsPreserveLegacyHeightsOceanAndWaterCandidates() throws Exception {
        install(TerrainColumnRefinementIntegrationTest::westHeight, (x, z) -> WET);
        assertEquals(74, TerrainService.terrainYAtXZ(15, 0));
        assertEquals(74, TerrainService.inlandWaterSurfaceYAtXZ(15, 0));
        assertEquals(30, TerrainService.terrainYAtXZ(15, -1));
        assertTrue(TerrainService.isOceanAtXZ(15, -1));
        Object before = TerrainService.snapshotIdentityForTesting(15, 0);
        configure(false, false, false, true);
        assertSame(
                before,
                TerrainService.snapshotIdentityForTesting(15, 0),
                "Repeated explicit OFF values preserve the runtime context");
    }

    @Test
    void terrainModeCorrectsMeasuredCompoundCaseWithoutPromotingRawInteriorEvidence()
            throws Exception {
        install(TerrainColumnRefinementIntegrationTest::westHeight, (x, z) -> WET);
        configure(false, false, true, true);
        assertEquals(70, TerrainService.terrainYAtXZ(15, 0));
        assertEquals(70, TerrainService.inlandWaterSurfaceYAtXZ(15, 0));
        assertEquals(67, TerrainService.terrainYAtXZ(15, -1));
        assertFalse(TerrainService.isOceanAtXZ(15, -1));
        assertEquals(WaterBodyKind.RIVER, TerrainService.inlandWaterKindAtXZ(15, -1));
        assertEquals(67, TerrainService.inlandWaterSurfaceYAtXZ(15, -1));
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(15, -1));
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(15, 0));
    }

    @Test
    void seamsRemainDeterministicAcrossRequestOrderResetsAndBothScratchModes() throws Exception {
        install(TerrainColumnRefinementIntegrationTest::westHeight, (x, z) -> WET);
        int[][] points = {
            {-1, -1}, {0, -1}, {14, -1}, {15, -1}, {16, -1}, {15, 0}, {16, 0}, {15, 1}
        };
        Map<String, Fingerprint> legacy = fingerprints(points, false);
        TerrainService.clearCaches();
        assertEquals(legacy, fingerprints(points, true));
        configure(false, false, true, true);
        Map<String, Fingerprint> refined = fingerprints(points, true);
        TerrainService.clearCaches();
        assertEquals(refined, fingerprints(points, false));
        configure(false, false, false, true);
        assertEquals(
                legacy,
                fingerprints(points, false),
                "The refined scratch plane must not leak into legacy mode");
        configure(false, false, true, true);
        assertEquals(refined, fingerprints(points, false));
    }

    @Test
    void mixedHeightTowerAcrossAChunkSeamUsesTheTerrainFlagWithoutPromotingRawWaterEvidence()
            throws Exception {
        install(
                (x, z) -> {
                    if (z == 0 && x == 15) {
                        return 89;
                    }
                    if (z == 0 && x == 16) {
                        return 95;
                    }
                    if (z == -1 && x == 15) {
                        return 81;
                    }
                    if (z == -1 && x == 16) {
                        return 79;
                    }
                    return 84;
                },
                (x, z) -> WET);
        assertEquals(89, TerrainService.terrainYAtXZ(15, 0));
        assertEquals(95, TerrainService.terrainYAtXZ(16, 0));

        configure(false, false, true, true);
        for (int x : new int[] {15, 16}) {
            assertEquals(84, TerrainService.terrainYAtXZ(x, 0));
            assertEquals(84, TerrainService.inlandWaterSurfaceYAtXZ(x, 0));
            assertFalse(
                    TerrainService.isInlandWaterInteriorAtXZ(x, 0),
                    "Corrected terrain is not evidence that the original source heads were flat");
        }
        int[][] points = {{14, 0}, {15, 0}, {16, 0}, {17, 0}, {31, 0}};
        Map<String, Fingerprint> expected = fingerprints(points, false);
        TerrainService.clearCaches();
        assertEquals(expected, fingerprints(points, true));
        configure(false, false, false, true);
        assertEquals(89, TerrainService.terrainYAtXZ(15, 0));
        assertEquals(95, TerrainService.terrainYAtXZ(16, 0));
        configure(false, false, true, true);
        assertEquals(expected, fingerprints(points, false));
    }

    @Test
    void metricsAtTheFarChunkEdgeStillObserveTheWholeCorrectedComponent() throws Exception {
        install((x, z) -> 84, (x, z) -> WET);
        configure(false, false, true, true);
        Fingerprint flatReference = fingerprint(16, 0);

        install((x, z) -> z == 0 && x >= 0 && x <= 4 ? 95 : 84, (x, z) -> WET);
        configure(false, false, true, true);
        assertEquals(
                flatReference,
                fingerprint(16, 0),
                "The metric window needs the far member's median and complete legacy neighbors");
        for (int x = 0; x <= 4; x++) {
            assertEquals(84, TerrainService.terrainYAtXZ(x, 0));
        }
        TerrainService.clearCaches();
        assertEquals(flatReference, fingerprint(16, 0));
    }

    @Test
    void suppressionLowersHeadsOrRemovesCandidatesWithoutChangingTheirBeds() throws Exception {
        install(
                (x, z) -> x == -1 && z == -1 ? 64 : 63,
                (x, z) -> {
                    boolean dryRegion = x >= 15 && z >= 15;
                    boolean isolatedWetCell = x == 20 && z == 20;
                    return dryRegion && !isolatedWetCell ? DRY : WET;
                });
        assertEquals(64, TerrainService.inlandWaterSurfaceYAtXZ(-1, -1));
        assertEquals(WaterBodyKind.RIVER, TerrainService.inlandWaterKindAtXZ(20, 20));
        int deepBedBefore = TerrainService.effectiveSolidTopYAtXZ(-1, -1);
        int singletonBedBefore = TerrainService.effectiveSolidTopYAtXZ(20, 20);
        configure(true, false, false, true);
        assertEquals(64, TerrainService.terrainYAtXZ(-1, -1));
        assertEquals(63, TerrainService.inlandWaterSurfaceYAtXZ(-1, -1));
        assertEquals(deepBedBefore, TerrainService.effectiveSolidTopYAtXZ(-1, -1));
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(20, 20));
        assertEquals(singletonBedBefore, TerrainService.effectiveSolidTopYAtXZ(20, 20));
        int[][] points = {{-1, -1}, {0, -1}, {20, 20}};
        Map<String, Fingerprint> expected = fingerprints(points, false);
        TerrainService.clearCaches();
        assertEquals(expected, fingerprints(points, true));
    }

    @Test
    void seasonalSingleCellInfillIsIndependentAndNeverBecomesARawInterior() throws Exception {
        install((x, z) -> x == 0 && z == 0 ? 63 : 64, (x, z) -> x == 0 && z == 0 ? SEASONAL : WET);
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(0, 0));
        configure(true, false, false, true);
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(0, 0));
        configure(false, true, false, true);
        assertEquals(WaterBodyKind.RIVER, TerrainService.inlandWaterKindAtXZ(0, 0));
        assertEquals(64, TerrainService.inlandWaterSurfaceYAtXZ(0, 0));
        assertEquals(63, TerrainService.effectiveSolidTopYAtXZ(0, 0));
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(0, 0));
        configure(true, true, true, false);
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(0, 0));
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(1, 0));
    }

    @Test
    void infillDoesNotExcavateSameLevelLandEvenWhenAllFixesAreEnabled() throws Exception {
        install((x, z) -> 63, (x, z) -> x == 0 && z == 0 ? SEASONAL : WET);
        Fingerprint original = fingerprint(0, 0);
        configure(true, true, true, true);
        assertEquals(original, fingerprint(0, 0));
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(0, 0));
        assertEquals(63, TerrainService.effectiveSolidTopYAtXZ(0, 0));
    }

    @Test
    void unknownRaisedAndOceanCentersAreNotInfilledAndUnknownBanksAreNotSuppressed()
            throws Exception {
        install((x, z) -> 63, (x, z) -> x == 0 && z == 0 ? UNKNOWN : WET);
        configure(true, true, false, true);
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(0, 0));

        install((x, z) -> x == 0 && z == 0 ? 64 : 63, (x, z) -> x == 0 && z == 0 ? SEASONAL : WET);
        configure(true, true, false, true);
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(0, 0));
        assertEquals(64, TerrainService.terrainYAtXZ(0, 0));

        install((x, z) -> x == 0 && z == 0 ? 30 : 63, (x, z) -> x == 0 && z == 0 ? SEASONAL : WET);
        configure(true, true, false, true);
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(0, 0));
        assertTrue(TerrainService.isOceanAtXZ(0, 0));

        install((x, z) -> 63, (x, z) -> x == 0 && z == 0 ? WET : UNKNOWN);
        configure(true, true, false, true);
        assertEquals(
                WaterBodyKind.RIVER,
                TerrainService.inlandWaterKindAtXZ(0, 0),
                "A downloaded tile does not make unknown pixels known dry banks");
    }

    @Test
    void infillPreservesSameLevelLandInsideACompleteSmallLake() throws Exception {
        install(
                (x, z) -> inLake(x, z) ? 63 : 75,
                TerrainColumnRefinementIntegrationTest::lakeSeasonalityColor);
        configure(false, true, false, true);
        assertEquals(WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(0, 0));
        assertEquals(63, TerrainService.effectiveSolidTopYAtXZ(0, 0));
        assertEquals(WaterBodyKind.LAKE, TerrainService.inlandWaterKindAtXZ(-1, 0));
        assertEquals(63, TerrainService.inlandWaterSurfaceYAtXZ(-1, 0));
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(0, 0));

        install(
                (x, z) -> {
                    if (!inLake(x, z)) {
                        return 75;
                    }
                    boolean raisedCenterArea = Math.abs(x) <= 1 && Math.abs(z) <= 1;
                    return raisedCenterArea ? 64 : 63;
                },
                TerrainColumnRefinementIntegrationTest::lakeSeasonalityColor);
        configure(false, true, false, true);
        assertEquals(WaterBodyKind.LAKE, TerrainService.inlandWaterKindAtXZ(-1, 0));
        assertEquals(63, TerrainService.inlandWaterSurfaceYAtXZ(-1, 0));
        assertEquals(
                WaterBodyKind.NONE,
                TerrainService.inlandWaterKindAtXZ(0, 0),
                "Local head64 must not create a raised cap in a resolved lake63");
        assertEquals(64, TerrainService.effectiveSolidTopYAtXZ(0, 0));
    }

    @Test
    void suppressionDoesNotOverrideAnExistingCompleteLakeMedian() throws Exception {
        install(
                (x, z) -> {
                    if (!inLake(x, z)) {
                        return 75;
                    }
                    boolean raisedCenter = x == 0 && z == 0;
                    return raisedCenter ? 64 : 63;
                },
                (x, z) -> inLake(x, z) ? WET : DRY);
        Fingerprint before = fingerprint(0, 0);
        assertEquals(WaterBodyKind.LAKE, before.kind());
        assertEquals(63, before.head());
        configure(true, true, false, true);
        assertEquals(before, fingerprint(0, 0));
    }

    @Test
    void completeWideFlatLakeSubmersionRequiresInfillAndKeepsItsShoreAndMappedBed()
            throws Exception {
        IntBinaryOperator waterColors =
                (x, z) -> Math.abs(x) <= 16 && Math.abs(z) <= 16 ? WET : DRY;
        install((x, z) -> waterColors.applyAsInt(x, z) == WET ? 63 : 75, waterColors);
        Fingerprint original = fingerprint(0, 0);
        assertEquals(WaterBodyKind.LAKE, original.kind());
        assertFalse(original.interior());

        configure(false, true, false, true);
        Fingerprint supported = fingerprint(0, 0);
        assertTrue(supported.interior());
        assertEquals(original.terrain(), supported.terrain());
        assertEquals(original.bed(), supported.bed());
        assertEquals(original.head(), supported.head());
        assertEquals(original.kind(), supported.kind());
        assertTrue(TerrainService.isInlandWaterInteriorAtXZ(12, 0));
        assertFalse(
                TerrainService.isInlandWaterInteriorAtXZ(13, 0),
                "A wide interior does not authorize source flooding an exposed shore column");
        int[][] points = {{0, 0}, {12, 0}, {13, 0}, {16, 0}};
        Map<String, Fingerprint> expected = fingerprints(points, false);
        TerrainService.clearCaches();
        assertEquals(expected, fingerprints(points, true));
        configure(false, false, false, true);
        assertEquals(original, fingerprint(0, 0));
    }

    @Test
    void aSmallCompleteLakeKeepsCavePriorityWithInfillEnabled() throws Exception {
        IntBinaryOperator waterColors = (x, z) -> Math.abs(x) <= 4 && Math.abs(z) <= 4 ? WET : DRY;
        install((x, z) -> waterColors.applyAsInt(x, z) == WET ? 63 : 75, waterColors);
        configure(false, true, true, true);
        assertEquals(WaterBodyKind.LAKE, TerrainService.inlandWaterKindAtXZ(0, 0));
        assertEquals(63, TerrainService.inlandWaterSurfaceYAtXZ(0, 0));
        assertFalse(TerrainService.isInlandWaterInteriorAtXZ(0, 0));
    }

    @Test
    void enabledDefaultsCorrectTerrainAndKeepBothWaterPoliciesAvailable() throws Exception {
        installDefaults(TerrainColumnRefinementIntegrationTest::westHeight, (x, z) -> WET);
        assertEquals(
                EarthGenerationProfile.TERRAIN_FIXES_ISOLATED_COLUMNS,
                TerrainServices.requireContext().profile().terrainFixes());
        InlandWaterSettings settings = TerrainServices.requireContext().profile().inlandWater();
        assertTrue(settings.waterSuppression());
        assertTrue(settings.waterInfill());
        assertEquals(70, TerrainService.terrainYAtXZ(15, 0));
        assertEquals(67, TerrainService.terrainYAtXZ(15, -1));
        assertFalse(TerrainService.isOceanAtXZ(15, -1));
    }

    @Test
    void shallowPerchedHeadsBecomeShoreAcrossChunkSeamsAndHonorSuppressionOptOut()
            throws Exception {
        IntBinaryOperator heights =
                (x, z) -> {
                    boolean raisedArea = capCell(x, z) || capBank(x, z);
                    return raisedArea ? 64 : 63;
                };
        IntBinaryOperator colors =
                (x, z) -> {
                    if (capBank(x, z)) {
                        return UNKNOWN;
                    }
                    boolean seasonalBank = x == 15 && z == -1;
                    return seasonalBank ? seasonalColor(2) : WET;
                };
        install(heights, colors);
        int[][] points = {{15, 0}, {15, 1}, {16, 1}};
        for (int[] point : points) {
            assertEquals(64, TerrainService.inlandWaterSurfaceYAtXZ(point[0], point[1]));
        }
        configure(true, false, false, true);
        for (int[] point : points) {
            assertEquals(64, TerrainService.terrainYAtXZ(point[0], point[1]));
            assertEquals(
                    EarthGenConfig.MIN_Y,
                    TerrainService.inlandWaterSurfaceYAtXZ(point[0], point[1]));
            assertEquals(63, TerrainService.effectiveSolidTopYAtXZ(point[0], point[1]));
            assertEquals(
                    WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(point[0], point[1]));
            assertFalse(TerrainService.isInlandWaterInteriorAtXZ(point[0], point[1]));
        }
        Map<String, Fingerprint> first = fingerprints(points, false);
        TerrainService.clearCaches();
        assertEquals(first, fingerprints(points, true));
        configure(false, true, false, true);
        for (int[] point : points) {
            assertEquals(64, TerrainService.inlandWaterSurfaceYAtXZ(point[0], point[1]));
        }
        configure(true, true, true, true);
        for (int[] point : points) {
            assertEquals(
                    WaterBodyKind.NONE, TerrainService.inlandWaterKindAtXZ(point[0], point[1]));
            assertEquals(63, TerrainService.effectiveSolidTopYAtXZ(point[0], point[1]));
        }
    }

    @Test
    void isolatedSeaLevelHoleAndSmallLowPocketUseAcceptedGeometryWithoutRawPromotion()
            throws Exception {
        IntBinaryOperator heights =
                (x, z) -> {
                    boolean oceanHole = x == 16 && z == 0;
                    if (oceanHole) {
                        return 47;
                    }
                    boolean lowPocket = x == 15 && z == 0;
                    if (lowPocket) {
                        return 63;
                    }
                    return x < 15 ? 65 : 64;
                };
        IntBinaryOperator colors =
                (x, z) -> {
                    boolean higherWaterBody = x >= 17;
                    boolean lowPocket = z == 0 && (x == 15 || x == 16);
                    return higherWaterBody || lowPocket ? WET : UNKNOWN;
                };
        install(heights, colors);
        assertTrue(TerrainService.isOceanAtXZ(16, 0));
        assertEquals(63, TerrainService.inlandWaterSurfaceYAtXZ(15, 0));
        configure(false, false, true, true);
        assertEquals(63, TerrainService.terrainYAtXZ(16, 0));
        assertFalse(TerrainService.isOceanAtXZ(16, 0));
        assertEquals(63, TerrainService.inlandWaterSurfaceYAtXZ(16, 0));
        configure(false, true, true, true);
        for (int x : new int[] {15, 16}) {
            assertEquals(64, TerrainService.inlandWaterSurfaceYAtXZ(x, 0));
            assertTrue(TerrainService.effectiveSolidTopYAtXZ(x, 0) <= 62);
            assertFalse(TerrainService.isInlandWaterInteriorAtXZ(x, 0));
        }
        int[][] points = {{15, 0}, {16, 0}, {17, 0}};
        Map<String, Fingerprint> first = fingerprints(points, false);
        TerrainService.clearCaches();
        assertEquals(first, fingerprints(points, true));
    }

    private static boolean capCell(int x, int z) {
        boolean westPair = x == 15 && (z == 0 || z == 1);
        boolean eastExtension = x == 16 && z == 1;
        return westPair || eastExtension;
    }

    private static boolean capBank(int x, int z) {
        return x == 14 && (z == 0 || z == 1);
    }

    private static int lakeSeasonalityColor(int x, int z) {
        if (!inLake(x, z)) {
            return DRY;
        }
        boolean seasonalCenter = x == 0 && z == 0;
        return seasonalCenter ? SEASONAL : WET;
    }

    private static boolean inLake(int x, int z) {
        return Math.abs(x) <= 12 && Math.abs(z) <= 12;
    }

    private static int westHeight(int x, int z) {
        if (x == 15 && z == 0) {
            return 74;
        }
        if (x == 15 && z == -1) {
            return 30;
        }
        if (x == 16 && z >= -1 && z <= 1) {
            return 67;
        }
        if (x == 15 && z == 1) {
            return 70;
        }
        return 68;
    }

    private void install(IntBinaryOperator heights, IntBinaryOperator waterColors)
            throws Exception {
        installDefaults(heights, waterColors);
        configure(false, false, false, true);
    }

    private void installDefaults(IntBinaryOperator heights, IntBinaryOperator waterColors)
            throws Exception {
        TerrainServices.resetForTesting();
        TerrainServices.syncEarthProfile(new EarthGenerationProfile(8, 256, 0, 63));
        Path directory = tempDir.resolve("fixture-" + installations++);
        TerrariumTileService terrain =
                TerrariumTileService.forTesting(
                        new TerrariumTileService.Config(
                                directory.resolve("terrain"),
                                Executors.newSingleThreadExecutor(),
                                key -> terrainPng(key, heights),
                                64,
                                0,
                                8));
        SurfaceWaterTileService water =
                SurfaceWaterTileService.forTesting(
                        new SurfaceWaterTileService.Config(
                                directory.resolve("water"),
                                Executors.newSingleThreadExecutor(),
                                key -> waterPng(key, waterColors),
                                64,
                                0,
                                8));
        TerrainServices.overrideServicesForTesting(terrain, null, null, water);
    }

    private static void configure(
            boolean suppression, boolean infill, boolean terrain, boolean waterEnabled) {
        EarthGenerationProfile p = TerrainServices.requireContext().profile();
        TerrainServices.syncEarthProfile(
                new EarthGenerationProfile(
                        p.zoom(),
                        p.maxMountainY(),
                        p.oceanFloorY(),
                        p.seaLevel(),
                        p.belowSeaHeightMode(),
                        p.aboveSeaHeightMode(),
                        p.terrainBaseUrl(),
                        p.biomesBaseUrl(),
                        p.surfaceWaterBaseUrl(),
                        terrain
                                ? EarthGenerationProfile.TERRAIN_FIXES_ISOLATED_COLUMNS
                                : EarthGenerationProfile.TERRAIN_FIXES_NONE,
                        p.worldgenToggles(),
                        p.worldBorder(),
                        p.spawnLatitude(),
                        p.spawnLongitude(),
                        new InlandWaterSettings(waterEnabled, 10, suppression, infill)));
    }

    private static Map<String, Fingerprint> fingerprints(int[][] points, boolean reverse) {
        Map<String, Fingerprint> result = new LinkedHashMap<>();
        int start = reverse ? points.length - 1 : 0, end = reverse ? -1 : points.length;
        for (int index = start; index != end; index += reverse ? -1 : 1) {
            int[] point = points[index];
            result.put(point[0] + ":" + point[1], fingerprint(point[0], point[1]));
        }
        return result;
    }

    private static Fingerprint fingerprint(int x, int z) {
        TerrainChunkSnapshot snapshot =
                (TerrainChunkSnapshot) TerrainService.snapshotIdentityForTesting(x, z);
        return new Fingerprint(
                snapshot.resolveRawTerrainY(x, z),
                snapshot.resolveEffectiveSolidTopY(x, z),
                snapshot.resolveWaterSurfaceY(x, z),
                snapshot.resolveWaterKind(x, z),
                snapshot.oceanAt(x, z),
                snapshot.inlandWaterInteriorAt(x, z),
                snapshot.resolveContinentalness(x, z),
                snapshot.resolveErosion(x, z),
                snapshot.resolveWeirdness(x, z));
    }

    private record Fingerprint(
            int terrain,
            int bed,
            int head,
            WaterBodyKind kind,
            boolean ocean,
            boolean interior,
            float continentalness,
            float erosion,
            float weirdness) {}

    private static byte[] terrainPng(TileKey key, IntBinaryOperator heights) throws IOException {
        Map<Integer, Integer> colors = new HashMap<>();
        return png(
                key,
                (x, z) ->
                        colors.computeIfAbsent(
                                heights.applyAsInt(x, z), y -> encodeMeters(metersForHeight(y))),
                BufferedImage.TYPE_INT_RGB);
    }

    private static byte[] waterPng(TileKey key, IntBinaryOperator colors) throws IOException {
        return png(key, colors, BufferedImage.TYPE_INT_ARGB);
    }

    private static byte[] png(TileKey key, IntBinaryOperator colors, int type) throws IOException {
        BufferedImage image = new BufferedImage(256, 256, type);
        int half = EarthGenConfig.halfSpanForZoom(8);
        for (int x = 0; x < 256; x++) {
            for (int z = 0; z < 256; z++) {
                image.setRGB(
                        x,
                        z,
                        colors.applyAsInt(key.x() * 256 + x - half, key.y() * 256 + z - half));
            }
        }
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        assertTrue(ImageIO.write(image, "png", output));
        return output.toByteArray();
    }

    private static double metersForHeight(int y) {
        int step = y < EarthGenConfig.activeSeaLevel() - 1 ? -1 : 1;
        for (int meters = step; Math.abs(meters) <= 32768; meters += step) {
            if (EarthGenConfig.mapMetersToTerrainY(meters) == y) {
                return meters;
            }
        }
        throw new AssertionError("No synthetic source elevation maps to Y=" + y);
    }

    private static int encodeMeters(double meters) {
        double shifted = meters + 32768;
        int red = (int) Math.floor(shifted / 256);
        int green = (int) Math.floor(shifted - red * 256);
        int blue = (int) Math.round((shifted - red * 256 - green) * 256);
        return red << 16 | green << 8 | blue;
    }

    private static int seasonalColor(int months) {
        double gradient = (12 - months) / 11.0;
        int color =
                0x22000000
                        | (int) Math.round(153 * gradient) << 16
                        | (int) Math.round(217 * gradient) << 8
                        | (int) Math.round(170 + 64 * gradient);
        assertEquals(months, SurfaceWaterClassifier.seasonalityMonths(color));
        return color;
    }
}
