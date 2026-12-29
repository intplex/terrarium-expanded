package com.github.intplex.earth.terrain;

import it.unimi.dsi.fastutil.longs.Long2ObjectOpenHashMap;
import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.Map;
import java.util.Objects;

/** Finds bounded lake-like source components without using chunk snapshot locks. */
final class InlandLakeResolver {
    static final int MAX_WET_CELLS = 4096;
    static final int MAX_SPAN = 128;
    private static final int[] DX = {1, -1, 0, 0};
    private static final int[] DZ = {0, 0, 1, -1};
    private static final Decision RIVER = new Decision(WaterBodyKind.RIVER, 0, 0, 0);
    private final WeightedAccessCache<Long, Decision> decisions;

    InlandLakeResolver(long maxWeightBytes, int ttlSeconds) {
        decisions = new WeightedAccessCache<>(maxWeightBytes, ttlSeconds);
    }

    // Coalesce scans, but never acquire chunk snapshot locks from the sampler.
    synchronized Decision resolve(int blockX, int blockZ, SourceSampler sampler) {
        Objects.requireNonNull(sampler, "sampler");
        long start = key(blockX, blockZ);
        Decision cached = decisions.getIfPresent(start);
        if (cached != null) {
            return cached;
        }
        Map<Long, EarthSamplingResult.TerrainProbe> samples = new Long2ObjectOpenHashMap<>();
        EarthSamplingResult.TerrainProbe first = sample(samples, sampler, blockX, blockZ);
        if (!isInland(first)) {
            return RIVER;
        }
        Map<Long, EarthSamplingResult.TerrainProbe> wet = new Long2ObjectOpenHashMap<>();
        ArrayDeque<Long> queue = new ArrayDeque<>();
        wet.put(start, first);
        queue.add(start);
        int minX = blockX;
        int maxX = blockX;
        int minZ = blockZ;
        int maxZ = blockZ;
        int lowestBankY = Integer.MAX_VALUE;
        while (!queue.isEmpty()) {
            long current = queue.removeFirst();
            int x = x(current);
            int z = z(current);
            for (int direction = 0; direction < DX.length; direction++) {
                int nextX = x + DX[direction];
                int nextZ = z + DZ[direction];
                long next = key(nextX, nextZ);
                if (wet.containsKey(next)) {
                    continue;
                }
                EarthSamplingResult.TerrainProbe probe = sample(samples, sampler, nextX, nextZ);
                // Missing/outside observations cannot certify a closed shore.
                if (!probe.inBounds() || !probe.surfaceWaterDataAvailable() || probe.ocean()) {
                    return retain(wet, RIVER);
                }
                if (!probe.rawSurfaceWater()) {
                    lowestBankY = Math.min(lowestBankY, probe.terrainY());
                    continue;
                }
                wet.put(next, probe);
                Decision known = decisions.getIfPresent(next);
                if (known != null) {
                    return retain(wet, known);
                }
                minX = Math.min(minX, nextX);
                maxX = Math.max(maxX, nextX);
                minZ = Math.min(minZ, nextZ);
                maxZ = Math.max(maxZ, nextZ);
                // Global component bounds, independent of the queried seed.
                if (wet.size() > MAX_WET_CELLS || maxX - minX + 1 > MAX_SPAN || maxZ - minZ + 1 > MAX_SPAN) {
                    return retain(wet, RIVER);
                }
                queue.addLast(next);
            }
        }
        int width = maxX - minX + 1;
        int height = maxZ - minZ + 1;
        if (wet.size() < 25 || width < 5 || height < 5
            || Math.max(width, height) > 4 * Math.min(width, height)
            || wet.size() < 0.15 * width * height || !hasBroadInterior(wet)) {
            return retain(wet, RIVER);
        }
        int[] levels = wet.values().stream().mapToInt(EarthSamplingResult.TerrainProbe::terrainY).toArray();
        Arrays.sort(levels);
        int surfaceY = levels[levels.length / 2];
        if (levels[(levels.length - 1) * 95 / 100] - levels[(levels.length - 1) * 5 / 100] > 2
            || lowestBankY < surfaceY) {
            return retain(wet, RIVER);
        }
        int canonicalX = blockX;
        int canonicalZ = blockZ;
        for (long member : wet.keySet()) {
            int memberX = x(member);
            int memberZ = z(member);
            if (memberZ < canonicalZ || memberZ == canonicalZ && memberX < canonicalX) {
                canonicalX = memberX;
                canonicalZ = memberZ;
            }
        }
        InlandLakeSubmersionSupport submersionSupport = InlandLakeSubmersionSupport.fromCompleteLake(
            wet, surfaceY, minX, minZ, width, height
        );
        return retain(wet, new Decision(WaterBodyKind.LAKE, surfaceY, canonicalX, canonicalZ, submersionSupport));
    }

