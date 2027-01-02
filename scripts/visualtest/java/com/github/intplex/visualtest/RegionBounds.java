package com.github.intplex.visualtest;

import com.github.intplex.earth.EarthGenConfig;
import com.google.gson.JsonObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Half-open world columns and the exact containing chunks requested for them. */
public record RegionBounds(
        int minX,
        int minZ,
        int maxXExclusive,
        int maxZExclusive,
        int haloChunks,
        int zoom,
        double anchorX,
        double anchorZ,
        String selection) {
    public record Chunk(int x, int z) {}

    public RegionBounds {
        if (minX >= maxXExclusive || minZ >= maxZExclusive || haloChunks < 0 || haloChunks > 8) {
            throw new IllegalArgumentException(
                    "Region must have positive extents and haloChunks in 0..8");
        }
        if ((long) maxXExclusive - minX > 512 || (long) maxZExclusive - minZ > 512) {
            throw new IllegalArgumentException(
                    "Region interior may span at most 512 blocks per axis");
        }
        // Halo arithmetic must remain representable before chunk enumeration.
        Math.toIntExact((long) Math.floorDiv(minX, 16) * 16 - haloChunks * 16L);
        Math.toIntExact(((long) Math.floorDiv(maxXExclusive - 1, 16) + 1 + haloChunks) * 16);
        Math.toIntExact((long) Math.floorDiv(minZ, 16) * 16 - haloChunks * 16L);
        Math.toIntExact(((long) Math.floorDiv(maxZExclusive - 1, 16) + 1 + haloChunks) * 16);
        EarthGenConfig.validateZoom(zoom);
    }

    public static RegionBounds resolve(JsonObject region, int activeZoom) {
        int halo = region.has("haloChunks") ? integer(region, "haloChunks") : 2;
        if (region.has("blockBounds")) {
            JsonObject bounds = region.getAsJsonObject("blockBounds");
            int x0 = integer(bounds, "minX"), z0 = integer(bounds, "minZ");
            int x1 = integer(bounds, "maxXExclusive"), z1 = integer(bounds, "maxZExclusive");
            return new RegionBounds(
                    x0,
                    z0,
                    x1,
                    z1,
                    halo,
                    activeZoom,
                    ((long) x0 + x1) / 2.0,
                    ((long) z0 + z1) / 2.0,
                    "block-bounds");
        }
        JsonObject center = region.getAsJsonObject("center");
        var point =
                EarthGenConfig.geoToBlock(
                                center.get("latitude").getAsDouble(),
                                center.get("longitude").getAsDouble(),
                                activeZoom)
                        .orElseThrow(() ->
                                new IllegalArgumentException(
                                        "Region center is outside Mercator coordinates"));
        JsonObject size = region.getAsJsonObject("chunks");
        int width = integer(size, "width"), depth = integer(size, "depth");
        if (width < 1 || width > 32 || depth < 1 || depth > 32) {
            throw new IllegalArgumentException("Region chunk width/depth must be in 1..32");
        }
        int minChunkX = Math.floorDiv(point.x(), 16) - Math.floorDiv(width, 2);
        int minChunkZ = Math.floorDiv(point.z(), 16) - Math.floorDiv(depth, 2);
        return new RegionBounds(
                minChunkX * 16,
                minChunkZ * 16,
                (minChunkX + width) * 16,
                (minChunkZ + depth) * 16,
                halo,
                activeZoom,
                point.x(),
                point.z(),
                "geographic-center-chunk-count");
    }

    public double centerX() {
        return ((long) minX + maxXExclusive) / 2.0;
    }

    public double centerZ() {
        return ((long) minZ + maxZExclusive) / 2.0;
    }

    public int minChunkX() {
        return Math.floorDiv(minX, 16);
    }

    public int minChunkZ() {
        return Math.floorDiv(minZ, 16);
    }

    public int maxChunkXExclusive() {
        return Math.floorDiv(maxXExclusive - 1, 16) + 1;
    }

    public int maxChunkZExclusive() {
        return Math.floorDiv(maxZExclusive - 1, 16) + 1;
    }

    public int interiorChunkCount() {
        return (maxChunkXExclusive() - minChunkX()) * (maxChunkZExclusive() - minChunkZ());
    }

    public int requestedChunkCount() {
        return (maxChunkXExclusive() - minChunkX() + 2 * haloChunks)
                * (maxChunkZExclusive() - minChunkZ() + 2 * haloChunks);
    }

    /**
     * Z-major/X-minor ascending scan; reversed is its exact reversal. Parallel uses this submission
     * order.
     */
    public List<Chunk> requestedChunks(String order) {
        if (!List.of("sequential", "reversed", "bounded-parallel").contains(order)) {
            throw new IllegalArgumentException("Unknown requestOrder: " + order);
        }
        List<Chunk> result = new ArrayList<>(requestedChunkCount());
        for (int z = minChunkZ() - haloChunks; z < maxChunkZExclusive() + haloChunks; z++) {
            for (int x = minChunkX() - haloChunks; x < maxChunkXExclusive() + haloChunks; x++) {
                result.add(new Chunk(x, z));
            }
        }
        if (order.equals("reversed")) {
            Collections.reverse(result);
        }
        return List.copyOf(result);
    }

    public JsonObject toJson() {
        JsonObject result = new JsonObject();
        result.addProperty("selection", selection);
        result.addProperty(
                "coordinate_contract",
                "half-open blocks; +X east; +Z south; north at top; pixel(u,v)=(minX+u,minZ+v)");
        result.addProperty("projection", "Web Mercator via production EarthGenConfig.geoToBlock");
        result.addProperty("zoom", zoom);
        result.addProperty("earth_block_span", EarthGenConfig.blockSpanForZoom(zoom));
        result.add("interior", blocks(minX, minZ, maxXExclusive, maxZExclusive));
        result.add(
                "halo",
                blocks(
                        (minChunkX() - haloChunks) * 16,
                        (minChunkZ() - haloChunks) * 16,
                        (maxChunkXExclusive() + haloChunks) * 16,
                        (maxChunkZExclusive() + haloChunks) * 16));
        result.addProperty("halo_chunks", haloChunks);
        result.addProperty("interior_chunk_count", interiorChunkCount());
        result.addProperty("requested_chunk_count", requestedChunkCount());
        result.addProperty("anchor_block_x", anchorX);
        result.addProperty("anchor_block_z", anchorZ);
        result.addProperty("center_x", centerX());
        result.addProperty("center_z", centerZ());
        result.addProperty("centering_offset_x", centerX() - anchorX);
        result.addProperty("centering_offset_z", centerZ() - anchorZ);
        result.addProperty(
                "request_algorithm",
                "z-major/x-minor; reversed is exact reversal; bounded-parallel preserves submission order");
        result.addProperty("edge_independence_verified", false);
        return result;
    }

    private static JsonObject blocks(int x0, int z0, int x1, int z1) {
        JsonObject result = new JsonObject();
        result.addProperty("minX", x0);
        result.addProperty("minZ", z0);
        result.addProperty("maxXExclusive", x1);
        result.addProperty("maxZExclusive", z1);
        result.addProperty("width", x1 - x0);
        result.addProperty("depth", z1 - z0);
        return result;
    }

    private static int integer(JsonObject object, String field) {
        try {
            return object.get(field).getAsBigDecimal().intValueExact();
        } catch (RuntimeException failure) {
            throw new IllegalArgumentException(
                    "Region " + field + " must be a signed 32-bit integer", failure);
        }
    }
}
