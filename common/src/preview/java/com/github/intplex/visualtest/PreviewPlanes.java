package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.MappedWaterPolicy;
import com.github.intplex.earth.terrain.TerrainChunkView;
import com.github.intplex.earth.terrain.WaterBodyKind;
import com.google.gson.JsonObject;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.List;
import java.util.TreeMap;
import java.util.function.BiFunction;
import java.util.concurrent.CancellationException;
import java.util.ArrayList;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Future;

/** Bounded retained grid. Snapshot layout never escapes into the image row layout. */
final class PreviewPlanes {
    @FunctionalInterface
    interface ChunkSource {
        TerrainChunkView acquire(int x, int z);
    }

    record Bounds(int minX, int minZ, int maxXExclusive, int maxZExclusive) {
        Bounds {
            long width = (long) maxXExclusive - minX;
            long height = (long) maxZExclusive - minZ;
            if (width < 1 || height < 1 || width > 512 || height > 512) {
                throw new IllegalArgumentException("Preview tile bounds must be nonempty and at most 512 blocks per axis");
            }
        }

        static Bounds fromJson(JsonObject bounds) {
            return new Bounds(exactInt(bounds, "minX"), exactInt(bounds, "minZ"),
                exactInt(bounds, "maxXExclusive"), exactInt(bounds, "maxZExclusive"));
        }

        JsonObject toJson() {
            JsonObject result = new JsonObject();
            result.addProperty("minX", minX);
            result.addProperty("minZ", minZ);
            result.addProperty("maxXExclusive", maxXExclusive);
            result.addProperty("maxZExclusive", maxZExclusive);
            return result;
        }
    }

    final Bounds bounds;
    final int spacing;
    final int width;
    final int height;
    final JsonObject globalGrid;
    final JsonObject sampleWindow;
    final int anchorX;
    final int anchorZ;
    private final int sampleMaxX;
    private final int sampleMaxZ;
    private final int columnStart;
    private final int rowStart;
    final Map<String, int[]> integers = new LinkedHashMap<>();
    final Map<String, byte[]> bytes = new LinkedHashMap<>();
    int snapshots;
    List<String> biomeDictionary;
    int biomeQuartCellsSampled;

    void sampleBiomes(BiFunction<Integer, Integer, String> source) {
        String[] ids = new String[width * height];
        TreeMap<String, Integer> dictionary = new TreeMap<>();
        byte[] validity = new byte[ids.length];
        for (int v = 0; v < height; v++) {
            if (Thread.currentThread().isInterrupted()) throw new CancellationException("Preview biome sampling cancelled");
            for (int u = 0; u < width; u++) {
                int index = v * width + u;
                if (bytes.get("columnValid")[index] != 1) continue;
                String id = source.apply(sampleX(u), sampleZ(v));
                if (id == null || !id.matches("[a-z0-9_.-]+:[a-z0-9_./-]+")) {
                    throw new IllegalArgumentException("Invalid surface biome registry ID at x=" + sampleX(u) + " z=" + sampleZ(v) + ": " + id);
                }
                ids[index] = id;
                dictionary.put(id, 0);
                validity[index] = 1;
            }
        }
        biomeDictionary = List.copyOf(dictionary.keySet());
        for (int i = 0; i < biomeDictionary.size(); i++) dictionary.put(biomeDictionary.get(i), i);
        int[] indexes = new int[ids.length];
        for (int i = 0; i < ids.length; i++) if (validity[i] == 1) indexes[i] = dictionary.get(ids[i]);
        integers.put("biomeId", indexes);
        bytes.put("biomeIdValid", validity);
    }

    PreviewPlanes(Bounds bounds, int spacing) {
        this(bounds, spacing, null, null);
    }

