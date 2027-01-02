package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

/** Metadata-only grid validation; global extents never allocate a regional raster. */
record PreviewGrid(
        PreviewPlanes.Bounds bounds,
        int spacing,
        JsonObject globalGrid,
        JsonObject sampleWindow,
        int anchorX,
        int anchorZ,
        int maximumX,
        int maximumZ,
        int columnStart,
        int rowStart,
        int width,
        int height,
        boolean dense) {
    static final String DENSE_MODE = "dense-block-columns-v1";
    static final String DENSE_STORAGE = "tiled-block-columns-v1";
    static final long MAX_LEGACY_GLOBAL_SAMPLES = 16_777_216L;
    static final long MAX_DENSE_GLOBAL_COLUMNS = 4096L * 512 * 512;

    static String generationMode(JsonObject request) {
        if (!request.has("generationMode")) {
            return null;
        }
        var mode = request.get("generationMode");
        if (!mode.isJsonPrimitive()
                || !mode.getAsJsonPrimitive().isString()
                || !DENSE_MODE.equals(mode.getAsString())) {
            throw new IllegalArgumentException("Unsupported preview generationMode");
        }
        return mode.getAsString();
    }

    static PreviewGrid fromRequest(JsonObject request) {
        return create(
                PreviewPlanes.Bounds.fromJson(request.getAsJsonObject("blockBounds")),
                PreviewPlanes.exactInt(request, "blocksPerPixel"),
                request.getAsJsonObject("globalGrid"),
                request.getAsJsonObject("sampleWindow"),
                generationMode(request));
    }

    static PreviewGrid create(
            PreviewPlanes.Bounds bounds,
            int spacing,
            JsonObject globalGrid,
            JsonObject sampleWindow,
            String mode) {
        if (spacing < 1 || spacing > 64 || (spacing & (spacing - 1)) != 0) {
            throw new IllegalArgumentException("blocksPerPixel must be one of 1,2,4,8,16,32,64");
        }
        if (mode != null && !DENSE_MODE.equals(mode)) {
            throw new IllegalArgumentException("Unsupported preview generationMode");
        }
        boolean dense = DENSE_MODE.equals(mode);
        if (dense && spacing != 1) {
            throw new IllegalArgumentException("Dense block generation requires blocksPerPixel=1");
        }
        if ((globalGrid == null) != (sampleWindow == null)) {
            throw new IllegalArgumentException(
                    "Regional sampling requires both globalGrid and sampleWindow");
        }
        int anchorX = bounds.minX(), anchorZ = bounds.minZ();
        int maximumX = bounds.maxXExclusive(), maximumZ = bounds.maxZExclusive();
        int columnStart = 0, rowStart = 0;
        int width = Math.ceilDiv(maximumX - anchorX, spacing),
                height = Math.ceilDiv(maximumZ - anchorZ, spacing);
        if (globalGrid != null) {
            JsonObject region = globalGrid.getAsJsonObject("blockBounds");
            anchorX = PreviewPlanes.exactInt(region, "minX");
            anchorZ = PreviewPlanes.exactInt(region, "minZ");
            maximumX = PreviewPlanes.exactInt(region, "maxXExclusive");
            maximumZ = PreviewPlanes.exactInt(region, "maxZExclusive");
            int globalWidth = PreviewPlanes.exactInt(globalGrid, "width"),
                    globalHeight = PreviewPlanes.exactInt(globalGrid, "height");
            columnStart = PreviewPlanes.exactInt(sampleWindow, "minColumn");
            rowStart = PreviewPlanes.exactInt(sampleWindow, "minRow");
            int columnEnd = PreviewPlanes.exactInt(sampleWindow, "maxColumnExclusive"),
                    rowEnd = PreviewPlanes.exactInt(sampleWindow, "maxRowExclusive");
            long maximumSamples = dense ? MAX_DENSE_GLOBAL_COLUMNS : MAX_LEGACY_GLOBAL_SAMPLES;
            if (maximumX <= anchorX
                    || maximumZ <= anchorZ
                    || PreviewPlanes.exactInt(globalGrid, "blocksPerPixel") != spacing
                    || globalWidth != Math.ceilDiv((long) maximumX - anchorX, spacing)
                    || globalHeight != Math.ceilDiv((long) maximumZ - anchorZ, spacing)
                    || (long) globalWidth * globalHeight > maximumSamples
                    || columnStart < 0
                    || rowStart < 0
                    || columnEnd > globalWidth
                    || rowEnd > globalHeight
                    || columnEnd <= columnStart
                    || rowEnd <= rowStart) {
                throw new IllegalArgumentException(
                        "Invalid bounded global preview grid or sample window");
            }
            if (dense
                    ? !globalGrid.has("storagePolicy")
                            || !DENSE_STORAGE.equals(globalGrid.get("storagePolicy").getAsString())
                    : globalGrid.has("storagePolicy")) {
                throw new IllegalArgumentException(
                        "Preview global grid storagePolicy differs from generationMode");
            }
            width = columnEnd - columnStart;
            height = rowEnd - rowStart;
        }
        PreviewGrid grid =
                new PreviewGrid(
                        bounds,
                        spacing,
                        globalGrid,
                        sampleWindow,
                        anchorX,
                        anchorZ,
                        maximumX,
                        maximumZ,
                        columnStart,
                        rowStart,
                        width,
                        height,
                        dense);
        if ((long) width * height > 512L * 512
                || grid.sampleX(0) < bounds.minX()
                || grid.sampleX(width - 1) >= bounds.maxXExclusive()
                || grid.sampleZ(0) < bounds.minZ()
                || grid.sampleZ(height - 1) >= bounds.maxZExclusive()) {
            throw new IllegalArgumentException(
                    "Regional sample window is not owned by the clipped tile bounds");
        }
        if (dense
                && ((long) width != (long) bounds.maxXExclusive() - bounds.minX()
                        || (long) height != (long) bounds.maxZExclusive() - bounds.minZ())) {
            throw new IllegalArgumentException(
                    "Dense tile window must retain every owned block column");
        }
        return grid;
    }

    int sampleX(int column) {
        return (int)
                Math.min(
                        (long) maximumX - 1,
                        (long) anchorX + ((long) columnStart + column) * spacing + spacing / 2);
    }

    int sampleZ(int row) {
        return (int)
                Math.min(
                        (long) maximumZ - 1,
                        (long) anchorZ + ((long) rowStart + row) * spacing + spacing / 2);
    }
}
