package com.github.intplex.earth;

import com.github.intplex.earth.EarthProjection.GeoBounds;
import com.github.intplex.earth.EarthProjection.WebMercatorTilePosition;

import java.util.Objects;
import java.util.Optional;
import java.util.OptionalDouble;

/**
 * Pure geographic calculations, usable without a generator or tile services. Distances and areas
 * use the Web Mercator sphere, not ellipsoidal surveying, terrain slope distances, or Minecraft's
 * separately configured vertical scale.
 */
public final class EarthGeometry {
    public static final double EARTH_RADIUS_METERS = 6_378_137.0;
    public static final double EQUATORIAL_CIRCUMFERENCE_METERS =
            2.0 * Math.PI * EARTH_RADIUS_METERS;
    public static final double MAX_MERCATOR_LATITUDE = 85.0511287798066;

    private EarthGeometry() {}

    /**
     * Direct geographic-to-XYZ projection, without quantizing to Minecraft blocks. Coordinates must
     * be finite and within the Mercator latitude extent and [-180, 180] longitude. Invalid
     * coordinates return empty; zoom outside 0..30 throws IllegalArgumentException. The global
     * east/south endpoints select the last tile with the corresponding offset just below 1.
     */
    public static Optional<WebMercatorTilePosition> geoToTile(
            double latitude, double longitude, int tileZoom) {
        return geoToTile(latitude, longitude, tileZoom, 0);
    }

    static Optional<WebMercatorTilePosition> geoToTile(
            double latitude, double longitude, int tileZoom, int originGridSize) {
        validateTileZoom(tileZoom);
        if (!validCoordinates(latitude, longitude, MAX_MERCATOR_LATITUDE)) {
            return Optional.empty();
        }
        double normalizedX = normalizedLongitude(longitude);
        double normalizedY = normalizedLatitude(latitude);
        if (originGridSize > 0) {
            normalizedX = restoreLongitudeBoundary(normalizedX, longitude, originGridSize);
            normalizedY = restoreLatitudeBoundary(normalizedY, latitude, originGridSize);
        }
        long tileCount = 1L << tileZoom;
        // Preserve exact geographic edges returned by tileBounds. Inverse
        // Mercator rounding must not send a northern edge into the prior row.
        normalizedX = restoreLongitudeBoundary(normalizedX, longitude, tileCount);
        normalizedY = restoreLatitudeBoundary(normalizedY, latitude, tileCount);
        int tileX = longitudeTileIndex(normalizedX, longitude, tileZoom);
        int tileY = latitudeTileIndex(normalizedY, latitude, tileZoom);
        return Optional.of(
                new WebMercatorTilePosition(
                        tileZoom,
                        tileX,
                        tileY,
                        tileOffset(
                                normalizedX,
                                tileZoom,
                                tileX,
                                longitude == longitudeAtNormalizedX(tileX / (double) tileCount)),
                        tileOffset(
                                normalizedY,
                                tileZoom,
                                tileY,
                                latitude == latitudeAtNormalizedY(tileY / (double) tileCount))));
    }

    /**
     * Exact geographic edges of a standard XYZ tile. East and south edges belong to the adjacent
     * tile, except at the global extent. Addresses outside the selected zoom's grid, or zoom
     * outside 0..30, throw IllegalArgumentException.
     */
    public static GeoBounds tileBounds(int tileZoom, int tileX, int tileY) {
        validateTileZoom(tileZoom);
        long tileCount = 1L << tileZoom;
        if (tileX < 0 || tileY < 0 || tileX >= tileCount || tileY >= tileCount) {
            throw new IllegalArgumentException("Tile address outside the selected zoom's grid");
        }
        return new GeoBounds(
                longitudeAtNormalizedX(tileX / (double) tileCount),
                latitudeAtNormalizedY((tileY + 1L) / (double) tileCount),
                longitudeAtNormalizedX((tileX + 1L) / (double) tileCount),
                latitudeAtNormalizedY(tileY / (double) tileCount));
    }

    /**
     * Compact XYZ coverage of a nonempty, nonwrapping Mercator rectangle. West and north edges are
     * included; exact east/south tile edges are excluded. No tiles are allocated or fetched.
     * Invalid or zero-area bounds return empty; invalid zoom throws. Consumers choose their own
     * budget using tileCount().
     */
    public static Optional<TileRange> tileRange(GeoBounds bounds, int tileZoom) {
        validateTileZoom(tileZoom);
        Objects.requireNonNull(bounds, "bounds");
        if (!validCoordinates(bounds.northLatitude(), bounds.westLongitude(), MAX_MERCATOR_LATITUDE)
                || !validCoordinates(
                        bounds.southLatitude(), bounds.eastLongitude(), MAX_MERCATOR_LATITUDE)
                || bounds.westLongitude() >= bounds.eastLongitude()
                || bounds.southLatitude() >= bounds.northLatitude()) {
            return Optional.empty();
        }
        var northWest =
                geoToTile(bounds.northLatitude(), bounds.westLongitude(), tileZoom).orElseThrow();
        var southEast =
                geoToTile(bounds.southLatitude(), bounds.eastLongitude(), tileZoom).orElseThrow();
        int maxX = southEast.tileX() - (southEast.u() == 0.0 ? 1 : 0);
        int maxY = southEast.tileY() - (southEast.v() == 0.0 ? 1 : 0);
        return Optional.of(
                new TileRange(tileZoom, northWest.tileX(), northWest.tileY(), maxX, maxY));
    }

