"""Opt-in measurements of retained terrain; no downloads or block changes.

Thresholds select investigation leads, not universally invalid terrain. Shoreline
classification requires a versioned land reference and explicit complete coverage.
"""

from bisect import bisect_right
from collections import Counter, defaultdict
import base64
import hashlib
import html
import json
import math
from pathlib import Path
import struct
import zlib
from typing import TypeGuard

EARTH_RADIUS_METERS = 6_371_008.8
MAX_REFERENCE_BYTES = 32 * 1024 * 1024
MAX_REFERENCE_VERTICES = 200_000
MAX_COLUMNS = 512 * 512
LIMITS = [
    "Thresholds identify measured leads; legitimate cliffs and sea-level land exist.",
    "Mapped sea-level plateaus are not evidence of exact-zero raw elevation.",
    "Structure footprints are conservatively excluded, not classified block by block.",
    "A reference shoreline is supporting geography, not pixel-perfect ground truth.",
    "Source-reference sampling and generated-block extraction have different observation clocks.",
    "Reference polygons must be valid land topology; holes are not counted as offshore ocean.",
    "Columns within the uncertainty distance of the antimeridian remain uncertain; this local analysis does not wrap shoreline geometry.",
]


def _number(value) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def block_to_geo(x, z, zoom):
    """Production Web Mercator: integer block point with no half-pixel shift."""
    span = 256 * 2**zoom
    return x / span * 360, math.degrees(math.atan(math.sinh(-2 * math.pi * z / span)))


def _profile(bundle):
    return bundle["manifest"].get("world", {}).get("earth_profile", {})


def _known_ground(column):
    return _number(column.get("groundY")) and not column.get("unknownGround", False)


