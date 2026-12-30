"""Validate retained land polygons and classify buffered shoreline support."""

import hashlib
import json
import math
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path

from .model import (
    EARTH_RADIUS_METERS,
    MAX_REFERENCE_BYTES,
    MAX_REFERENCE_VERTICES,
    _number,
    _profile,
    block_to_geo,
)


def _reference(path):
    path = Path(path).resolve(strict=True)
    if path.stat().st_size > MAX_REFERENCE_BYTES:
        raise ValueError(
            "Shoreline reference exceeds 32 MiB; supply a documented local clipping"
        )
    data = path.read_bytes()
    doc = json.loads(data.decode("utf-8-sig"))
    meta = doc.get("visualtestReference")
    if doc.get("type") != "FeatureCollection" or not isinstance(meta, dict):
        raise ValueError(
            "Shoreline must be a GeoJSON FeatureCollection with visualtestReference metadata"
        )
    for key in ("name", "source", "version"):
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            raise ValueError(f"Shoreline visualtestReference.{key} is required")
    uncertainty, coverage = meta.get("uncertaintyMeters"), meta.get("coverageBounds")
    if not _number(uncertainty) or uncertainty < 0:
        raise ValueError("Shoreline uncertaintyMeters must be finite and nonnegative")
    if (
        not isinstance(coverage, list)
        or len(coverage) != 4
        or not all(_number(v) for v in coverage)
    ):
        raise ValueError("Shoreline coverageBounds must be [west,south,east,north]")
    west, south, east, north = coverage
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError(
            "Shoreline coverageBounds must be ordered WGS84 degrees; split antimeridian coverage"
        )
    if "crs" in doc:
        raise ValueError(
            "Shoreline uses GeoJSON WGS84 longitude/latitude; remove or convert a custom CRS"
        )
    polygons, count = [], 0
    features = doc.get("features")
    if not isinstance(features, list):
        raise ValueError("Shoreline features must be an array")
    for feature in features:
        geometry = feature.get("geometry") if isinstance(feature, dict) else None
        if not isinstance(geometry, dict) or geometry.get("type") not in (
            "Polygon",
            "MultiPolygon",
        ):
            raise ValueError(
                "Every shoreline feature must contain Polygon or MultiPolygon land geometry"
            )
        parts = (
            [geometry.get("coordinates")]
            if geometry["type"] == "Polygon"
            else geometry.get("coordinates")
        )
        if not isinstance(parts, list):
            raise ValueError("Land polygon coordinates must be an array")
        for polygon in parts:
            if not isinstance(polygon, list) or not polygon:
                raise ValueError("Land polygon must contain an exterior ring")
            for ring in polygon:
                if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                    raise ValueError(
                        "Land rings must be closed and contain at least four positions"
                    )
                for point in ring:
                    if (
                        not isinstance(point, list)
                        or len(point) < 2
                        or not all(_number(v) for v in point[:2])
                        or not (-180 <= point[0] <= 180 and -90 <= point[1] <= 90)
                    ):
                        raise ValueError(
                            "Land coordinates must be finite WGS84 longitude/latitude positions"
                        )
                if (
                    len({tuple(p[:2]) for p in ring}) < 3
                    or abs(
                        sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:]))
                    )
                    < 1e-15
                ):
                    raise ValueError("Land rings must enclose nonzero area")
                if any(abs(a[0] - c[0]) > 180 for a, c in zip(ring, ring[1:])):
                    raise ValueError(
                        "Split land rings at the antimeridian before analysis"
                    )
                count += len(ring)
                if count > MAX_REFERENCE_VERTICES:
                    raise ValueError(
                        "Shoreline has over 200000 vertices; supply a documented local clipping"
                    )
            polygons.append(polygon)
    return polygons, {
        **meta,
        "path": str(path),
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "vertices": count,
    }