    private static boolean hasBroadInterior(Map<Long, EarthSamplingResult.TerrainProbe> wet) {
        int core = 0;
        for (long member : wet.keySet()) {
            int x = x(member);
            int z = z(member);
            boolean interior = true;
            for (int dx = -2; dx <= 2 && interior; dx++) {
                for (int dz = -2; dz <= 2; dz++) {
                    if (Math.abs(dx) + Math.abs(dz) <= 2 && !wet.containsKey(key(x + dx, z + dz))) {
                        interior = false;
                        break;
                    }
                }
            }
            if (interior) {
                core++;
            }
        }
        return core >= Math.max(1, (wet.size() + 19) / 20);
    }

    private Decision retain(Map<Long, EarthSamplingResult.TerrainProbe> wet, Decision decision) {
        for (long member : wet.keySet()) {
            decisions.put(member, decision);
        }
        return decision;
    }

    private static EarthSamplingResult.TerrainProbe sample(
        Map<Long, EarthSamplingResult.TerrainProbe> samples, SourceSampler sampler, int x, int z
    ) {
        return samples.computeIfAbsent(key(x, z), ignored -> Objects.requireNonNull(sampler.sample(x, z), "source probe"));
    }

    private static boolean isInland(EarthSamplingResult.TerrainProbe probe) {
        return probe.inBounds() && probe.surfaceWaterDataAvailable() && !probe.ocean() && probe.rawSurfaceWater();
    }

    synchronized void clear() {
        decisions.clear();
    }

    long maxWeightBytes() {
        return decisions.maxWeightBytes();
    }

    long currentWeightBytes() {
        return decisions.weightedSizeBytes();
    }

    private static long key(int x, int z) {
        return (long) x << 32 | z & 0xffffffffL;
    }

    private static int x(long key) {
        return (int) (key >> 32);
    }

    private static int z(long key) {
        return (int) key;
    }

    record Decision(
        WaterBodyKind kind, int surfaceY, int canonicalX, int canonicalZ,
        InlandLakeSubmersionSupport submersionSupport
    ) implements WeightedCacheValue {
        Decision {
            Objects.requireNonNull(kind, "kind");
            Objects.requireNonNull(submersionSupport, "submersionSupport");
        }

        Decision(WaterBodyKind kind, int surfaceY, int canonicalX, int canonicalZ) {
            this(kind, surfaceY, canonicalX, canonicalZ, InlandLakeSubmersionSupport.EMPTY);
        }

        boolean supportsSubmersionAt(int blockX, int blockZ) {
            return kind == WaterBodyKind.LAKE && submersionSupport.contains(blockX, blockZ);
        }

        @Override
        public int estimatedBytes() {
            // Includes boxed key, access-map entry and shared decision, plus
            // the complete immutable certificate even after partial eviction.
            return 128 + submersionSupport.estimatedBytes();
        }
    }

    @FunctionalInterface
    interface SourceSampler {
        EarthSamplingResult.TerrainProbe sample(int blockX, int blockZ);
    }
}
