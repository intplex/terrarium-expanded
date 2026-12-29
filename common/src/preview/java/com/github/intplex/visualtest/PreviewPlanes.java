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
    final boolean dense;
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
    PreviewSelection selection = PreviewSelection.all();
    int selectedColumns;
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
        this(PreviewGrid.create(bounds, spacing, globalGrid, sampleWindow, null));
    }

    PreviewPlanes(PreviewGrid grid) {
        bounds = grid.bounds(); spacing = grid.spacing(); dense = grid.dense();
        globalGrid = grid.globalGrid() == null ? null : grid.globalGrid().deepCopy();
        sampleWindow = grid.sampleWindow() == null ? null : grid.sampleWindow().deepCopy();
        anchorX = grid.anchorX(); anchorZ = grid.anchorZ();
        sampleMaxX = grid.maximumX(); sampleMaxZ = grid.maximumZ();
        columnStart = grid.columnStart(); rowStart = grid.rowStart();
        width = grid.width(); height = grid.height();
        selectedColumns = width * height;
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
        try (var pool = new PreviewSnapshotPool(workers)) { sample(source, seaLevel, pool); }
    }

    void sample(ChunkSource source, int seaLevel, PreviewSnapshotPool pool) {
        sample(source, seaLevel, pool, PreviewSelection.all());
    }

    void sample(ChunkSource source, int seaLevel, int workers, PreviewSelection selection) {
        try (var pool = new PreviewSnapshotPool(workers)) { sample(source, seaLevel, pool, selection); }
    }

    void sample(ChunkSource source, int seaLevel, PreviewSnapshotPool pool, PreviewSelection selection) {
        this.selection = selection;
        selection.requireSpacing(spacing);
        if (Thread.currentThread().isInterrupted()) throw new CancellationException("Preview sampling cancelled");
        byte[] selected = selection.full() ? null : selectionMask(selection);
        if (selectedColumns == 0) return;
        if (pool.workers() == 1) {
            if (selected == null) sampleSequential(source, seaLevel);
            else sampleSelectedSequential(source, seaLevel, selected);
            return;
        }
        // Refill completed slots immediately instead of waiting for every member of a group.
        var completed = new java.util.concurrent.ExecutorCompletionService<Void>(pool.executor());
        var pending = new java.util.HashSet<Future<Void>>();
        int[] columns = chunkBoundaries(width, this::sampleX);
        int[] rows = chunkBoundaries(height, this::sampleZ);
        int columnCount = columns.length - 1, rowCount = rows.length - 1;
        int columnBits = Integer.SIZE - Integer.numberOfLeadingZeros(columnCount - 1);
        int rowBits = Integer.SIZE - Integer.numberOfLeadingZeros(rowCount - 1);
        try {
            // Reverse Morton significance: early slots cover halves/quadrants instead of one source PNG.
            // Padding each axis visits fewer than four candidates per real job, including thin rectangles.
            for (long rank = 0; rank < (1L << (columnBits + rowBits)); rank++) {
                if (Thread.currentThread().isInterrupted()) throw new CancellationException("Preview sampling cancelled");
                int column = 0, row = 0, bit = 0;
                for (int level = 0; level < Math.max(columnBits, rowBits); level++) {
                    if (level < columnBits) column |= ((int) (rank >>> bit++) & 1) << (columnBits - level - 1);
                    if (level < rowBits) row |= ((int) (rank >>> bit++) & 1) << (rowBits - level - 1);
                }
                if (column >= columnCount || row >= rowCount) continue;
                final int left = columns[column], right = columns[column + 1], top = rows[row], bottom = rows[row + 1];
                if (selected != null && !selectedWindow(selected, left, right, top, bottom)) continue;
                pending.add(completed.submit(() -> {
                    if (selected == null) sampleSnapshot(source, seaLevel, left, right, top, bottom);
                    else sampleSelectedSnapshot(source, seaLevel, selected, left, right, top, bottom);
                    return null;
                }));
                snapshots++;
                if (pending.size() == pool.workers()) awaitSnapshot(completed, pending);
            }
            while (!pending.isEmpty()) awaitSnapshot(completed, pending);
        } finally {
            pending.forEach(future -> future.cancel(true));
        }
    }

    private byte[] selectionMask(PreviewSelection selection) {
        byte[] selected = new byte[width * height];
        selectedColumns = 0;
        if (selection.emptyThreshold()) return selected;
        for (int v = 0; v < height; v++) {
            if (Thread.currentThread().isInterrupted()) throw new CancellationException("Preview selection cancelled");
            for (int u = 0; u < width; u++) if (selection.selected(sampleX(u), sampleZ(v))) {
                selected[v * width + u] = 1;
                selectedColumns++;
            }
        }
        return selected;
    }

    private boolean selectedWindow(byte[] selected, int u0, int u1, int v0, int v1) {
        for (int v = v0; v < v1; v++) for (int u = u0; u < u1; u++) {
            if (selected[v * width + u] == 1) return true;
        }
        return false;
    }

    private void sampleSelectedSequential(ChunkSource source, int seaLevel, byte[] selected) {
        int[] columns = chunkBoundaries(width, this::sampleX);
        int[] rows = chunkBoundaries(height, this::sampleZ);
        for (int row = 0; row < rows.length - 1; row++) for (int column = 0; column < columns.length - 1; column++) {
            if (Thread.currentThread().isInterrupted()) throw new CancellationException("Preview sampling cancelled");
            int left = columns[column], right = columns[column + 1], top = rows[row], bottom = rows[row + 1];
            if (!selectedWindow(selected, left, right, top, bottom)) continue;
            sampleSelectedSnapshot(source, seaLevel, selected, left, right, top, bottom);
            snapshots++;
        }
    }

    private void sampleSelectedSnapshot(ChunkSource source, int seaLevel, byte[] selected, int u0, int u1, int v0, int v1) {
        TerrainChunkView snapshot = source.acquire(sampleX(u0), sampleZ(v0));
        for (int v = v0; v < v1; v++) for (int u = u0; u < u1; u++) {
            int index = v * width + u;
            if (selected[index] != 1) continue;
            int x = sampleX(u), z = sampleZ(v);
            if (snapshot.inBounds(x, z)) read(snapshot, x, z, index, seaLevel);
            else bytes.get("columnValid")[index] = 2;
        }
    }

    private static int[] chunkBoundaries(int samples, java.util.function.IntUnaryOperator coordinate) {
        int[] boundaries = new int[Math.min(samples + 1, 256)];
        int count = 1;
        for (int start = 0; start < samples;) {
            if (Thread.currentThread().isInterrupted()) throw new CancellationException("Preview sampling cancelled");
            int chunk = Math.floorDiv(coordinate.applyAsInt(start), 16);
            int end = start + 1;
            while (end < samples && Math.floorDiv(coordinate.applyAsInt(end), 16) == chunk) end++;
            if (count == boundaries.length) boundaries = java.util.Arrays.copyOf(boundaries, Math.min(samples + 1, boundaries.length * 2));
            boundaries[count++] = end;
            start = end;
        }
        return java.util.Arrays.copyOf(boundaries, count);
    }

    private static void awaitSnapshot(java.util.concurrent.ExecutorCompletionService<Void> completed,
                                      java.util.Set<Future<Void>> pending) {
        try {
            Future<Void> future = completed.take();
            pending.remove(future);
            future.get();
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
        result.addProperty("selectedColumns", selectedColumns);
        result.addProperty("unselectedColumns", width * height - selectedColumns);
        result.addProperty("samplePercent", selection.percent());
        result.addProperty("selectionStatisticsPolicy", "Counts and ranges describe retained selected columns; selection uses independent trials rather than a fixed quota.");
        if (dense) {
            result.addProperty("generationMode", PreviewGrid.DENSE_MODE);
            result.addProperty("retainedBlockColumns", width * height);
        }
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
