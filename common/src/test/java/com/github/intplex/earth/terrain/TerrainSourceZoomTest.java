package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class TerrainSourceZoomTest {
    @Test
    void terrainTileUriAllowsVerifiedCoarseSourcesWhileWorldScaleStaysRestricted() {
        assertEquals(
            "https://elevation-tiles-prod.s3.amazonaws.com/terrarium/7/29/25.png",
            TerrariumTileService.buildTileUri(new TileKey(29, 25), 7).toString()
        );
        assertEquals(128, TerrainSourceZoom.tileCount(7));
        assertEquals(32768, TerrainSourceZoom.pixelSpan(7));
        assertThrows(IllegalArgumentException.class, () -> TerrariumTileService.buildTileUri(new TileKey(0, 0), 6));
        assertThrows(IllegalArgumentException.class, () -> TerrariumTileService.buildTileUri(new TileKey(0, 0), 13));
        assertThrows(IllegalArgumentException.class, () -> EarthGenConfig.setActiveZoom(7));
    }
}
