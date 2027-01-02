package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.zip.GZIPInputStream;

class WaterPlacementProbeTest {
    @TempDir Path temporary;

    @Test
    void actualWaterloggingPropertyDistinguishesAquaticPlantsFromWaterloggedBlocks() {
        net.minecraft.SharedConstants.tryDetectVersion();
        net.minecraft.server.Bootstrap.bootStrap();
        var property =
                net.minecraft.world.level.block.state.properties.BlockStateProperties.WATERLOGGED;
        var slab = net.minecraft.world.level.block.Blocks.OAK_SLAB.defaultBlockState();
        assertFalse(WaterPlacementDiagnostics.waterlogged(slab));
        assertTrue(WaterPlacementDiagnostics.waterlogged(slab.setValue(property, true)));
        assertTrue(
                WaterPlacementDiagnostics.waterlogged(
                        net.minecraft.world.level.block.Blocks.SEA_PICKLE
                                .defaultBlockState()
                                .setValue(property, true)));
        var seagrass = net.minecraft.world.level.block.Blocks.SEAGRASS.defaultBlockState();
        assertFalse(seagrass.getFluidState().isEmpty());
        assertFalse(WaterPlacementDiagnostics.waterlogged(seagrass));
        assertFalse(
                WaterPlacementDiagnostics.waterlogged(
                        net.minecraft.world.level.block.Blocks.WATER.defaultBlockState()));
    }

    @Test
    void normalCandidateAboveBed59HasExactlyThreeCellsAndClipsToBuildLimits() {
        JsonObject mapped = WaterPlacementDiagnostics.mapped(reference(59, 62, false), -64, 320);
        assertEquals(60, mapped.get("candidateMinY").getAsInt());
        assertEquals(63, mapped.get("candidateMaxYExclusive").getAsInt());
        JsonObject clipped = WaterPlacementDiagnostics.mapped(reference(59, 62, false), 61, 62);
        assertEquals(61, clipped.get("candidateMinY").getAsInt());
        assertEquals(62, clipped.get("candidateMaxYExclusive").getAsInt());
        assertEquals("mapped-water-band-v1", clipped.get("candidatePolicy").getAsString());
    }

    @Test
    void dryOceanAndHeadAtOrBelowBedHaveNoCandidateDespiteClassification() {
        for (var ref :
                List.of(
                        reference(63, null, true),
                        reference(62, 62, false),
                        reference(63, 62, false))) {
            JsonObject mapped = WaterPlacementDiagnostics.mapped(ref, -64, 320);
            assertTrue(mapped.get("candidateMinY").isJsonNull());
            assertTrue(mapped.get("candidateMaxYExclusive").isJsonNull());
        }
        assertTrue(
                WaterPlacementDiagnostics.mapped(
                                reference(Integer.MAX_VALUE, Integer.MAX_VALUE, false), -64, 320)
                        .get("candidateMinY")
                        .isJsonNull());
    }

    @Test
    void preflightBudgetsAreRecomputedRatherThanTrusted() {
        JsonObject request = request();
        WaterPlacementProbe.validatePlan(request);
        for (String field :
                List.of("columnCount", "voxelCount", "snapshotCount", "estimatedRetainedBytes")) {
            JsonObject changed = request.deepCopy();
            changed.getAsJsonObject("waterPlacement").addProperty(field, 999);
            assertThrows(
                    IllegalArgumentException.class,
                    () -> WaterPlacementProbe.validatePlan(changed));
        }
        JsonObject fraction = request.deepCopy();
        fraction.getAsJsonObject("waterPlacement").addProperty("minY", 0.5);
        assertThrows(RuntimeException.class, () -> WaterPlacementProbe.validatePlan(fraction));
        JsonObject limits = request.deepCopy();
        limits.getAsJsonObject("waterPlacement")
                .getAsJsonObject("limits")
                .addProperty("maxVoxels", Long.MAX_VALUE);
        assertThrows(
                IllegalArgumentException.class, () -> WaterPlacementProbe.validatePlan(limits));
        JsonObject bounds = request.getAsJsonObject("blockBounds").deepCopy();
        bounds.addProperty("maxXExclusive", 2000);
        bounds.addProperty("maxZExclusive", 2000);
        assertThrows(
                IllegalArgumentException.class,
                () -> WaterPlacementDiagnostics.costs(bounds, -64, 320));
    }

