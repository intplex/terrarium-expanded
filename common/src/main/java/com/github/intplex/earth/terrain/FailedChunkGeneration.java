package com.github.intplex.earth.terrain;

/** Implemented by chunk holders to cancel dependent work after a tile outage. */
public interface FailedChunkGeneration {
    void terrariumExpanded$failPendingGeneration(TileGenerationFailure failure);
}
