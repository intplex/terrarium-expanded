package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.Test;

class TerrainSourceZoomTest {
    @Test
    void terrainTileUriAllowsVerifiedCoarseSourcesWhileWorldScaleStaysRestricted() {
        assertEquals(
                "https://elevation-tiles-prod.s3.amazonaws.com/terrarium/7/29/25.png",
                TerrariumTileService.buildTileUri(new TileKey(29, 25), 7).toString());
        assertEquals(128, TerrainSourceZoom.tileCount(7));
        assertEquals(32768, TerrainSourceZoom.pixelSpan(7));
        assertEquals(
                "https://elevation-tiles-prod.s3.amazonaws.com/terrarium/6/19/5.png",
                TerrariumTileService.buildTileUri(new TileKey(19, 5), 6).toString());
        assertEquals(64, TerrainSourceZoom.tileCount(6));
        assertEquals(16384, TerrainSourceZoom.pixelSpan(6));
        assertThrows(
                IllegalArgumentException.class,
                () -> TerrariumTileService.buildTileUri(new TileKey(0, 0), 5));
        assertThrows(IllegalArgumentException.class, () -> EarthGenConfig.setActiveZoom(6));
        assertThrows(
                IllegalArgumentException.class,
                () -> TerrariumTileService.buildTileUri(new TileKey(0, 0), 13));
        assertThrows(IllegalArgumentException.class, () -> EarthGenConfig.setActiveZoom(7));
    }
}