    @Test
    void oneImmutableSnapshotRetainsAirGapsIceOtherFluidAndUnknownSupport() throws Exception {
        JsonObject metadata = request().getAsJsonObject("waterPlacement").deepCopy();
        metadata.addProperty("kind", "water-placement-evidence");
        metadata.addProperty("tick", 100);
        metadata.addProperty("gameTime", 900L);
        var water = state("water", "water", true, 8, false, false, false);
        var air = state("air", null, false, 0, false, true, false);
        var ice = state("ice", null, false, 0, false, false, true);
        var lava = state("lava", "lava", true, 8, false, false, false);
        var logged = state("seagrass", "water", true, 8, true, false, false);
        int[] runs = {-2, -1, 0, -1, 0, 1, 0, 1, 2, 1, 2, 3, 2, 3, 4};
        JsonObject mapped = WaterPlacementDiagnostics.mapped(reference(-2, 1, false), -2, 3);
        var column =
                new WaterPlacementDiagnostics.Column(
                        -1,
                        0,
                        mapped,
                        null,
                        null,
                        WaterPlacementDiagnostics.bed(-2, water),
                        WaterPlacementDiagnostics.bed(-3, air),
                        runs);
        runs[0] = 999;
        mapped.addProperty("effectiveSolidTopY", 999);
        var snapshot =
                new WaterPlacementDiagnostics.Snapshot(
                        metadata, List.of(water, air, ice, lava, logged), List.of(column));
        metadata.addProperty("tick", 999);
        JsonObject written = WaterPlacementDiagnostics.write(temporary, snapshot);
        Path path = temporary.resolve(written.getAsJsonObject("columns").get("path").getAsString());
        byte[] bytes;
        try (var input = new GZIPInputStream(Files.newInputStream(path))) {
            bytes = input.readAllBytes();
        }
        assertEquals(
                FoundationFiles.sha256(path),
                written.getAsJsonObject("columns").get("sha256").getAsString());
        assertEquals(
                bytes.length, written.getAsJsonObject("columns").get("decodedBytes").getAsInt());
        JsonObject decoded =
                JsonParser.parseString(new String(bytes, StandardCharsets.UTF_8)).getAsJsonObject();
        assertEquals("water-placement-columns-v1", decoded.get("kind").getAsString());
        assertEquals(100, decoded.get("tick").getAsInt());
        JsonObject c = decoded.getAsJsonArray("columns").get(0).getAsJsonObject();
        assertEquals(-2, c.getAsJsonObject("mapped").get("effectiveSolidTopY").getAsInt());
        var intervals = c.getAsJsonArray("intervals");
        assertEquals(5, intervals.size());
        assertEquals(-2, intervals.get(0).getAsJsonObject().get("minY").getAsInt());
        assertTrue(intervals.get(1).getAsJsonObject().get("air").getAsBoolean());
        assertTrue(intervals.get(1).getAsJsonObject().get("fluidId").isJsonNull());
        assertTrue(intervals.get(2).getAsJsonObject().get("ice").getAsBoolean());
        assertEquals(
                "minecraft:lava", intervals.get(3).getAsJsonObject().get("fluidId").getAsString());
        assertTrue(intervals.get(4).getAsJsonObject().get("waterlogged").getAsBoolean());
        assertTrue(c.getAsJsonObject("mappedBed").get("upperFaceFull").isJsonNull());
        assertThrows(
                IllegalArgumentException.class,
                () -> WaterPlacementDiagnostics.write(temporary, snapshot));
    }

