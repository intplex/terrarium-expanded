package com.github.intplex.earth.terrain;

/** Partially mutated chunks must be discarded, not persisted after a failed step. */
public interface IncompleteEarthChunk {
    void terrariumExpanded$markGenerationFailed();

    boolean terrariumExpanded$generationFailed();
}
