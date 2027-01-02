package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;

final class TerrainChunkSnapshot implements WeightedCacheValue, TerrainChunkView {
    private static final WaterBodyKind[] WATER_KIND_VALUES = WaterBodyKind.values();
    private final int chunkMinX;
    private final int chunkMinZ;
    private final long[] inBoundsBits;
    private final short[] rawTerrainY;
    private final short[] effectiveSolidTopY;
    private final short[] waterSurfaceY;
    private final long[] oceanMaskBits;
    private final long[] inlandMaskBits;
    private final long[] inlandWaterInteriorBits;
    private final byte[] waterKindOrdinals;
    private final float[] continentalness;
    private final float[] erosion;
    private final float[] weirdness;
    private final boolean inlandWaterEnabled;
    private final boolean waterDataComplete;
    private final long[] sourceWaterDataAvailableBits;
    private final long[] sourceWaterPixelKnownBits;

    TerrainChunkSnapshot(
            int chunkMinX,
            int chunkMinZ,
            long[] inBoundsBits,
            short[] rawTerrainY,
            short[] effectiveSolidTopY,
            short[] waterSurfaceY,
            long[] oceanMaskBits,
            long[] inlandMaskBits,
            long[] inlandWaterInteriorBits,
            byte[] waterKindOrdinals,
            float[] continentalness,
            float[] erosion,
            float[] weirdness,
            boolean inlandWaterEnabled,
            boolean waterDataComplete,
            long[] sourceWaterDataAvailableBits,
            long[] sourceWaterPixelKnownBits) {
        this.chunkMinX = chunkMinX;
        this.chunkMinZ = chunkMinZ;
        this.inBoundsBits = inBoundsBits;
        this.rawTerrainY = rawTerrainY;
        this.effectiveSolidTopY = effectiveSolidTopY;
        this.waterSurfaceY = waterSurfaceY;
        this.oceanMaskBits = oceanMaskBits;
        this.inlandMaskBits = inlandMaskBits;
        this.inlandWaterInteriorBits = inlandWaterInteriorBits;
        this.waterKindOrdinals = waterKindOrdinals;
        this.continentalness = continentalness;
        this.erosion = erosion;
        this.weirdness = weirdness;
        this.inlandWaterEnabled = inlandWaterEnabled;
        this.waterDataComplete = waterDataComplete;
        this.sourceWaterDataAvailableBits = sourceWaterDataAvailableBits;
        this.sourceWaterPixelKnownBits = sourceWaterPixelKnownBits;
    }

    @Override
    public int chunkMinX() {
        return chunkMinX;
    }

    @Override
    public int chunkMinZ() {
        return chunkMinZ;
    }

    @Override
    public boolean containsBlock(int blockX, int blockZ) {
        long localX = (long) blockX - chunkMinX;
        long localZ = (long) blockZ - chunkMinZ;
        return localX >= 0
                && localX < TerrainService.CHUNK_WIDTH
                && localZ >= 0
                && localZ < TerrainService.CHUNK_WIDTH;
    }

    @Override
    public boolean inBounds(int blockX, int blockZ) {
        return localIndexOrNegative(blockX, blockZ) >= 0;
    }

    @Override
    public int terrainY(int blockX, int blockZ) {
        return resolveRawTerrainY(blockX, blockZ);
    }

    @Override
    public int effectiveSolidTopY(int blockX, int blockZ) {
        return resolveEffectiveSolidTopY(blockX, blockZ);
    }

    @Override
    public int inlandWaterSurfaceY(int blockX, int blockZ) {
        return resolveWaterSurfaceY(blockX, blockZ);
    }

    @Override
    public WaterBodyKind waterBodyKind(int blockX, int blockZ) {
        return resolveWaterKind(blockX, blockZ);
    }

    @Override
    public boolean inlandWaterEnabled() {
        return inlandWaterEnabled;
    }

    @Override
    public boolean waterDataComplete() {
        return waterDataComplete;
    }

    @Override
    public boolean sourceWaterDataAvailableAt(int blockX, int blockZ) {
        int index = localIndexOrNegative(blockX, blockZ);
        return index >= 0 && getBit(sourceWaterDataAvailableBits, index);
    }

    @Override
    public boolean sourceWaterPixelKnownAt(int blockX, int blockZ) {
        int index = localIndexOrNegative(blockX, blockZ);
        return index >= 0 && getBit(sourceWaterPixelKnownBits, index);
    }

    int resolveRawTerrainY(int blockX, int blockZ) {
        int index = localIndexOrNegative(blockX, blockZ);
        if (index < 0) {
            return TerrainService.OUT_OF_BOUNDS_SOLID_TOP_Y;
        }
        return rawTerrainY[index];
    }