    /**
     * Local horizontal ground meters per dataset pixel at a geographic position. Longitude is
     * validated but does not affect scale. For rectangular images, supply the width or height to
     * measure that pixel axis. Invalid coordinates return empty; nonpositive image dimensions or
     * invalid zoom throw.
     */
    public static OptionalDouble metersPerPixel(
            double latitude, double longitude, int tileZoom, int tileSize) {
        validateTileZoom(tileZoom);
        if (tileSize <= 0) {
            throw new IllegalArgumentException("Tile image dimension must be positive");
        }
        if (!validCoordinates(latitude, longitude, MAX_MERCATOR_LATITUDE)) {
            return OptionalDouble.empty();
        }
        return OptionalDouble.of(
                Math.scalb(
                        EQUATORIAL_CIRCUMFERENCE_METERS
                                * Math.cos(Math.toRadians(latitude))
                                / tileSize,
                        -tileZoom));
    }

    /**
     * Measures a nonwrapping geographic rectangle on the Web Mercator sphere. Height follows a
     * meridian; width follows the parallel at the midpoint latitude. Area integrates the changing
     * width and is not width times height. Geographic latitudes up to +/-90 degrees and zero
     * extents are accepted. Invalid coordinates or reversed bounds return empty; null throws.
     */
    public static Optional<FootprintMetrics> measure(GeoBounds bounds) {
        Objects.requireNonNull(bounds, "bounds");
        if (!validCoordinates(bounds.southLatitude(), bounds.westLongitude(), 90.0)
                || !validCoordinates(bounds.northLatitude(), bounds.eastLongitude(), 90.0)
                || bounds.westLongitude() > bounds.eastLongitude()
                || bounds.southLatitude() > bounds.northLatitude()) {
            return Optional.empty();
        }
        double longitudeSpan = Math.toRadians(bounds.eastLongitude() - bounds.westLongitude());
        double latitudeSpan = Math.toRadians(bounds.northLatitude() - bounds.southLatitude());
        double cosine = cosineMidpointLatitude(bounds.southLatitude(), bounds.northLatitude());
        double sineDifference = 2.0 * cosine * Math.sin(latitudeSpan / 2.0);
        return Optional.of(
                new FootprintMetrics(
                        bounds,
                        EARTH_RADIUS_METERS * latitudeSpan,
                        EARTH_RADIUS_METERS * longitudeSpan * cosine,
                        EARTH_RADIUS_METERS
                                * EARTH_RADIUS_METERS
                                * longitudeSpan
                                * sineDifference));
    }

    /**
     * Shortest great-circle distance on the Web Mercator sphere, in meters. Full geographic
     * latitudes +/-90 degrees are accepted, including the poles. Invalid/non-finite coordinates
     * return empty. Longitude differences use the shortest path across the antimeridian; this
     * differs from rectangle width.
     */
    public static OptionalDouble distanceMeters(
            double startLatitude, double startLongitude, double endLatitude, double endLongitude) {
        if (!validCoordinates(startLatitude, startLongitude, 90.0)
                || !validCoordinates(endLatitude, endLongitude, 90.0)) {
            return OptionalDouble.empty();
        }
        double deltaLatitude = Math.toRadians(endLatitude - startLatitude);
        double deltaLongitude =
                Math.toRadians(Math.IEEEremainder(endLongitude - startLongitude, 360.0));
        double sinStart = Math.sin(Math.toRadians(startLatitude));
        double sinEnd = Math.sin(Math.toRadians(endLatitude));
        double cosStart = cosineLatitude(startLatitude);
        double cosEnd = cosineLatitude(endLatitude);
        double cosDeltaLongitude = Math.cos(deltaLongitude);
        double sinHalfLongitude = Math.sin(deltaLongitude / 2.0);
        double east = cosEnd * Math.sin(deltaLongitude);
        // Equivalent to cosStart*sinEnd - sinStart*cosEnd*cosDeltaLongitude,
        // while preserving very short meridian arcs without product subtraction.
        double north =
                Math.sin(deltaLatitude)
                        + 2.0 * sinStart * cosEnd * sinHalfLongitude * sinHalfLongitude;
        double dot = sinStart * sinEnd + cosStart * cosEnd * cosDeltaLongitude;
        // This spherical atan2 inverse retains the small cross component near
        // antipodes, where a haversine can round to 1 and lose decimetres.
        return OptionalDouble.of(EARTH_RADIUS_METERS * Math.atan2(Math.hypot(east, north), dot));
    }

    static double normalizedLongitude(double longitude) {
        return (longitude + 180.0) / 360.0;
    }

