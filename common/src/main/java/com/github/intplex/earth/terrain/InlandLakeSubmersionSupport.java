package com.github.intplex.earth.terrain;

import java.util.Arrays;
import java.util.BitSet;
import java.util.Map;
import java.util.Objects;

/** Immutable source-water interior membership for one complete bounded lake. */
final class InlandLakeSubmersionSupport {
    static final int INTERIOR_RADIUS = 4;
    static final int ANCHOR_RADIUS = 8;
    static final InlandLakeSubmersionSupport EMPTY =
            new InlandLakeSubmersionSupport(0, 0, 0, 0, new long[0]);

    private final int minX;
    private final int minZ;
    private final int width;
    private final int depth;
    private final long[] membership;

    private InlandLakeSubmersionSupport(
            int minX, int minZ, int width, int depth, long[] membership) {
        this.minX = minX;
        this.minZ = minZ;
        this.width = width;
        this.depth = depth;
        this.membership = membership;
    }

    /** Reads the already complete raw component; no source or chunk queries occur here. */
    static InlandLakeSubmersionSupport fromCompleteLake(
            Map<Long, EarthSamplingResult.TerrainProbe> wet,
            int surfaceY,
            int minX,
            int minZ,
            int width,
            int depth) {
        Objects.requireNonNull(wet, "wet");
        boolean boundedWidth = width > 0 && width <= InlandLakeResolver.MAX_SPAN;
        boolean boundedDepth = depth > 0 && depth <= InlandLakeResolver.MAX_SPAN;
        boolean boundedComponent = !wet.isEmpty() && wet.size() <= InlandLakeResolver.MAX_WET_CELLS;
        if (!boundedWidth || !boundedDepth || !boundedComponent) {
            return EMPTY;
        }

        int area = width * depth;
        boolean[] interior = new boolean[area];
        BitSet supported = new BitSet(area);
        int[] queue = new int[area];
        int queueHead = 0;
        int queueTail = 0;
        for (long coordinate : wet.keySet()) {
            int x = (int) (coordinate >> Integer.SIZE);
            int z = (int) coordinate;
            long localX = (long) x - minX;
            long localZ = (long) z - minZ;
            boolean withinWidth = localX >= 0 && localX < width;
            boolean withinDepth = localZ >= 0 && localZ < depth;
            if (!withinWidth || !withinDepth) {
                return EMPTY;
            }
            if (!hasFlatKnownWaterDiamond(wet, x, z, surfaceY, INTERIOR_RADIUS)) {
                continue;
            }
            int index = (int) localZ * width + (int) localX;
            interior[index] = true;
            if (hasFlatKnownWaterDiamond(wet, x, z, surfaceY, ANCHOR_RADIUS)) {
                supported.set(index);
                queue[queueTail++] = index;
            }
        }
        if (queueTail == 0) {
            return EMPTY;
        }

        // Only the same flat, shore-separated interior lobe may inherit an
        // anchor. A narrow neck or a different head cannot join two lobes.
        while (queueHead < queueTail) {
            int index = queue[queueHead++];
            int localX = index % width;
            int localZ = index / width;
            if (localX > 0) {
                queueTail = enqueueInterior(index - 1, interior, supported, queue, queueTail);
            }
            if (localX + 1 < width) {
                queueTail = enqueueInterior(index + 1, interior, supported, queue, queueTail);
            }
            if (localZ > 0) {
                queueTail = enqueueInterior(index - width, interior, supported, queue, queueTail);
            }
            if (localZ + 1 < depth) {
                queueTail = enqueueInterior(index + width, interior, supported, queue, queueTail);
            }
        }
        return new InlandLakeSubmersionSupport(minX, minZ, width, depth, supported.toLongArray());
    }

    boolean contains(int x, int z) {
        long localX = (long) x - minX;
        long localZ = (long) z - minZ;
        boolean withinWidth = localX >= 0 && localX < width;
        boolean withinDepth = localZ >= 0 && localZ < depth;
        if (!withinWidth || !withinDepth) {
            return false;
        }
        int index = (int) localZ * width + (int) localX;
        int word = index >>> 6;
        return word < membership.length && (membership[word] & (1L << (index & 63))) != 0;
    }

    int estimatedBytes() {
        // Count the shared object and array conservatively for every cache
        // entry, so even its last retained member accounts for the payload.
        return membership.length == 0 ? 0 : 64 + Long.BYTES * membership.length;
    }

    private static int enqueueInterior(
            int index, boolean[] interior, BitSet supported, int[] queue, int tail) {
        if (interior[index] && !supported.get(index)) {
            supported.set(index);
            queue[tail++] = index;
        }
        return tail;
    }

    private static boolean hasFlatKnownWaterDiamond(
            Map<Long, EarthSamplingResult.TerrainProbe> wet,
            int centerX,
            int centerZ,
            int surfaceY,
            int radius) {
        for (int dx = -radius; dx <= radius; dx++) {
            int remaining = radius - Math.abs(dx);
            for (int dz = -remaining; dz <= remaining; dz++) {
                long x = (long) centerX + dx;
                long z = (long) centerZ + dz;
                boolean validX = x >= Integer.MIN_VALUE && x <= Integer.MAX_VALUE;
                boolean validZ = z >= Integer.MIN_VALUE && z <= Integer.MAX_VALUE;
                if (!validX || !validZ) {
                    return false;
                }
                long key = x << Integer.SIZE | z & 0xffffffffL;
                EarthSamplingResult.TerrainProbe probe = wet.get(key);
                if (probe == null) {
                    return false;
                }
                boolean observed =
                        probe.inBounds()
                                && probe.surfaceWaterDataAvailable()
                                && probe.surfaceWaterPixelKnown();
                boolean sameLevelInlandWater =
                        !probe.ocean() && probe.rawSurfaceWater() && probe.terrainY() == surfaceY;
                if (!observed || !sameLevelInlandWater) {
                    return false;
                }
            }
        }
        return true;
    }

    @Override
    public boolean equals(Object other) {
        if (this == other) {
            return true;
        }
        if (!(other instanceof InlandLakeSubmersionSupport support)) {
            return false;
        }
        boolean sameOrigin = minX == support.minX && minZ == support.minZ;
        boolean sameShape = width == support.width && depth == support.depth;
        return sameOrigin && sameShape && Arrays.equals(membership, support.membership);
    }

    @Override
    public int hashCode() {
        return 31 * Objects.hash(minX, minZ, width, depth) + Arrays.hashCode(membership);
    }
}