    PreviewPlanes(Bounds bounds, int spacing, JsonObject globalGrid, JsonObject sampleWindow) {
        if (spacing < 1 || spacing > 64 || (spacing & (spacing - 1)) != 0) {
            throw new IllegalArgumentException("blocksPerPixel must be one of 1,2,4,8,16,32,64");
        }
        this.bounds = bounds;
        this.spacing = spacing;
        if ((globalGrid == null) != (sampleWindow == null)) {
            throw new IllegalArgumentException("Regional sampling requires both globalGrid and sampleWindow");
        }
        this.globalGrid = globalGrid == null ? null : globalGrid.deepCopy();
        this.sampleWindow = sampleWindow == null ? null : sampleWindow.deepCopy();
        if (globalGrid == null) {
            anchorX = bounds.minX(); anchorZ = bounds.minZ();
            sampleMaxX = bounds.maxXExclusive(); sampleMaxZ = bounds.maxZExclusive();
            columnStart = rowStart = 0;
            width = Math.ceilDiv(bounds.maxXExclusive() - bounds.minX(), spacing);
            height = Math.ceilDiv(bounds.maxZExclusive() - bounds.minZ(), spacing);
        } else {
            JsonObject region = globalGrid.getAsJsonObject("blockBounds");
            anchorX = exactInt(region, "minX"); anchorZ = exactInt(region, "minZ");
            sampleMaxX = exactInt(region, "maxXExclusive"); sampleMaxZ = exactInt(region, "maxZExclusive");
            int globalWidth = exactInt(globalGrid, "width"), globalHeight = exactInt(globalGrid, "height");
            columnStart = exactInt(sampleWindow, "minColumn"); rowStart = exactInt(sampleWindow, "minRow");
            int columnEnd = exactInt(sampleWindow, "maxColumnExclusive"), rowEnd = exactInt(sampleWindow, "maxRowExclusive");
            if (sampleMaxX <= anchorX || sampleMaxZ <= anchorZ
                    || exactInt(globalGrid, "blocksPerPixel") != spacing
                    || globalWidth != Math.ceilDiv((long) sampleMaxX - anchorX, spacing)
                    || globalHeight != Math.ceilDiv((long) sampleMaxZ - anchorZ, spacing)
                    || (long) globalWidth * globalHeight > 16_777_216L
                    || columnStart < 0 || rowStart < 0 || columnEnd > globalWidth || rowEnd > globalHeight
                    || columnEnd <= columnStart || rowEnd <= rowStart) {
                throw new IllegalArgumentException("Invalid bounded global preview grid or sample window");
            }
            width = columnEnd - columnStart; height = rowEnd - rowStart;
            if ((long) width * height > 512L * 512
                    || sampleX(0) < bounds.minX() || sampleX(width - 1) >= bounds.maxXExclusive()
                    || sampleZ(0) < bounds.minZ() || sampleZ(height - 1) >= bounds.maxZExclusive()) {
                throw new IllegalArgumentException("Regional sample window is not owned by the clipped tile bounds");
            }
        }
        for (String name : new String[] {"terrainY", "effectiveSolidTopY", "inlandWaterY", "mappedWaterSurfaceY"}) {
            integers.put(name, new int[width * height]);
        }
        for (String name : new String[] {"columnValid", "inlandWaterYValid", "mappedWaterSurfaceYValid", "oceanMask",
                "inlandWaterInterior", "waterBodyKind", "waterDataComplete", "inlandWaterEnabled",
                "sourceWaterDataAvailable", "sourceWaterPixelKnown"}) {
            bytes.put(name, new byte[width * height]);
        }
    }

    int sampleX(int u) {
        return (int) Math.min((long) sampleMaxX - 1, (long) anchorX + ((long) columnStart + u) * spacing + spacing / 2);
    }

    int sampleZ(int v) {
        return (int) Math.min((long) sampleMaxZ - 1, (long) anchorZ + ((long) rowStart + v) * spacing + spacing / 2);
    }

    void sample(ChunkSource source, int seaLevel) {
        sample(source, seaLevel, 1);
    }