def _crossings(ring, latitude):
    return sorted(
        a[0] + (latitude - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
        for a, b in zip(ring, ring[1:])
        if (a[1] > latitude) != (b[1] > latitude)
    )


def _membership(row_rings, longitude):
    """Polygon holes are water context, never automatically offshore ocean."""
    in_exterior = False
    for rings in row_rings:
        if bisect_right(rings[0], longitude) % 2:
            in_exterior = True
            if not any(bisect_right(hole, longitude) % 2 for hole in rings[1:]):
                return "land"
    return "reference-water-hole" if in_exterior else "offshore"


def _project(lon, lat, center_lon, center_lat):
    """Spherical azimuthal equidistant, only in a local distance window."""
    phi, phi0, delta = (
        math.radians(lat),
        math.radians(center_lat),
        math.radians(lon - center_lon),
    )
    cosine = min(
        1.0,
        max(
            -1.0,
            math.sin(phi0) * math.sin(phi)
            + math.cos(phi0) * math.cos(phi) * math.cos(delta),
        ),
    )
    c = math.acos(cosine)
    k = c / math.sin(c) if c > 1e-10 else 1.0
    return EARTH_RADIUS_METERS * k * math.cos(phi) * math.sin(
        delta
    ), EARTH_RADIUS_METERS * k * (
        math.cos(phi0) * math.sin(phi)
        - math.sin(phi0) * math.cos(phi) * math.cos(delta)
    )


def _segment_distance(x, y, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = (
        max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy)))
        if dx or dy
        else 0.0
    )
    return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)


