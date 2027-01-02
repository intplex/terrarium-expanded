package com.github.intplex.earth;

import java.util.Optional;
import java.util.OptionalDouble;

/**
 * Immutable, thread-safe geographic mapping for one Earth source's configured zoom. All operations
 * are pure and remain usable without an active server or tile services.
 */
public final class EarthProjection {
    private final int zoom;
    private final int span;
    private final int halfSpan;

    EarthProjection(int zoom) {
        this.zoom = EarthGenConfig.validateZoom(zoom);
        this.span = EarthGenConfig.blockSpanForZoom(zoom);
        this.halfSpan = span / 2;
    }

    public int zoom() {
        return zoom;
    }

    /**
     * Width and depth of the Earth map in blocks; valid block coordinates are [-span/2, span/2).
     */
    public int blockSpan() {
        return span;
    }

    /** Converts an integer block origin; X increases east and Z increases south. */
    public Optional<GeoCoordinates> blockToGeo(int blockX, int blockZ) {
        return EarthGenConfig.blockToGeo(blockX, blockZ, zoom)
                .map(point -> new GeoCoordinates(point.latitude(), point.longitude()));
    }

    /**
     * Converts degrees to the containing block using flooring and world-edge clamping. Exact
     * origins returned by blockToGeo round-trip to the same block. Invalid or non-finite geographic
     * inputs return empty.
     */
    public Optional<BlockCoordinates> geoToBlock(double latitude, double longitude) {
        return EarthGenConfig.geoToBlock(latitude, longitude, zoom)
                .map(point -> new BlockCoordinates(point.x(), point.z()));
    }

    /** Returns the exact geographic edges of a fully in-bounds 16 by 16 block chunk. */
    public Optional<GeoBounds> chunkBounds(int chunkX, int chunkZ) {
        long westX = (long) chunkX * 16;
        long northZ = (long) chunkZ * 16;
        return bounds(westX, northZ, westX + 16, northZ + 16);
    }

    /**
     * Geographic bounds of a half-open block rectangle. Maximum coordinates are outer edges, not
     * the last included blocks, and may equal the world extent. Empty/reversed extents throw;
     * rectangles outside Earth return empty.
     */
    public Optional<GeoBounds> blockBounds(
            int minBlockX, int minBlockZ, int maxBlockXExclusive, int maxBlockZExclusive) {
        if (minBlockX >= maxBlockXExclusive || minBlockZ >= maxBlockZExclusive) {
            throw new IllegalArgumentException(
                    "Block rectangle must have positive width and depth");
        }
        return bounds(minBlockX, minBlockZ, maxBlockXExclusive, maxBlockZExclusive);
    }

    private Optional<GeoBounds> bounds(long westX, long northZ, long eastX, long southZ) {
        if (westX < -halfSpan || eastX > halfSpan || northZ < -halfSpan || southZ > halfSpan) {
            return Optional.empty();
        }
        var northWest = EarthGenConfig.blockBoundaryToGeo(westX, northZ, zoom);
        var southEast = EarthGenConfig.blockBoundaryToGeo(eastX, southZ, zoom);
        return Optional.of(
                new GeoBounds(
                        northWest.longitude(),
                        southEast.latitude(),
                        southEast.longitude(),
                        northWest.latitude()));
    }

    /** Geographic bounds plus spherical horizontal dimensions and area for a block rectangle. */
    public Optional<EarthGeometry.FootprintMetrics> blockFootprint(
            int minBlockX, int minBlockZ, int maxBlockXExclusive, int maxBlockZExclusive) {
        return blockBounds(minBlockX, minBlockZ, maxBlockXExclusive, maxBlockZExclusive)
                .flatMap(EarthGeometry::measure);
    }

    /** Spherical horizontal footprint measurements for one Minecraft chunk. */
    public Optional<EarthGeometry.FootprintMetrics> chunkFootprint(int chunkX, int chunkZ) {
        return chunkBounds(chunkX, chunkZ).flatMap(EarthGeometry::measure);
    }

    /**
     * Local horizontal ground meters per block at a geographic position. Latitude affects scale;
     * longitude is validated but does not. This is not vertical scale.
     */
    public OptionalDouble metersPerBlockAtGeo(double latitude, double longitude) {
        return EarthGeometry.metersPerPixel(latitude, longitude, zoom, EarthGenConfig.TILE_SIZE);
    }

    /** Local horizontal scale at a valid block origin, using this projection's captured zoom. */
    public OptionalDouble metersPerBlockAtBlock(int blockX, int blockZ) {
        var point = blockToGeo(blockX, blockZ);
        if (point.isEmpty()) {
            return OptionalDouble.empty();
        }
        var geographic = point.orElseThrow();
        return metersPerBlockAtGeo(geographic.latitude(), geographic.longitude());
    }

    /** Direct geographic-to-XYZ projection without Minecraft block quantization. */
    public Optional<WebMercatorTilePosition> geoToTile(
            double latitude, double longitude, int tileZoom) {
        return EarthGeometry.geoToTile(latitude, longitude, tileZoom, span);
    }

    /** Geographic edges of a standard external XYZ tile, independent of this world's zoom. */
    public GeoBounds tileBounds(int tileZoom, int tileX, int tileY) {
        return EarthGeometry.tileBounds(tileZoom, tileX, tileY);
    }

    /**
     * Projects one block origin to a standard XYZ tile and normalized offsets within that tile. The
     * dataset zoom (0 through 30) is independent of the Earth zoom. This does not enumerate all
     * tiles intersecting a chunk or describe Terrarium's internal grouped ecoregion tiles. No data
     * is fetched.
     */
    public Optional<WebMercatorTilePosition> projectToTile(int blockX, int blockZ, int tileZoom) {
        if (tileZoom < 0 || tileZoom > 30) {
            throw new IllegalArgumentException("Tile zoom must be between 0 and 30");
        }
        if (!containsBlock(blockX, blockZ)) {
            return Optional.empty();
        }
        double tilePositionX = Math.scalb((blockX + (double) halfSpan) / span, tileZoom);
        double tilePositionY = Math.scalb((blockZ + (double) halfSpan) / span, tileZoom);
        int tileX = (int) Math.floor(tilePositionX);
        int tileY = (int) Math.floor(tilePositionY);
        return Optional.of(
                new WebMercatorTilePosition(
                        tileZoom, tileX, tileY, tilePositionX - tileX, tilePositionY - tileY));
    }

    boolean containsBlock(int blockX, int blockZ) {
        return blockX >= -halfSpan && blockX < halfSpan && blockZ >= -halfSpan && blockZ < halfSpan;
    }

    /** Latitude and longitude in degrees. */
    public record GeoCoordinates(double latitude, double longitude) {}

    /** Horizontal Minecraft coordinates in blocks. */
    public record BlockCoordinates(int x, int z) {}

    /** Geographic bounding edges in degrees, without antimeridian wrapping. */
    public record GeoBounds(
            double westLongitude,
            double southLatitude,
            double eastLongitude,
            double northLatitude) {}

    /**
     * Standard XYZ tile address; tile Y increases southward. Offsets u and v are in [0, 1). For an
     * image dimension n, the corresponding pixel is floor(offset * n).
     */
    public record WebMercatorTilePosition(int zoom, int tileX, int tileY, double u, double v) {}
}