    private static double cosineLatitude(double latitude) {
        double absoluteLatitude = Math.abs(latitude);
        return absoluteLatitude > 45.0
                ? Math.sin(Math.toRadians(90.0 - absoluteLatitude))
                : Math.cos(Math.toRadians(latitude));
    }

    private static double cosineMidpointLatitude(double southLatitude, double northLatitude) {
        // Average distances from the nearer pole before converting to radians.
        // Averaging latitudes first can round a thin positive cap to the pole,
        // and cos(pi/2) does not give an exact zero for a degenerate polar edge.
        if (southLatitude >= 0.0) {
            return Math.sin(
                    Math.toRadians(((90.0 - northLatitude) + (90.0 - southLatitude)) / 2.0));
        }
        if (northLatitude <= 0.0) {
            return Math.sin(
                    Math.toRadians(((90.0 + northLatitude) + (90.0 + southLatitude)) / 2.0));
        }
        return Math.cos(Math.toRadians((northLatitude + southLatitude) / 2.0));
    }

    static double normalizedLatitude(double latitude) {
        double latitudeRadians = Math.toRadians(latitude);
        return (1.0
                        - Math.log(Math.tan(latitudeRadians) + 1.0 / Math.cos(latitudeRadians))
                                / Math.PI)
                / 2.0;
    }

    static double longitudeAtNormalizedX(double normalizedX) {
        return normalizedX * 360.0 - 180.0;
    }

    static double latitudeAtNormalizedY(double normalizedY) {
        return Math.toDegrees(Math.atan(Math.sinh(Math.PI * (1.0 - 2.0 * normalizedY))));
    }

    private static boolean validCoordinates(double latitude, double longitude, double maxLatitude) {
        return Double.isFinite(latitude)
                && Double.isFinite(longitude)
                && latitude >= -maxLatitude
                && latitude <= maxLatitude
                && longitude >= -180.0
                && longitude <= 180.0;
    }

    private static void validateTileZoom(int tileZoom) {
        if (tileZoom < 0 || tileZoom > 30) {
            throw new IllegalArgumentException("Tile zoom must be between 0 and 30");
        }
    }

    private static double restoreLongitudeBoundary(
            double normalizedX, double longitude, long gridSize) {
        double candidate = Math.round(normalizedX * gridSize) / (double) gridSize;
        return longitude == longitudeAtNormalizedX(candidate) ? candidate : normalizedX;
    }

    private static double restoreLatitudeBoundary(
            double normalizedY, double latitude, long gridSize) {
        double candidate = Math.round(normalizedY * gridSize) / (double) gridSize;
        return latitude == latitudeAtNormalizedY(candidate) ? candidate : normalizedY;
    }

    private static int tileIndex(double normalized, int tileZoom) {
        if (normalized >= 1.0) {
            return (int) ((1L << tileZoom) - 1);
        }
        return (int) Math.floor(Math.scalb(Math.max(0.0, normalized), tileZoom));
    }

    private static int longitudeTileIndex(double normalized, double longitude, int tileZoom) {
        int candidate = tileIndex(normalized, tileZoom);
        long count = 1L << tileZoom;
        if (candidate > 0 && longitude < longitudeAtNormalizedX(candidate / (double) count)) {
            return candidate - 1;
        }
        if (candidate < count - 1
                && longitude >= longitudeAtNormalizedX((candidate + 1L) / (double) count)) {
            return candidate + 1;
        }
        return candidate;
    }

    private static int latitudeTileIndex(double normalized, double latitude, int tileZoom) {
        int candidate = tileIndex(normalized, tileZoom);
        long count = 1L << tileZoom;
        if (candidate > 0 && latitude > latitudeAtNormalizedY(candidate / (double) count)) {
            return candidate - 1;
        }
        if (candidate < count - 1
                && latitude <= latitudeAtNormalizedY((candidate + 1L) / (double) count)) {
            return candidate + 1;
        }
        return candidate;
    }

    private static double tileOffset(
            double normalized, int tileZoom, int tileIndex, boolean atOrigin) {
        if (atOrigin) {
            return 0.0;
        }
        // Projection arithmetic can erase the side of an edge for adjacent
        // doubles. Only a coordinate equal to the canonical origin has offset 0;
        // all other points stay strictly inside their selected tile.
        return Math.max(
                Math.nextUp(0.0),
                Math.min(
                        Math.nextDown(1.0),
                        Math.scalb(Math.max(0.0, normalized), tileZoom) - tileIndex));
    }

    /** Horizontal spherical measurements; east-west width varies across latitude. */
    public record FootprintMetrics(
            GeoBounds bounds,
            double northSouthMeters,
            double eastWestMetersAtCenterLatitude,
            double areaSquareMeters) {}

    /** Inclusive tile-address bounds; a compact value even for very large regions. */
    public record TileRange(int zoom, int minTileX, int minTileY, int maxTileX, int maxTileY) {
        public long tileCount() {
            return ((long) maxTileX - minTileX + 1) * ((long) maxTileY - minTileY + 1);
        }
    }
}
