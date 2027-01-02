package com.github.intplex.earth.terrain;

/**
 * Internal, read-only surface decisions for one cached 16 by 16 block area. Obtain once per touched
 * chunk with {@link TerrainService#chunkViewAt(int, int)}. Coordinates are world block X/Z; callers
 * producing images iterate Z rows, then X. No arrays or thread-local scratch buffers escape through
 * this interface.
 *
 * <p>Heights describe refined terrain and mapped beds, not placed blocks. Check {@link
 * #inBounds(int, int)} before interpreting a column: invalid terrain/bed reads return MIN_Y - 1,
 * before the public scalar API's height fallback. Inland heads use MIN_Y when inapplicable, and
 * their kind is NONE. A retained view remains stable across subsequent sampling and cache eviction.
 * This is an internal production boundary, not the public integration API.
 */
public interface TerrainChunkView {
    int chunkMinX();

    int chunkMinZ();

    /** Geometric membership in this chunk, independent of Earth coverage. */
    boolean containsBlock(int blockX, int blockZ);

    /** Within this chunk and the configured Earth projection. */
    boolean inBounds(int blockX, int blockZ);

    /** Accepted terrain after spike suppression and configured terrain fixes. */
    int terrainY(int blockX, int blockZ);

    /** Accepted solid top, including any preserved or artificial mapped bed. */
    int effectiveSolidTopY(int blockX, int blockZ);

    /** Accepted ocean classification; does not imply a nonempty water band. */
    boolean oceanAt(int blockX, int blockZ);

    boolean inlandWaterInteriorAt(int blockX, int blockZ);

    int inlandWaterSurfaceY(int blockX, int blockZ);

    WaterBodyKind waterBodyKind(int blockX, int blockZ);

    /** Whether inland analysis was enabled when this snapshot was built. */
    boolean inlandWaterEnabled();

    /**
     * Inland head used by the generation passes and surface previews, or {@link
     * MappedWaterPolicy#NO_SURFACE_WATER} when no candidate applies. A candidate still needs a
     * buildable band and physical support for placement.
     */
    default int mappedInlandWaterY(int blockX, int blockZ) {
        return inlandWaterEnabled()
                        && inBounds(blockX, blockZ)
                        && waterBodyKind(blockX, blockZ) != WaterBodyKind.NONE
                ? inlandWaterSurfaceY(blockX, blockZ)
                : MappedWaterPolicy.NO_SURFACE_WATER;
    }

    /**
     * All required water tiles in the builder's observation halo were available. True when analysis
     * is disabled (no required inputs); inspect enabled too. This does not certify that every
     * source pixel is known.
     */
    boolean waterDataComplete();

    /**
     * Production probe availability, separate from accepted terrain/water decisions. Disabled
     * inland analysis uses the probe's true default; that does not attest to a tile read. Interpret
     * alongside {@link #inlandWaterEnabled()}.
     */
    boolean sourceWaterDataAvailableAt(int blockX, int blockZ);

    /** False for an unknown seasonal-water pixel, even with an available tile. */
    boolean sourceWaterPixelKnownAt(int blockX, int blockZ);
}
