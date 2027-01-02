package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

/** Terrain datasets can supply a coarser recovery level than a supported Earth world. */
final class TerrainSourceZoom {
    static final int MIN_ZOOM = 6;

    private TerrainSourceZoom() {}

    static boolean isSupported(int zoom) {
        return zoom >= MIN_ZOOM && zoom <= EarthGenConfig.MAX_ZOOM;
    }

    static int validate(int zoom) {
        if (!isSupported(zoom)) {
            throw new IllegalArgumentException(
                    "Unsupported terrain source zoom "
                            + zoom
                            + "; supported source zooms are "
                            + MIN_ZOOM
                            + "-"
                            + EarthGenConfig.MAX_ZOOM);
        }
        return zoom;
    }

    static int tileCount(int zoom) {
        return 1 << validate(zoom);
    }

    static int pixelSpan(int zoom) {
        return EarthGenConfig.TILE_SIZE << validate(zoom);
    }
}