def _structure_mask(bundle):
    cols, bounds = bundle["columns"], bundle["bounds"]
    mask = [False] * len(cols)
    path = Path(bundle["root"]) / "data/structures.json"
    if not path.is_file():
        return mask, {
            "status": "unavailable",
            "explanation": "Structure records were not retained; no footprint exclusion could be made.",
        }
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(document.get("starts"), list):
        raise ValueError("Structure records must contain a starts array")
    relevant = []
    for start in document["starts"]:
        b = start.get("bounds")
        if not isinstance(b, dict) or not all(
            isinstance(b.get(k), int) and not isinstance(b.get(k), bool)
            for k in ("minX", "minZ", "maxXInclusive", "maxZInclusive")
        ):
            raise ValueError("Structure start has missing or invalid horizontal bounds")
        x0, x1 = (
            max(bounds["minX"], b["minX"]),
            min(bounds["maxXExclusive"], b["maxXInclusive"] + 1),
        )
        z0, z1 = (
            max(bounds["minZ"], b["minZ"]),
            min(bounds["maxZExclusive"], b["maxZInclusive"] + 1),
        )
        if x0 >= x1 or z0 >= z1:
            continue
        relevant.append({"id": start.get("id"), "bounds": b})
        for z in range(z0, z1):
            for x in range(x0, x1):
                mask[(z - bounds["minZ"]) * bundle["width"] + x - bounds["minX"]] = True
    return mask, {
        "status": "measured",
        "explanation": "All retained structure-start X/Z footprints are conservatively excluded, including underground starts; this may hide some genuine terrain.",
        "startsIntersectingBounds": relevant,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def _runs(values):
    start = None
    for i, hit in enumerate([*values, False]):
        if hit and start is None:
            start = i
        elif not hit and start is not None:
            yield start, i - start
            start = None


def _step_analysis(bundle, mask, min_step, min_run):
    b, cols, width, depth = (
        bundle["bounds"],
        bundle["columns"],
        bundle["width"],
        bundle["depth"],
    )
    histogram, leads = Counter(), []
    zoom = (
        bundle["manifest"].get("region", {}).get("zoom", _profile(bundle).get("zoom"))
    )
    half_span = (
        128 * 2**zoom
        if isinstance(zoom, int) and not isinstance(zoom, bool) and 0 <= zoom <= 30
        else None
    )
    hits, measured = 0, 0
    for axis, lines, length in (("x", width - 1, depth), ("z", depth - 1, width)):
        for line in range(lines):
            selected, deltas = [], []
            for along in range(length):
                i = along * width + line if axis == "x" else line * width + along
                j = i + (1 if axis == "x" else width)
                eligible = (
                    not mask[i]
                    and not mask[j]
                    and _known_ground(cols[i])
                    and _known_ground(cols[j])
                )
                step = (
                    abs(cols[i]["groundY"] - cols[j]["groundY"]) if eligible else None
                )
                if step is not None:
                    measured += 1
                    histogram[step] += 1
                    hits += step >= min_step
                selected.append(step is not None and step >= min_step)
                deltas.append(step)
            for start, count in _runs(selected):
                if count < min_run:
                    continue
                boundary = b["minX" if axis == "x" else "minZ"] + line + 1
                run_start = b["minZ" if axis == "x" else "minX"] + start
                leads.append(
                    {
                        "axis": axis,
                        "boundary": boundary,
                        "runStart": run_start,
                        "runEndExclusive": run_start + count,
                        "lengthBlocks": count,
                        "maximumStep": max(deltas[start : start + count]),
                        "minimumStep": min(deltas[start : start + count]),
                        "chunkAligned": boundary % 16 == 0,
                        "terrainTileAligned": (boundary + half_span) % 256 == 0
                        if half_span is not None
                        else None,
                    }
                )
    leads.sort(
        key=lambda a: (
            -a["lengthBlocks"],
            -a["maximumStep"],
            a["axis"],
            a["boundary"],
            a["runStart"],
        )
    )
    return histogram, leads, measured, hits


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


def _transect(bundle, leads):
    width, depth, b = bundle["width"], bundle["depth"], bundle["bounds"]
    if leads:
        lead = leads[0]
        axis, fixed = (
            lead["axis"],
            (lead["runStart"] + lead["runEndExclusive"] - 1) // 2,
        )
    else:
        axis, fixed = "x", b["minZ"] + depth // 2
    indices = (
        [(fixed - b["minZ"]) * width + i for i in range(width)]
        if axis == "x"
        else [i * width + fixed - b["minX"] for i in range(depth)]
    )
    samples = []
    for i in indices:
        c = bundle["columns"][i]
        source = bundle["sources"][i] if bundle.get("sources") else {}
        samples.append(
            {
                "x": c["x"],
                "z": c["z"],
                "groundY": c.get("groundY") if _known_ground(c) else None,
                "waterTopY": c.get("waterTopY"),
                "iceY": c.get("iceY"),
                "terrainY": source.get("terrainY"),
                "effectiveSolidTopY": source.get("effectiveSolidTopY"),
                "biomeId": c.get("biomeId"),
                "surfaceWater": c.get("surfaceWater"),
            }
        )
    return {
        "axis": axis,
        "fixedCoordinate": fixed,
        "selection": "Perpendicular through longest measured discontinuity"
        if leads
        else "Region-centre context; no qualifying discontinuity",
        "samples": samples,
    }


def analyze_geography(
    bundle, *, shoreline=None, shoreline_buffer_meters=1000.0, min_step=4, min_run=32
):
    """Return bounded measurements. Null metrics explicitly mean unavailable."""
    if (
        not isinstance(min_step, int)
        or isinstance(min_step, bool)
        or min_step < 1
        or not isinstance(min_run, int)
        or isinstance(min_run, bool)
        or min_run < 1
    ):
        raise ValueError("Geography min_step and min_run must be positive integers")
    if not _number(shoreline_buffer_meters) or shoreline_buffer_meters < 0:
        raise ValueError("Shoreline buffer must be finite and nonnegative")
    cols = bundle["columns"]
    if (
        not cols
        or len(cols) > MAX_COLUMNS
        or len(cols) != bundle["width"] * bundle["depth"]
        or not 1 <= bundle["width"] <= 512
        or not 1 <= bundle["depth"] <= 512
    ):
        raise ValueError(
            "Geography requires a complete bounded region of at most 512x512 columns"
        )
    if (
        bundle["bounds"]["maxXExclusive"] - bundle["bounds"]["minX"] != bundle["width"]
        or bundle["bounds"]["maxZExclusive"] - bundle["bounds"]["minZ"]
        != bundle["depth"]
    ):
        raise ValueError("Geography bounds do not match column dimensions")
    for i, column in enumerate(cols):
        if (column["x"], column["z"]) != (
            bundle["bounds"]["minX"] + i % bundle["width"],
            bundle["bounds"]["minZ"] + i // bundle["width"],
        ):
            raise ValueError(
                "Geography columns do not match the north-up coordinate sequence"
            )
    if bundle.get("sources") is not None and len(bundle["sources"]) != len(cols):
        raise ValueError("Geography source references must cover every scored column")
    mask, structure = _structure_mask(bundle)
    histogram, leads, measured, hits = _step_analysis(bundle, mask, min_step, min_run)
    sea, sources = _profile(bundle).get("seaLevel"), bundle.get("sources")
    plateaus = (
        None
        if not _number(sea) or sources is None
        else [
            i
            for i, c in enumerate(cols)
            if not mask[i]
            and _known_ground(c)
            and sources[i].get("effectiveSolidTopY") == sea - 1
        ]
    )
    classes, shore = (
        (
            None,
            {
                "status": "not-enabled",
                "explanation": "No shoreline supplied; offshore classification is not attempted.",
            },
        )
        if shoreline is None
        else _shore_classes(bundle, shoreline, shoreline_buffer_meters)
    )
    offshore = (
        None
        if classes is None
        else [
            i
            for i, kind in enumerate(classes)
            if kind == "offshore" and not mask[i] and _known_ground(cols[i])
        ]
    )
    dry = (
        None
        if offshore is None
        else [
            i
            for i in offshore
            if cols[i].get("waterTopY") is None
            and cols[i].get("iceY") is None
            and cols[i].get("surfaceWater") == "dry-ground"
        ]
    )
    metrics = {
        "scoredColumns": len(cols),
        "unknownGroundColumns": sum(not _known_ground(c) for c in cols),
        "structureMaskedColumns": sum(mask),
        "unmaskedGroundColumns": sum(
            not mask[i] and _known_ground(c) for i, c in enumerate(cols)
        ),
        "measuredGroundPairs": measured,
        "groundStepAtLeastThresholdPairs": hits,
        "maximumGroundStep": max(histogram) if histogram else None,
        "longDiscontinuityRuns": len(leads),
        "longestDiscontinuityBlocks": max(
            (a["lengthBlocks"] for a in leads), default=0
        ),
        "mappedSeaLevelPlateauColumns": len(plateaus) if plateaus is not None else None,
        "mappedSeaLevelPlateauDryColumns": sum(
            cols[i].get("surfaceWater") == "dry-ground"
            and cols[i].get("waterTopY") is None
            and cols[i].get("iceY") is None
            for i in plateaus
        )
        if plateaus is not None
        else None,
        "referenceOffshoreColumns": len(offshore) if offshore is not None else None,
        "dryOffshoreColumns": len(dry) if dry is not None else None,
        "dryOffshoreFraction": len(dry) / len(offshore)
        if offshore and dry is not None
        else None,
        "uncertainReferenceColumns": classes.count("uncertain")
        if classes is not None
        else None,
    }
    summary = f"Measured {measured:,} unmasked neighbouring ground pairs; {len(leads):,} straight runs meet the selected {min_step}-block step / {min_run}-block length thresholds."
    if dry is not None:
        assert offshore is not None
        summary += f" {len(dry):,} of {len(offshore):,} known, unmasked offshore columns are dry ground according to the supplied reference."
    return {
        "schemaVersion": 1,
        "status": "measured",
        "summary": summary,
        "parameters": {
            "minStep": min_step,
            "minRun": min_run,
            "shorelineBufferMeters": shoreline_buffer_meters,
        },
        "metrics": metrics,
        "groundStepHistogram": {str(k): v for k, v in sorted(histogram.items())},
        "discontinuities": leads[:32],
        "discontinuityListTruncated": len(leads) > 32,
        "structureExclusion": structure,
        "seaLevelPlateau": {
            "status": "measured" if plateaus is not None else "unavailable",
            "explanation": "Supporting effective-solid-top source references at seaLevel-1, excluding unknown ground and structure footprints. Not a raw-zero classification."
            if plateaus is not None
            else "Known sea level and supporting source references are required; raw zero is never inferred from final ground.",
        },
        "shoreline": shore,
        "shorelineClasses": classes,
        "dryOffshoreExamples": [
            {
                "x": cols[i]["x"],
                "z": cols[i]["z"],
                "groundY": cols[i]["groundY"],
                "biomeId": cols[i].get("biomeId"),
            }
            for i in (dry or [])[:8]
        ],
        "transect": _transect(bundle, leads),
        "limits": LIMITS,
    }


def _png(colors, width, depth):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    rows = b"".join(
        b"\0"
        + bytes(
            channel
            for color in colors[y * width : (y + 1) * width]
            for channel in color
        )
        for y in range(depth)
    )
    data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, depth, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def geography_svg(bundle, analysis):
    """Self-contained derived maps and transect; not a game screenshot."""
    cols, width, depth = bundle["columns"], bundle["width"], bundle["depth"]
    valid = [c["groundY"] for c in cols if _known_ground(c)]
    low, high = (min(valid), max(valid)) if valid else (0, 1)
    ground = []
    for c in cols:
        value = (
            round(40 + 200 * (c["groundY"] - low) / max(1, high - low))
            if _known_ground(c)
            else None
        )
        ground.append((value, value, value) if value is not None else (230, 40, 180))
    water = [
        (40, 105, 215)
        if c.get("waterTopY") is not None
        else (160, 225, 250)
        if c.get("iceY") is not None
        else (95, 155, 100)
        if _known_ground(c)
        else (230, 40, 180)
        for c in cols
    ]
    palette = {
        "offshore": (40, 105, 215),
        "land": (180, 160, 120),
        "reference-water-hole": (160, 225, 250),
        "uncertain": (235, 180, 45),
        "outside-coverage": (110, 110, 110),
    }
    reference = [
        palette.get(kind, (110, 110, 110))
        if isinstance(kind, str)
        else (110, 110, 110)
        for kind in analysis.get("shorelineClasses") or [None] * len(cols)
    ]

    def escape(value):
        return html.escape(str(value), quote=True)

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="840" viewBox="0 0 1120 840" role="img" aria-labelledby="title desc">',
        '<title id="title">Geographic terrain measurements</title>',
        '<desc id="desc">Derived ground, water and reference maps with a coordinate-linked transect. Thresholds identify leads, not terrain correctness.</desc>',
        '<rect width="1120" height="840" fill="#16211d"/>',
        '<g fill="#f0f3ef" font-family="system-ui,sans-serif">',
        '<text x="24" y="30" font-size="21">Geographic terrain measurements · derived evidence</text>',
        f'<text x="24" y="54" font-size="13">North ↑ · East → · run {escape(bundle["manifest"].get("runId", "unknown"))} · one source pixel per block</text>',
    ]
    b = bundle["bounds"]
    parts.append(
        f'<text x="24" y="75" font-size="13">X [{b["minX"]}, {b["maxXExclusive"]}) · Z [{b["minZ"]}, {b["maxZExclusive"]}) · ground Y {low}…{high}</text>'
    )
    for index, (title, colors) in enumerate(
        (
            ("Accepted ground height", ground),
            ("Selected water / ice / ground", water),
            ("Independent land reference", reference),
        )
    ):
        left, top, size = 24 + index * 367, 115, 340
        parts.append(
            f'<text x="{left}" y="103" font-size="15">{title}</text><image x="{left}" y="{top}" width="{size}" height="{size}" preserveAspectRatio="none" style="image-rendering:pixelated" href="{_png(colors, width, depth)}"/>'
        )
        for lead in analysis["discontinuities"][:8]:
            if lead["axis"] == "x":
                x1 = x2 = left + (lead["boundary"] - b["minX"]) / width * size
                y1, y2 = (
                    top + (lead["runStart"] - b["minZ"]) / depth * size,
                    top + (lead["runEndExclusive"] - b["minZ"]) / depth * size,
                )
            else:
                y1 = y2 = top + (lead["boundary"] - b["minZ"]) / depth * size
                x1, x2 = (
                    left + (lead["runStart"] - b["minX"]) / width * size,
                    left + (lead["runEndExclusive"] - b["minX"]) / width * size,
                )
            parts.append(
                f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="#ff765c" stroke-width="2"/>'
            )
        axis, fixed = (
            analysis["transect"]["axis"],
            analysis["transect"]["fixedCoordinate"],
        )
        if axis == "x":
            x1, x2 = left, left + size
            y1 = y2 = top + (fixed - b["minZ"] + 0.5) / depth * size
        else:
            y1, y2 = top, top + size
            x1 = x2 = left + (fixed - b["minX"] + 0.5) / width * size
        parts.append(
            f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="white" stroke-width="1" stroke-dasharray="4 4"/>'
        )
    parts.append(
        '<text x="24" y="478" font-size="12">Water blue · ice cyan · ground green · unknown magenta. Reference land tan · offshore blue · holes cyan · uncertainty yellow · unavailable grey.</text>'
    )
    parts.append(
        f'<text x="24" y="497" font-size="12">Shoreline: {escape(analysis["shoreline"]["status"])}. Structure masking: {escape(analysis["structureExclusion"]["status"])}. White dashed line: measured transect.</text>'
    )
    section, samples = analysis["transect"], analysis["transect"]["samples"]
    keys = (
        ("groundY", "#f3f3ef"),
        ("effectiveSolidTopY", "#f9ad53"),
        ("waterTopY", "#55b8ff"),
    )
    ys = [s[key] for s in samples for key, _ in keys if _number(s.get(key))]
    bottom, ceiling = min(ys, default=0) - 1, max(ys, default=1) + 1
    parts.append(
        f'<text x="24" y="533" font-size="16">{escape(section["selection"])} · {section["axis"].upper()} section, fixed {"Z" if section["axis"] == "x" else "X"}={section["fixedCoordinate"]}</text>'
    )
    parts.append('<path d="M55 560 V740 H1080" fill="none" stroke="#83978d"/>')
    for key, color in keys:
        path, active = [], False
        for i, sample in enumerate(samples):
            value = sample.get(key)
            if not _number(value):
                active = False
                continue
            x, y = (
                55 + i / max(1, len(samples) - 1) * 1025,
                740 - (value - bottom) / (ceiling - bottom) * 180,
            )
            path.append(f"{'L' if active else 'M'}{x:.2f},{y:.2f}")
            active = True
        parts.append(
            f'<path d="{" ".join(path)}" fill="none" stroke="{color}" stroke-width="2"/>'
        )
    first, last = samples[0][section["axis"]], samples[-1][section["axis"]]
    parts.append(
        f'<text x="10" y="565" font-size="12">{ceiling}</text><text x="10" y="740" font-size="12">{bottom}</text><text x="55" y="762" font-size="12">{first}</text><text x="1030" y="762" font-size="12">{last}</text><text x="24" y="790" font-size="13">White: generated ground · orange: supporting effective solid top · blue: selected water top. Gaps mean unavailable measurements.</text><text x="24" y="816" font-size="12">Red segments meet user thresholds. Exact geometry and numeric transect remain in the finding JSON. No blocks were edited.</text></g></svg>'
    )
    return "".join(parts)
