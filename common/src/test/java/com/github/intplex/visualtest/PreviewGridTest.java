package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;

class PreviewGridTest {
    private static final PreviewPlanes.Bounds TILE =
            new PreviewPlanes.Bounds(-32768, -32768, -32256, -32256);

    @Test
    void denseGlobalExtentKeepsOnlyOneBoundedTileInMemory() {
        PreviewGrid grid =
                PreviewGrid.create(
                        TILE,
                        1,
                        denseGlobal(32768, 32768),
                        window(0, 0, 512, 512),
                        PreviewGrid.DENSE_MODE);
        assertTrue(grid.dense());
        assertEquals(512, grid.width());
        assertEquals(512, grid.height());
        PreviewPlanes planes = new PreviewPlanes(grid);
        assertEquals(262144, planes.integers.get("terrainY").length);
        assertEquals(-32768, planes.sampleX(0));
        assertEquals(-32257, planes.sampleX(511));
        assertEquals(262144, planes.statistics().get("retainedBlockColumns").getAsInt());
    }

    @Test
    void explicitDenseModeAndUnitSpacingAreRequiredAboveLegacyGlobalLimit() {
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewGrid.create(
                                TILE, 1, global(32768, 32768), window(0, 0, 512, 512), null));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewGrid.create(
                                TILE,
                                2,
                                global(32768, 32768),
                                window(0, 0, 256, 256),
                                PreviewGrid.DENSE_MODE));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewGrid.create(
                                TILE,
                                1,
                                denseGlobal(32769, 32768),
                                window(0, 0, 512, 512),
                                PreviewGrid.DENSE_MODE));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewGrid.create(
                                TILE,
                                1,
                                global(4096, 4096),
                                window(0, 0, 512, 512),
                                PreviewGrid.DENSE_MODE));
        assertDoesNotThrow(() ->
                PreviewGrid.create(TILE, 1, global(4096, 4096), window(0, 0, 512, 512), null));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewGrid.create(
                                TILE, 1, global(4097, 4096), window(0, 0, 512, 512), null));
    }

    @Test
    void denseWindowsRetainEveryOwnedColumnIncludingClippedEdges() {
        PreviewPlanes.Bounds clipped = new PreviewPlanes.Bounds(-32767, -32765, -32750, -32746);
        PreviewGrid grid =
                PreviewGrid.create(
                        clipped,
                        1,
                        denseGlobal(32768, 32768),
                        window(1, 3, 18, 22),
                        PreviewGrid.DENSE_MODE);
        assertEquals(17, grid.width());
        assertEquals(19, grid.height());
        assertEquals(clipped.minX(), grid.sampleX(0));
        assertEquals(clipped.maxZExclusive() - 1, grid.sampleZ(18));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewGrid.create(
                                clipped,
                                1,
                                denseGlobal(32768, 32768),
                                window(1, 3, 17, 22),
                                PreviewGrid.DENSE_MODE));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewGrid.create(
                                clipped,
                                1,
                                denseGlobal(32768, 32768),
                                window(0, 3, 17, 22),
                                PreviewGrid.DENSE_MODE));
    }

    @Test
    void generationAndStoragePoliciesCannotSilentlyChangeMeaning() {
        JsonObject request = new JsonObject();
        assertNull(PreviewGrid.generationMode(request));
        for (String unsupported : new String[] {"coarse", "", "dense-block-columns-v2"}) {
            request.addProperty("generationMode", unsupported);
            assertThrows(IllegalArgumentException.class, () -> PreviewGrid.generationMode(request));
        }
        JsonObject global = global(32768, 32768);
        global.addProperty("storagePolicy", "unknown");
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewGrid.create(
                                TILE, 1, global, window(0, 0, 512, 512), PreviewGrid.DENSE_MODE));
        global.addProperty("storagePolicy", PreviewGrid.DENSE_STORAGE);
        assertDoesNotThrow(() ->
                PreviewGrid.create(
                        TILE, 1, global, window(0, 0, 512, 512), PreviewGrid.DENSE_MODE));
    }

    private static JsonObject global(int width, int height) {
        JsonObject bounds = new JsonObject(), grid = new JsonObject();
        bounds.addProperty("minX", -32768);
        bounds.addProperty("minZ", -32768);
        bounds.addProperty("maxXExclusive", -32768 + width);
        bounds.addProperty("maxZExclusive", -32768 + height);
        grid.add("blockBounds", bounds);
        grid.addProperty("width", width);
        grid.addProperty("height", height);
        grid.addProperty("blocksPerPixel", 1);
        return grid;
    }

    private static JsonObject denseGlobal(int width, int height) {
        JsonObject grid = global(width, height);
        grid.addProperty("storagePolicy", PreviewGrid.DENSE_STORAGE);
        return grid;
    }

    private static JsonObject window(int minColumn, int minRow, int maxColumn, int maxRow) {
        JsonObject result = new JsonObject();
        result.addProperty("minColumn", minColumn);
        result.addProperty("minRow", minRow);
        result.addProperty("maxColumnExclusive", maxColumn);
        result.addProperty("maxRowExclusive", maxRow);
        return result;
    }
}