    @Test
    void outputBudgetStopsBeforeWritingUnboundedBytes() throws Exception {
        var stream =
                new WaterPlacementDiagnostics.CountingStream(
                        new java.io.ByteArrayOutputStream(), 2);
        stream.write(new byte[] {1, 2});
        assertThrows(java.io.IOException.class, () -> stream.write(3));
    }

    @Test
    void sharedColumnScanKeepsTheSelectedTopContiguousBottomFloorAndOneAirGapDistinct() {
        var scan = new WorldDiagnostics.ColumnScan(59, 64);
        var air =
                new WorldDiagnostics.Traits(
                        "minecraft:air", null, true, true, false, false, false, false, false, 0);
        var water =
                new WorldDiagnostics.Traits(
                        "minecraft:water",
                        "minecraft:water",
                        false,
                        true,
                        false,
                        true,
                        false,
                        false,
                        true,
                        8);
        var stone =
                new WorldDiagnostics.Traits(
                        "minecraft:stone", null, false, false, true, false, false, false, false, 0);
        scan.accept(63, air);
        scan.accept(62, water);
        scan.accept(61, air);
        scan.accept(60, water);
        scan.accept(59, stone);
        var observed = scan.finish(0, 0, "minecraft:river", scan.sampleY(), false, false);
        assertEquals("open-water", observed.surfaceWater());
        assertEquals(62, observed.waterTopY());
        assertEquals(62, observed.waterRunBottomY());
        assertEquals(59, observed.waterFloorY());
        assertEquals(1, observed.floorAirGaps());
        assertEquals(2, observed.fluidIntervals().size());
        assertEquals(62, observed.fluidIntervals().get(0).minY());
        assertEquals(63, observed.fluidIntervals().get(0).maxYExclusive());
    }

    private static WaterPlacementDiagnostics.State state(
            String block,
            String fluid,
            boolean source,
            int amount,
            boolean logged,
            boolean air,
            boolean ice) {
        return new WaterPlacementDiagnostics.State(
                "minecraft:" + block,
                block,
                fluid == null ? null : "minecraft:" + fluid,
                source,
                amount,
                logged,
                fluid == null ? null : false,
                air,
                ice,
                null,
                null);
    }

    private static TerrainInvestigationEvidence.MappedColumn reference(
            int bed, Integer head, boolean ocean) {
        return new TerrainInvestigationEvidence.MappedColumn(
                bed, bed, ocean, false, "NONE", null, head, head == null ? bed : head, true);
    }

    private static JsonObject request() {
        JsonObject bounds = new JsonObject();
        bounds.addProperty("minX", -1);
        bounds.addProperty("minZ", 0);
        bounds.addProperty("maxXExclusive", 0);
        bounds.addProperty("maxZExclusive", 1);
        JsonObject plan = new JsonObject();
        plan.add("blockBounds", bounds.deepCopy());
        plan.addProperty("minY", -2);
        plan.addProperty("maxYExclusive", 3);
        plan.addProperty("columnCount", 1);
        plan.addProperty("voxelCount", 5);
        plan.addProperty("snapshotCount", 1);
        plan.addProperty("estimatedRetainedBytes", 5 * 192 + 2048);
        JsonObject limits = new JsonObject();
        limits.addProperty("maxColumns", WaterPlacementDiagnostics.MAX_COLUMNS);
        limits.addProperty("maxVoxels", WaterPlacementDiagnostics.MAX_VOXELS);
        limits.addProperty("maxCompressedBytes", WaterPlacementDiagnostics.MAX_COMPRESSED_BYTES);
        limits.addProperty("maxDecodedBytes", WaterPlacementDiagnostics.MAX_DECODED_BYTES);
        limits.addProperty(
                "maxEstimatedRetainedBytes", WaterPlacementDiagnostics.MAX_RESIDENT_BYTES);
        plan.add("limits", limits);
        JsonObject request = new JsonObject();
        request.add("blockBounds", bounds);
        request.addProperty("haloChunks", 0);
        request.add("waterPlacement", plan);
        return request;
    }
}