    int resolveEffectiveSolidTopY(int blockX, int blockZ) {
        int index = localIndexOrNegative(blockX, blockZ);
        if (index < 0) {
            return TerrainService.OUT_OF_BOUNDS_SOLID_TOP_Y;
        }
        return effectiveSolidTopY[index];
    }

    int resolveWaterSurfaceY(int blockX, int blockZ) {
        int index = localIndexOrNegative(blockX, blockZ);
        if (index < 0) {
            return EarthGenConfig.MIN_Y;
        }
        return waterSurfaceY[index];
    }

    WaterBodyKind resolveWaterKind(int blockX, int blockZ) {
        int index = localIndexOrNegative(blockX, blockZ);
        if (index < 0) {
            return WaterBodyKind.NONE;
        }
        int ordinal = waterKindOrdinals[index] & 0xFF;
        if (ordinal < 0 || ordinal >= WATER_KIND_VALUES.length) {
            return WaterBodyKind.NONE;
        }
        return WATER_KIND_VALUES[ordinal];
    }

    float resolveContinentalness(int blockX, int blockZ) {
        return continentalness[localIndexUnchecked(blockX, blockZ)];
    }

    float resolveErosion(int blockX, int blockZ) {
        return erosion[localIndexUnchecked(blockX, blockZ)];
    }

    float resolveWeirdness(int blockX, int blockZ) {
        return weirdness[localIndexUnchecked(blockX, blockZ)];
    }

    float resolveDepth(int blockX, int blockZ) {
        return (float) TerrainService.depthFromTerrainY(resolveRawTerrainY(blockX, blockZ));
    }

    @Override
    public boolean oceanAt(int blockX, int blockZ) {
        int index = localIndexOrNegative(blockX, blockZ);
        if (index < 0) {
            return false;
        }
        return getBit(oceanMaskBits, index);
    }

    boolean inlandAt(int blockX, int blockZ) {
        int index = localIndexOrNegative(blockX, blockZ);
        if (index < 0) {
            return false;
        }
        return getBit(inlandMaskBits, index);
    }

    @Override
    public boolean inlandWaterInteriorAt(int blockX, int blockZ) {
        int index = localIndexOrNegative(blockX, blockZ);
        return index >= 0 && getBit(inlandWaterInteriorBits, index);
    }

    private int localIndexUnchecked(int blockX, int blockZ) {
        return localIndex(blockX - chunkMinX, blockZ - chunkMinZ);
    }

    private int localIndexOrNegative(int blockX, int blockZ) {
        int localX = blockX - chunkMinX;
        int localZ = blockZ - chunkMinZ;
        if (localX < 0
                || localX >= TerrainService.CHUNK_WIDTH
                || localZ < 0
                || localZ >= TerrainService.CHUNK_WIDTH) {
            return -1;
        }
        int index = localIndex(localX, localZ);
        return getBit(inBoundsBits, index) ? index : -1;
    }

    private static int localIndex(int localX, int localZ) {
        return localX * TerrainService.CHUNK_WIDTH + localZ;
    }

    static void setBit(long[] bits, int index, boolean value) {
        int word = index >>> 6;
        long mask = 1L << (index & 63);
        if (value) {
            bits[word] |= mask;
        } else {
            bits[word] &= ~mask;
        }
    }

    static boolean getBit(long[] bits, int index) {
        int word = index >>> 6;
        long mask = 1L << (index & 63);
        return (bits[word] & mask) != 0L;
    }

    @Override
    public int estimatedBytes() {
        int boundsBytes = inBoundsBits.length * Long.BYTES;
        int terrainHeightBytes =
                rawTerrainY.length * Short.BYTES + effectiveSolidTopY.length * Short.BYTES;
        int waterHeightBytes = waterSurfaceY.length * Short.BYTES;
        int waterClassificationBytes =
                oceanMaskBits.length * Long.BYTES
                        + inlandMaskBits.length * Long.BYTES
                        + inlandWaterInteriorBits.length * Long.BYTES
                        + waterKindOrdinals.length;
        int terrainMetricBytes =
                continentalness.length * Float.BYTES
                        + erosion.length * Float.BYTES
                        + weirdness.length * Float.BYTES;
        int waterStateBytes = 2 * Byte.BYTES;
        int sourceWaterSupportBytes =
                sourceWaterDataAvailableBits.length * Long.BYTES
                        + sourceWaterPixelKnownBits.length * Long.BYTES;

        return boundsBytes
                + terrainHeightBytes
                + waterHeightBytes
                + waterClassificationBytes
                + terrainMetricBytes
                + waterStateBytes
                + sourceWaterSupportBytes;
    }
}