    void sample(ChunkSource source, int seaLevel, int workers) {
        if (workers < 1 || workers > 8) throw new IllegalArgumentException("Preview workers must be in 1..8");
        if (workers == 1) { sampleSequential(source, seaLevel); return; }
        // At most workers snapshot references are in flight; writes use disjoint indexes.
        var executor = Executors.newFixedThreadPool(workers);
        var pending = new ArrayList<Future<?>>();
        try {
            for (int v0 = 0; v0 < height;) {
                int v1 = v0 + 1;
                while (v1 < height && Math.floorDiv(sampleZ(v1), 16) == Math.floorDiv(sampleZ(v0), 16)) v1++;
                for (int u0 = 0; u0 < width;) {
                    if (Thread.currentThread().isInterrupted()) throw new CancellationException("Preview sampling cancelled");
                    int u1 = u0 + 1;
                    while (u1 < width && Math.floorDiv(sampleX(u1), 16) == Math.floorDiv(sampleX(u0), 16)) u1++;
                    final int left = u0, right = u1, top = v0, bottom = v1;
                    pending.add(executor.submit(() -> sampleSnapshot(source, seaLevel, left, right, top, bottom)));
                    snapshots++;
                    if (pending.size() == workers) awaitSnapshots(pending);
                    u0 = u1;
                }
                v0 = v1;
            }
            awaitSnapshots(pending);
        } finally {
            pending.forEach(future -> future.cancel(true));
            executor.shutdownNow();
            try {
                if (!executor.awaitTermination(30, java.util.concurrent.TimeUnit.SECONDS))
                    throw new IllegalStateException("Preview sampling workers did not stop after cancellation");
            } catch (InterruptedException interrupted) { Thread.currentThread().interrupt(); }
        }
    }

    private static void awaitSnapshots(ArrayList<Future<?>> pending) {
        try {
            for (Future<?> future : pending) future.get();
            pending.clear();
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new CancellationException("Preview sampling cancelled");
        } catch (ExecutionException failed) {
            if (failed.getCause() instanceof RuntimeException exception) throw exception;
            if (failed.getCause() instanceof Error error) throw error;
            throw new IllegalStateException("Preview snapshot failed", failed.getCause());
        }
    }

    private void sampleSnapshot(ChunkSource source, int seaLevel, int u0, int u1, int v0, int v1) {
        TerrainChunkView snapshot = source.acquire(sampleX(u0), sampleZ(v0));
        for (int v = v0; v < v1; v++) for (int u = u0; u < u1; u++) {
            int x = sampleX(u), z = sampleZ(v);
            if (snapshot.inBounds(x, z)) read(snapshot, x, z, v * width + u, seaLevel);
            else bytes.get("columnValid")[v * width + u] = 2;
        }
    }

    private void sampleSequential(ChunkSource source, int seaLevel) {
        // Rows/columns belonging to each chunk are contiguous. Skip chunks with no retained sample.
        for (int v0 = 0; v0 < height;) {
            int chunkZ = Math.floorDiv(sampleZ(v0), 16);
            int v1 = v0 + 1;
            while (v1 < height && Math.floorDiv(sampleZ(v1), 16) == chunkZ) v1++;
            for (int u0 = 0; u0 < width;) {
                if (Thread.currentThread().isInterrupted()) throw new CancellationException("Preview sampling cancelled");
                int chunkX = Math.floorDiv(sampleX(u0), 16);
                int u1 = u0 + 1;
                while (u1 < width && Math.floorDiv(sampleX(u1), 16) == chunkX) u1++;
                TerrainChunkView snapshot = source.acquire(sampleX(u0), sampleZ(v0));
                snapshots++;
                for (int v = v0; v < v1; v++) {
                    for (int u = u0; u < u1; u++) {
                        int x = sampleX(u);
                        int z = sampleZ(v);
                        if (snapshot.inBounds(x, z)) read(snapshot, x, z, v * width + u, seaLevel);
                        else bytes.get("columnValid")[v * width + u] = 2; // Observed outside Earth coverage.
                    }
                }
                u0 = u1;
            }
            v0 = v1;
        }
    }

