"""Plan bounded fresh-world surveys without launching Minecraft.

Large surveys are collections of independent, coordinate-aligned observations.
Sparse surveys retain their gaps; they never claim a complete generated world.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from pathlib import Path

from visualtest.runtime.backends import resolve_backend

MIN_ZOOM = 8
MAX_ZOOM = 12
MAX_MERCATOR_LATITUDE = 85.0511287798066
MAX_PLANNED_TILES = 4096
BOUND_KEYS = ("minX", "minZ", "maxXExclusive", "maxZExclusive")
SURVEY_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}\Z")


def _integer(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label} must be an integer in {minimum}..{maximum}")
    return value


def _number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def canonical_json(document):
    return json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)


def plan_document_digest(document):
    """Stable identity shared by runners, reports and resume checks."""
    return hashlib.sha256(
        canonical_json(
            {k: v for k, v in document.items() if k != "planDigest"}
        ).encode()
    ).hexdigest()


def _pretty_bytes(document):
    return (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")


def block_to_geo(x, z, zoom):
    span = 256 << zoom
    return x / span * 360, math.degrees(math.atan(math.sinh(-2 * math.pi * z / span)))


def _project(lon, lat, zoom):
    span = 256 << zoom
    x = lon / 360 * span
    z = -math.asinh(math.tan(math.radians(lat))) * span / (2 * math.pi)
    # Production restores exact inverse-projected cell edges before assigning
    # their ownership. Do the same without snapping merely nearby coordinates.
    ix, iz = round(x), round(z)
    if lon == ix / span * 360:
        x = float(ix)
    inverse = math.degrees(math.atan(math.sinh(-2 * math.pi * iz / span)))
    normalized_inverse = math.degrees(
        math.atan(math.sinh(math.pi * (1 - 2 * ((iz + span / 2) / span))))
    )
    if lat == inverse or lat == normalized_inverse:
        z = float(iz)
    return x, z


def _aligned_bounds(bounds, block_bounds, zoom):
    if (bounds is None) == (block_bounds is None):
        raise ValueError(
            "Supply exactly one geographic bounds or block_bounds rectangle"
        )
    half = (256 << zoom) // 2
    if bounds is not None:
        if (
            not isinstance(bounds, (list, tuple))
            or len(bounds) != 4
            or not all(map(_number, bounds))
        ):
            raise ValueError(
                "Geographic bounds must be [west,south,east,north] finite numbers"
            )
        west, south, east, north = bounds
        if (
            not -180 <= west < east <= 180
            or not -MAX_MERCATOR_LATITUDE <= south < north <= MAX_MERCATOR_LATITUDE
        ):
            raise ValueError(
                "Bounds must be nonwrapping, positive-area WGS84 coordinates within Mercator limits"
            )
        x0, z0 = _project(west, north, zoom)
        x1, z1 = _project(east, south, zoom)
        raw = dict(
            zip(
                BOUND_KEYS,
                (math.floor(x0), math.floor(z0), math.ceil(x1), math.ceil(z1)),
            )
        )
        raw = {key: max(-half, min(half, value)) for key, value in raw.items()}
    else:
        if not isinstance(block_bounds, dict) or set(block_bounds) != set(BOUND_KEYS):
            raise ValueError(
                "block_bounds requires exactly minX,minZ,maxXExclusive,maxZExclusive"
            )
        raw = dict(block_bounds)
        if any(type(value) is not int for value in raw.values()):
            raise ValueError("Block bounds must be integer coordinates")
        if any(not -half <= value <= half for value in raw.values()):
            raise ValueError(
                "Block bounds lie outside the selected Earth zoom's Mercator world"
            )
    if raw["minX"] >= raw["maxXExclusive"] or raw["minZ"] >= raw["maxZExclusive"]:
        raise ValueError("Survey bounds must have positive area")
    aligned = {
        "minX": raw["minX"] // 16 * 16,
        "minZ": raw["minZ"] // 16 * 16,
        "maxXExclusive": -(-raw["maxXExclusive"] // 16) * 16,
        "maxZExclusive": -(-raw["maxZExclusive"] // 16) * 16,
    }
    return raw, aligned


def _template(scenario):
    path = Path(scenario).expanduser().resolve(strict=True)
    source = path.read_bytes()
    try:
        document = json.loads(source.decode("utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("Scenario template must be a UTF-8 JSON object") from error
    if (
        not isinstance(document, dict)
        or type(document.get("schemaVersion")) is not int
        or document["schemaVersion"] != 1
    ):
        raise ValueError("Scenario template requires schemaVersion 1")
    settings = document.get("settings")
    if (
        not isinstance(settings, dict)
        or settings.get("worldPreset") != "terrarium_expanded:earth"
        or settings.get("base") != "server-earth"
        or "presetFile" in settings
    ):
        raise ValueError(
            "Survey templates require server-earth settings; bundled/presetFile templates cannot be relocated and overridden safely"
        )
    overrides = settings.get("presetOverrides")
    if (
        not isinstance(overrides, dict)
        or overrides.get("biome_integration") != "vanilla"
    ):
        raise ValueError("Survey templates require explicit biome_integration: vanilla")
    seed = document.get("seed")
    if (
        not isinstance(seed, str)
        or not re.fullmatch(r"-?\d+", seed)
        or not -(1 << 63) <= int(seed) < 1 << 63
    ):
        raise ValueError("Template seed must be a signed 64-bit decimal string")
    if document.get("expectedStartupFailure") is not None:
        raise ValueError(
            "Expected startup-failure cases cannot be terrain survey templates"
        )
    if document.get("rendererCalibration"):
        raise ValueError(
            "Survey templates must disable rendererCalibration; use a separate renderer control"
        )
    region = document.get("region")
    if not isinstance(region, dict):
        raise ValueError(
            "Scenario template requires a region with halo and generation order"
        )
    halo = _integer(region.get("haloChunks", 2), "haloChunks", 0, 8)
    order = region.get("requestOrder", "bounded-parallel")
    if order not in ("sequential", "reversed", "bounded-parallel"):
        raise ValueError("Template requestOrder is unsupported")
    concurrency = _integer(region.get("concurrency", 4), "concurrency", 1, 8)
    packs = document.get("additionalDatapacks")
    if not isinstance(packs, list) or len(packs) > 8:
        raise ValueError(
            "Scenario template needs an additionalDatapacks array of at most eight packs"
        )
    for pack in packs:
        if (
            not isinstance(pack, dict)
            or not isinstance(pack.get("path"), str)
            or not pack["path"]
        ):
            raise ValueError("Additional datapacks require a nonempty path")
        pack["path"] = str((path.parent / pack["path"]).resolve(strict=True))
    if (
        not isinstance(document.get("expectations"), list)
        or not document["expectations"]
    ):
        raise ValueError("Scenario template requires explicit expectations")
    if not isinstance(document.get("serverProperties"), dict) or not isinstance(
        document.get("data"), dict
    ):
        raise ValueError("Scenario template requires serverProperties and data objects")
    document.pop("$schema", None)
    return (
        document,
        {"path": str(path), "sha256": hashlib.sha256(source).hexdigest()},
        halo,
        order,
        concurrency,
    )


def _indices(size, selected):
    if selected > size:
        raise ValueError("Sample grid cannot exceed the full tile grid on either axis")
    if selected == 1:
        return [(size - 1) // 2]
    return [
        (2 * i * (size - 1) + selected - 1) // (2 * (selected - 1))
        for i in range(selected)
    ]


def plan_survey(
    output,
    *,
    scenario,
    bounds=None,
    block_bounds=None,
    zoom=8,
    tile_blocks=512,
    sample_grid=None,
    survey_id="terrain-survey",
    evidence_mode="maps",
    captures=False,
    blocks_per_pixel=8,
    structures=None,
    backend="auto",
):
    """Write a new immutable plan and tiled scenarios, refusing existing output."""
    zoom = _integer(zoom, "zoom", MIN_ZOOM, MAX_ZOOM)
    if evidence_mode not in ("maps", "diagnostics"):
        raise ValueError("evidence_mode must be maps or diagnostics")
    if type(captures) is not bool or captures and evidence_mode == "maps":
        raise ValueError("Screenshots require diagnostic evidence mode")
    resolved_backend = resolve_backend(backend, screenshots=captures)
    if structures is not None and type(structures) is not bool:
        raise ValueError("structures must be true, false or None to keep the template")
    if type(blocks_per_pixel) is not int or blocks_per_pixel not in (
        1,
        2,
        4,
        8,
        16,
        32,
        64,
    ):
        raise ValueError("blocks_per_pixel must be a power of two in 1..64")
    tile_blocks = _integer(tile_blocks, "tile_blocks", 16, 512)
    if tile_blocks % 16:
        raise ValueError("tile_blocks must be a multiple of 16")
    if not isinstance(survey_id, str) or not SURVEY_ID.fullmatch(survey_id):
        raise ValueError(
            "survey_id must contain 1..48 lowercase letters, digits or hyphens"
        )
    template, identity, halo, order, concurrency = _template(scenario)
    if structures is not None:
        template["serverProperties"]["generate-structures"] = structures
    structure_setting = template["serverProperties"].get("generate-structures")
    if type(structure_setting) is not bool:
        raise ValueError("Template generate-structures must be true or false")
    requested, aligned = _aligned_bounds(bounds, block_bounds, zoom)
    width, depth = (
        aligned["maxXExclusive"] - aligned["minX"],
        aligned["maxZExclusive"] - aligned["minZ"],
    )
    nx, nz = math.ceil(width / tile_blocks), math.ceil(depth / tile_blocks)
    sampling = None
    if sample_grid is None:
        if nx * nz > MAX_PLANNED_TILES:
            raise ValueError(
                f"Full coverage needs {nx * nz:,} tiles; limit is {MAX_PLANNED_TILES:,}. Use a sparse sample grid or smaller bounds."
            )
        xs, zs = range(nx), range(nz)
    else:
        if not isinstance(sample_grid, (list, tuple)) or len(sample_grid) != 2:
            raise ValueError("sample_grid must contain [columns,rows]")
        sx = _integer(sample_grid[0], "sample grid columns", 1, MAX_PLANNED_TILES)
        sz = _integer(sample_grid[1], "sample grid rows", 1, MAX_PLANNED_TILES)
        if sx * sz > MAX_PLANNED_TILES:
            raise ValueError(f"A survey may plan at most {MAX_PLANNED_TILES:,} tiles")
        xs, zs = _indices(nx, sx), _indices(nz, sz)
        sampling = {
            "columns": sx,
            "rows": sz,
            "selection": "Evenly spaced distinct cells of the full tile grid; one sample selects the centre cell.",
        }
    if (
        evidence_mode == "maps"
        and math.ceil(width / blocks_per_pixel) * math.ceil(depth / blocks_per_pixel)
        > 16_777_216
    ):
        raise ValueError(
            "Regional overview exceeds 16,777,216 pixels; increase blocks_per_pixel or reduce the region"
        )
    tiles, files = [], {}
    for iz in zs:
        for ix in xs:
            x0, z0 = (
                aligned["minX"] + ix * tile_blocks,
                aligned["minZ"] + iz * tile_blocks,
            )
            x1, z1 = (
                min(x0 + tile_blocks, aligned["maxXExclusive"]),
                min(z0 + tile_blocks, aligned["maxZExclusive"]),
            )
            tile_bounds = dict(zip(BOUND_KEYS, (x0, z0, x1, z1)))
            tile_id = f"tile-x{ix:04d}-z{iz:04d}"
            tile_scenario = copy.deepcopy(template)
            tile_scenario["id"] = f"{survey_id}-{tile_id}"
            patch = tile_scenario["settings"]["presetOverrides"]
            longitude, latitude = block_to_geo((x0 + x1) / 2, (z0 + z1) / 2, zoom)
            patch.update(zoom=zoom, spawn_latitude=latitude, spawn_longitude=longitude)
            tile_scenario["region"] = {
                "blockBounds": tile_bounds,
                "haloChunks": halo,
                "requestOrder": order,
            }
            if order == "bounded-parallel":
                tile_scenario["region"]["concurrency"] = concurrency
            tile_scenario["captures"] = (
                [
                    {
                        "id": "overview",
                        "anchor": "region-center",
                        # Four-chunk capture presentation has a nominal 64-block
                        # view distance. Keep the overview comfortably inside it.
                        "surfaceOffset": 32,
                        "yaw": 180,
                        "pitch": 90,
                        "width": 1280,
                        "height": 720,
                    }
                ]
                if captures
                else []
            )
            if evidence_mode == "maps":
                tile_scenario["expectations"] = []
            relative = f"scenarios/{tile_id}.json"
            encoded = _pretty_bytes(tile_scenario)
            files[relative] = encoded
            columns = (x1 - x0) * (z1 - z0)
            chunks = ((x1 - x0) // 16 + 2 * halo) * ((z1 - z0) // 16 + 2 * halo)
            tiles.append(
                {
                    "id": tile_id,
                    "scenarioPath": relative,
                    "scenarioSha256": hashlib.sha256(encoded).hexdigest(),
                    "scenarioId": tile_scenario["id"],
                    "bounds": tile_bounds,
                    "gridX": ix,
                    "gridZ": iz,
                    "scoredColumns": columns,
                    "requestedFullChunks": chunks,
                }
            )
    requested_columns = width * depth
    scored = sum(tile["scoredColumns"] for tile in tiles)
    document = {
        "schemaVersion": 1,
        "surveyId": survey_id,
        "evidenceMode": evidence_mode,
        "screenshots": captures,
        "requestedBackend": backend,
        "resolvedBackend": resolved_backend,
        "structures": structure_setting,
        "image": {
            "blocksPerPixel": blocks_per_pixel,
            "width": math.ceil(width / blocks_per_pixel),
            "height": math.ceil(depth / blocks_per_pixel),
            "reduction": "Nearest source column at each output cell centre, anchored to the full survey bounds; absent source samples remain transparent.",
        },
        "zoom": zoom,
        "mode": "full" if sample_grid is None else "sampled",
        "geographicBounds": list(bounds) if bounds is not None else None,
        "requestedBlockBounds": requested,
        "blockBounds": aligned,
        "template": identity,
        "tileBlocks": tile_blocks,
        "grid": {"columns": nx, "rows": nz},
        "sampling": sampling,
        "coverage": {
            "requestedColumns": requested_columns,
            "plannedScoredColumns": scored,
            "fraction": scored / requested_columns,
            "complete": scored == requested_columns,
        },
        "cost": {
            "tileCount": len(tiles),
            "fullCoverageTileCount": nx * nz,
            "scoredColumns": scored,
            "unobservedColumns": requested_columns - scored,
            "requestedFullChunksWithRepeatedHalos": sum(
                t["requestedFullChunks"] for t in tiles
            ),
            "interiorChunkObservations": scored // 256,
            "initialCaptures": len(tiles) if captures else 0,
        },
        "policies": [
            "Each tile is a fresh independent world with matched seed/settings; no continuous save or cross-world edge independence is claimed.",
            "Scored interiors are chunk-aligned, nonoverlapping and half open; halo requests repeat between worlds.",
            "Geographic selection is projected outward to whole block cells and aligned outward to chunks. Planned coverage is measured against this aligned rectangle.",
            "Sparse unsampled space remains unobserved. A planned tile is not a completed generation or a successful terrain check.",
            "Chunk cost counts declared runner FULL requests only; client views, startup searches and Minecraft dependencies can load additional chunks.",
            "Time, disk and memory costs require a measured pilot; column counts are not resource guarantees.",
            "Scenario-local additional datapacks are rewritten to absolute paths; retain those original inputs until execution archives them.",
        ],
        "tiles": tiles,
    }
    document["planDigest"] = plan_document_digest(document)
    target = Path(output).expanduser().absolute()
    target.mkdir(parents=True, exist_ok=False)
    (target / "scenarios").mkdir()
    for relative, encoded in files.items():
        with (target / relative).open("xb") as stream:
            stream.write(encoded)
    with (target / "plan.json").open("xb") as stream:
        stream.write(_pretty_bytes(document))
    return document
