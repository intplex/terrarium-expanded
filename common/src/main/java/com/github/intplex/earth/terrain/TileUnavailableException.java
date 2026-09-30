package com.github.intplex.earth.terrain;

/** An external raster could not be fetched or decoded; not a worldgen programming error. */
public class TileUnavailableException extends IllegalStateException {
    public TileUnavailableException(String message) {
        super(message);
    }

    public TileUnavailableException(String message, Throwable cause) {
        super(message, cause);
    }
}