def _shore_classes(bundle, path, buffer):
    polygons, reference = _reference(path)
    if buffer < reference["uncertaintyMeters"]:
        raise ValueError(
            "Shoreline buffer must be at least the reference uncertaintyMeters"
        )
    zoom = (
        bundle["manifest"].get("region", {}).get("zoom", _profile(bundle).get("zoom"))
    )
    if not isinstance(zoom, int) or isinstance(zoom, bool) or not 0 <= zoom <= 30:
        return None, {
            "status": "unavailable",
            "explanation": "A known Earth zoom is required to classify geographic coordinates.",
            "reference": reference,
        }
    b = bundle["bounds"]
    half_span = 128 * 2**zoom
    if not (
        -half_span <= b["minX"] < b["maxXExclusive"] <= half_span
        and -half_span <= b["minZ"] < b["maxZExclusive"] <= half_span
    ):
        return None, {
            "status": "unavailable",
            "explanation": "Scored bounds extend beyond the supported Earth projection; geographic classification is unavailable.",
            "reference": reference,
        }
    lon0, lat0 = block_to_geo(b["minX"], b["minZ"], zoom)
    lon1, lat1 = block_to_geo(b["maxXExclusive"] - 1, b["maxZExclusive"] - 1, zoom)
    center_lon, center_lat = (lon0 + lon1) / 2, (lat0 + lat1) / 2
    if not (-180 <= lon0 <= lon1 <= 180) or lon1 - lon0 > 10 or lat0 - lat1 > 10:
        return None, {
            "status": "unavailable",
            "explanation": "Shore classification requires a bounded scene spanning at most ten degrees per axis inside the Earth projection.",
            "reference": reference,
        }
    # Explicit guard covers ellipsoid/sphere and local projection differences.
    # GeoJSON segments are densified so chord approximations remain local.
    guard = max(20.0, buffer * 0.02)
    radius = buffer + guard
    if radius > 100_000:
        raise ValueError(
            "Shoreline buffer must fit the 100 km local measurement window"
        )
    lat_margin = radius / 110_000 + 0.1
    lon_margin = (
        radius
        / (110_000 * max(0.01, math.cos(math.radians(max(abs(lat0), abs(lat1))))))
        + 0.1
    )
    window = lon0 - lon_margin, lat1 - lat_margin, lon1 + lon_margin, lat0 + lat_margin
    cells, segments = defaultdict(list), []
    cell_size = max(radius, 100)
    for polygon in polygons:
        for ring in polygon:
            for a, c in zip(ring, ring[1:]):
                if (
                    max(a[0], c[0]) < window[0]
                    or min(a[0], c[0]) > window[2]
                    or max(a[1], c[1]) < window[1]
                    or min(a[1], c[1]) > window[3]
                ):
                    continue
                pieces = max(
                    1, math.ceil(max(abs(c[0] - a[0]), abs(c[1] - a[1])) / 0.05)
                )
                previous = a
                for i in range(1, pieces + 1):
                    current = (
                        a[0] + (c[0] - a[0]) * i / pieces,
                        a[1] + (c[1] - a[1]) * i / pieces,
                    )
                    if (
                        max(previous[0], current[0]) >= window[0]
                        and min(previous[0], current[0]) <= window[2]
                        and max(previous[1], current[1]) >= window[1]
                        and min(previous[1], current[1]) <= window[3]
                    ):
                        p, q = (
                            _project(previous[0], previous[1], center_lon, center_lat),
                            _project(current[0], current[1], center_lon, center_lat),
                        )
                        index = len(segments)
                        segments.append((p, q))
                        for ix in range(
                            math.floor((min(p[0], q[0]) - radius) / cell_size),
                            math.floor((max(p[0], q[0]) + radius) / cell_size) + 1,
                        ):
                            for iy in range(
                                math.floor((min(p[1], q[1]) - radius) / cell_size),
                                math.floor((max(p[1], q[1]) + radius) / cell_size) + 1,
                            ):
                                cells[ix, iy].append(index)
                    previous = current
    west, south, east, north = reference["coverageBounds"]
    classes, counts, row_cache = [], Counter(), {}
    for column in bundle["columns"]:
        lon, lat = block_to_geo(column["x"], column["z"], zoom)
        if column["z"] not in row_cache:
            row_cache[column["z"]] = [
                [_crossings(ring, lat) for ring in polygon] for polygon in polygons
            ]
        if not west <= lon <= east or not south <= lat <= north:
            kind = "outside-coverage"
        else:
            coverage_distances = []
            if west != -180 or east != 180:
                coverage_distances.extend(
                    (
                        (lon - west) * 110_000 * math.cos(math.radians(lat)),
                        (east - lon) * 110_000 * math.cos(math.radians(lat)),
                    )
                )
            if south != -90:
                coverage_distances.append((lat - south) * 110_000)
            if north != 90:
                coverage_distances.append((north - lat) * 110_000)
            x, y = _project(lon, lat, center_lon, center_lat)
            # A valid reference can split nearby land across +/-180 degrees.
            # The local segment window deliberately does not wrap longitudes,
            # so it cannot certify offshore distance beside that seam. Keep
            # those columns uncertain rather than treating omitted opposite-
            # side segments as evidence of open ocean. The conservative metres
            # per degree factor shares the reference-coverage edge policy.
            antimeridian_distance = (
                (180 - abs(lon)) * 110_000 * math.cos(math.radians(lat))
            )
            near = any(
                _segment_distance(x, y, *segments[i]) <= radius
                for i in cells.get(
                    (math.floor(x / cell_size), math.floor(y / cell_size)), ()
                )
            )
            if (
                near
                or antimeridian_distance <= radius
                or (coverage_distances and min(coverage_distances) <= radius)
            ):
                kind = "uncertain"
            else:
                kind = _membership(row_cache[column["z"]], lon)
        classes.append(kind)
        counts[kind] += 1
    return classes, {
        "status": "measured",
        "explanation": "Offshore means outside land exteriors, inside complete reference coverage and beyond the uncertainty buffer plus distance-model guard. Polygon holes are separate water context, not offshore ocean. Columns near the antimeridian remain uncertain because local shoreline distances do not wrap.",
        "reference": reference,
        "bufferMeters": buffer,
        "distanceModelGuardMeters": guard,
        "distanceModel": "Local spherical azimuthal equidistant; GeoJSON segments densified to <=0.05 degrees. Threshold classification, not exact coastline-distance estimates.",
        "coordinatePolicy": "Production Web Mercator integer block point; no half-pixel shift.",
        "classCounts": dict(counts),
    }
