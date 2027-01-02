package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashSet;

import javax.imageio.ImageIO;

class RendererCalibrationTest {
    @TempDir Path run;

    @Test
    void paddedBoundsKeepProjectionMetadataAndRequireRoomInGeneratedHalo() {
        RegionBounds original = bounds(-513, -1, -257, 255, 1);
        RegionBounds render = RendererCalibration.renderBounds(original);
        assertEquals(-529, render.minX());
        assertEquals(-17, render.minZ());
        assertEquals(original.maxXExclusive(), render.maxXExclusive());
        assertEquals(original.maxZExclusive(), render.maxZExclusive());
        assertEquals(original.zoom(), render.zoom());
        assertEquals(original.anchorX(), render.anchorX());
        assertEquals(original.anchorZ(), render.anchorZ());
        assertEquals(original.selection(), render.selection());
        assertThrows(
                IllegalArgumentException.class,
                () -> RendererCalibration.renderBounds(bounds(0, 0, 16, 16, 0)));
        assertThrows(
                IllegalArgumentException.class,
                () -> RendererCalibration.renderBounds(bounds(0, 0, 497, 16, 1)));
        assertDoesNotThrow(() -> RendererCalibration.renderBounds(bounds(0, 0, 496, 496, 1)));
    }

    @Test
    void sevenSwatchesStayInNorthwestHaloWithEightBlockGapAndDoNotOverlap() {
        RegionBounds interior = bounds(-1, -513, 31, -481, 1),
                fixture = RendererCalibration.fixtureBounds(interior);
        assertEquals(16, fixture.maxXExclusive() - fixture.minX());
        assertEquals(8, fixture.maxZExclusive() - fixture.minZ());
        assertEquals(8, interior.minZ() - fixture.maxZExclusive());
        int haloMinX = (interior.minChunkX() - interior.haloChunks()) * 16,
                haloMinZ = (interior.minChunkZ() - interior.haloChunks()) * 16;
        assertTrue(fixture.minX() >= haloMinX);
        assertTrue(fixture.minZ() >= haloMinZ);
        var occupied = new HashSet<String>();
        var swatches = RendererCalibration.swatches(interior);
        assertEquals(7, swatches.size());
        assertEquals("minecraft:grass_block", swatches.getFirst().blockId());
        assertEquals("minecraft:stone", swatches.getLast().blockId());
        for (var swatch : swatches) {
            assertEquals(2, swatch.maxXExclusive() - swatch.minX());
            assertEquals(2, swatch.maxZExclusive() - swatch.minZ());
            for (int z = swatch.minZ(); z < swatch.maxZExclusive(); z++) {
                for (int x = swatch.minX(); x < swatch.maxXExclusive(); x++) {
                    assertTrue(
                            x >= fixture.minX()
                                    && x < fixture.maxXExclusive()
                                    && z >= fixture.minZ()
                                    && z < fixture.maxZExclusive());
                    assertTrue(x < interior.minX() && z < interior.minZ() - 8);
                    assertTrue(occupied.add(x + ":" + z));
                }
            }
        }
        assertEquals(28, occupied.size());
    }

    @Test
    void cropAndMaterialSamplesUseFixtureBoundsAndRequireLiveBarrierEvidence() throws Exception {
        RegionBounds interior = bounds(0, 0, 16, 16, 1),
                fixture = RendererCalibration.fixtureBounds(interior);
        Path tiles = Files.createDirectories(run.resolve("runtime/squaremap/tiles/3")).getParent();
        BufferedImage tile = new BufferedImage(512, 512, BufferedImage.TYPE_INT_ARGB);
        for (int z = 0; z < 512; z++) {
            for (int x = 0; x < 512; x++) {
                tile.setRGB(x, z, 0xff102030 | x << 8 | z);
            }
        }
        ImageIO.write(tile, "png", tiles.resolve("3/-1_-1.png").toFile());
        JsonObject placement = new JsonObject();
        placement.addProperty("policyVersion", RendererCalibration.POLICY);
        placement.add("primaryInteriorBounds", interior.toJson().get("interior"));
        placement.add("fixtureBounds", fixture.toJson().get("interior"));
        JsonObject map = new JsonObject();
        map.addProperty("status", "complete");
        map.addProperty("version", SquaremapCollector.VERSION);
        map.addProperty("tilesPath", "runtime/squaremap/tiles");
        map.addProperty("fullDetailZoom", 3);
        assertThrows(
                IllegalStateException.class,
                () -> RendererCalibration.collect(run, interior, placement, map));
        map.addProperty("writeBarrierServerTick", 40);
        map.addProperty("imageWritesSubmitted", 1);
        map.addProperty("imageWritesExecuted", 1);
        JsonObject result = RendererCalibration.collect(run, interior, placement, map);
        assertEquals("complete", result.get("status").getAsString());
        assertEquals(7, result.getAsJsonArray("colorSamples").size());
        BufferedImage crop = ImageIO.read(run.resolve("images/renderer-calibration.png").toFile());
        assertEquals(16, crop.getWidth());
        assertEquals(8, crop.getHeight());
        assertEquals(tile.getRGB(496, 496), crop.getRGB(0, 0));
        var grass =
                result.getAsJsonArray("colorSamples")
                        .get(0)
                        .getAsJsonObject()
                        .getAsJsonArray("sampleColors")
                        .get(0)
                        .getAsJsonObject();
        assertEquals(-15, grass.get("x").getAsInt());
        assertEquals(-14, grass.get("z").getAsInt());
        assertEquals(1, grass.get("pixelU").getAsInt());
        assertEquals(2, grass.get("pixelV").getAsInt());
        assertTrue(Files.isRegularFile(run.resolve("data/renderer-calibration.json")));
        map.addProperty("tilesPath", "../outside");
        assertThrows(
                IllegalStateException.class,
                () -> RendererCalibration.collect(run, interior, placement, map));
    }

    private static RegionBounds bounds(int x0, int z0, int x1, int z1, int halo) {
        return new RegionBounds(x0, z0, x1, z1, halo, 8, 12.5, -10.5, "test-block-bounds");
    }
}