    private void read(TerrainChunkView snapshot, int x, int z, int index, int seaLevel) {
        bytes.get("columnValid")[index] = 1;
        int terrain = snapshot.terrainY(x, z);
        int bed = snapshot.effectiveSolidTopY(x, z);
        boolean ocean = snapshot.oceanAt(x, z);
        WaterBodyKind kind = snapshot.waterBodyKind(x, z);
        boolean inland = snapshot.inlandWaterEnabled() && kind != WaterBodyKind.NONE;
        int head = inland ? snapshot.inlandWaterSurfaceY(x, z) : 0;
        int surface = MappedWaterPolicy.mappedWaterSurfaceY(bed, seaLevel, ocean, inland, head);
        integers.get("terrainY")[index] = terrain;
        integers.get("effectiveSolidTopY")[index] = bed;
        integers.get("inlandWaterY")[index] = head;
        integers.get("mappedWaterSurfaceY")[index] = surface == MappedWaterPolicy.NO_SURFACE_WATER ? 0 : surface;
        bytes.get("inlandWaterYValid")[index] = (byte) (inland ? 1 : 2);
        bytes.get("mappedWaterSurfaceYValid")[index] = (byte) (surface == MappedWaterPolicy.NO_SURFACE_WATER ? 2 : 1);
        set("oceanMask", index, ocean);
        set("inlandWaterInterior", index, snapshot.inlandWaterInteriorAt(x, z));
        bytes.get("waterBodyKind")[index] = switch (kind) { case NONE -> 0; case LAKE -> 1; case RIVER -> 2; };
        set("waterDataComplete", index, snapshot.waterDataComplete());
        set("inlandWaterEnabled", index, snapshot.inlandWaterEnabled());
        set("sourceWaterDataAvailable", index, snapshot.sourceWaterDataAvailableAt(x, z));
        set("sourceWaterPixelKnown", index, snapshot.sourceWaterPixelKnownAt(x, z));
    }

    private void set(String name, int index, boolean value) {
        bytes.get(name)[index] = (byte) (value ? 1 : 0);
    }

    JsonObject statistics() {
        JsonObject result = new JsonObject();
        int valid = 0;
        int degraded = 0;
        int completeWater = 0;
        int enabledWater = 0;
        for (int i = 0; i < width * height; i++) {
            if (bytes.get("columnValid")[i] != 1) continue;
            valid++;
            if (bytes.get("waterDataComplete")[i] == 1) completeWater++;
            if (bytes.get("inlandWaterEnabled")[i] == 1) {
                enabledWater++;
                if (bytes.get("waterDataComplete")[i] == 0 || bytes.get("sourceWaterDataAvailable")[i] == 0
                        || bytes.get("sourceWaterPixelKnown")[i] == 0) degraded++;
            }
        }
        result.addProperty("plannedSamples", width * height);
        result.addProperty("validSamples", valid);
        result.addProperty("missingSamples", width * height - valid);
        result.addProperty("degradedSamples", degraded);
        result.addProperty("waterDataCompleteSamples", completeWater);
        result.addProperty("inlandWaterEnabledSamples", enabledWater);
        result.addProperty("snapshotsVisited", snapshots);
        result.add("terrainY", range("terrainY"));
        result.add("effectiveSolidTopY", range("effectiveSolidTopY"));
        if (biomeDictionary != null) {
            int biomeValid = 0;
            TreeMap<String, Integer> counts = new TreeMap<>();
            for (int i = 0; i < width * height; i++) {
                if (bytes.get("biomeIdValid")[i] != 1) continue;
                biomeValid++;
                counts.merge(biomeDictionary.get(integers.get("biomeId")[i]), 1, Integer::sum);
            }
            result.addProperty("biomeValidSamples", biomeValid);
            result.addProperty("biomeMissingSamples", width * height - biomeValid);
            result.addProperty("biomeQuartCellsSampled", biomeQuartCellsSampled);
            JsonObject countJson = new JsonObject();
            counts.forEach(countJson::addProperty);
            result.add("biomeSampleCounts", countJson);
        }
        return result;
    }

    private JsonObject range(String name) {
        Integer min = null;
        Integer max = null;
        int[] values = integers.get(name);
        byte[] valid = bytes.get("columnValid");
        for (int i = 0; i < values.length; i++) {
            if (valid[i] != 1) continue;
            min = min == null ? values[i] : Math.min(min, values[i]);
            max = max == null ? values[i] : Math.max(max, values[i]);
        }
        JsonObject range = new JsonObject();
        range.addProperty("min", min);
        range.addProperty("max", max);
        return range;
    }

    static int exactInt(JsonObject object, String name) {
        try {
            return object.get(name).getAsBigDecimal().intValueExact();
        } catch (RuntimeException invalid) {
            throw new IllegalArgumentException(name + " must be an exact signed 32-bit integer", invalid);
        }
    }
}
