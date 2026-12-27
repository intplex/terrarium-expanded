"""Bounded placed-vegetation evidence, derived maps and exact coordinate records."""

from __future__ import annotations

from copy import deepcopy
from html import escape
import json
import shutil
import zlib
from typing import Any

from preview import atomic_json
from preview_bundle import (
    REGISTRY_ID,
    _finite_tree,
    _reject_constant,
    _unique_object,
    block_bounds,
    digest,
    filesystem_path,
    integer,
    verify_reference,
)
from raster_png import rgba_png, write_new

POLICY_VERSION = "vegetation-v1"
PHASE = "server-post-tick-after-full-v1"
CATEGORIES = ("leaves", "woody", "flowers", "saplings", "aquatic-plants", "land-plants")
MAX_COLUMNS = 16_384
MAX_VOXELS = 4_194_304
MAX_COMPRESSED_BYTES = 64 * 1024 * 1024
MAX_DECODED_BYTES = 256 * 1024 * 1024
MAX_RESULT_BYTES = 32 * 1024 * 1024
COLORS = {
    "leaves": (38, 114, 45, 255),
    "woody": (132, 87, 49, 255),
    "flowers": (235, 92, 166, 255),
    "saplings": (144, 188, 70, 255),
    "aquatic-plants": (36, 161, 178, 255),
    "land-plants": (190, 179, 53, 255),
    "bare": (229, 217, 188, 255),
    "unknown": (153, 100, 170, 255),
}
CANOPY_STOPS = (
    (1, (232, 246, 196)),
    (8, (147, 204, 121)),
    (16, (61, 153, 93)),
    (32, (24, 105, 102)),
    (64, (28, 65, 116)),
    (128, (46, 33, 89)),
    (4096, (17, 13, 36)),
)


def preflight(bounds, min_y, max_y_exclusive) -> dict[str, Any]:
    bounds = block_bounds(bounds)
    lo = integer(min_y, "vegetation minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "vegetation maximum Y", lo + 1, 32768)
    count = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    voxels = count * (hi - lo)
    if (
        hi - lo > 4096
        or count > MAX_COLUMNS
        or voxels > MAX_VOXELS
        or any(
            bounds["max" + axis + "Exclusive"] - bounds["min" + axis] > 512
            for axis in ("X", "Z")
        )
    ):
        raise ValueError(
            "Vegetation scan exceeds its pre-generation column/voxel budget; select smaller --block-bounds"
        )
    return dict(
        blockBounds=bounds,
        minY=lo,
        maxYExclusive=hi,
        columnCount=count,
        voxelCount=voxels,
        limits=dict(
            maxColumns=MAX_COLUMNS,
            maxVoxels=MAX_VOXELS,
            maxCompressedBytes=MAX_COMPRESSED_BYTES,
            maxDecodedBytes=MAX_DECODED_BYTES,
        ),
    )


def _id(value, label):
    if (
        not isinstance(value, str)
        or not REGISTRY_ID.fullmatch(value)
        or len(value) > 256
    ):
        raise ValueError(f"Vegetation {label} requires a registry ID")
    return value


def _ids(value):
    if not isinstance(value, list) or len(value) > 65536:
        raise ValueError("Vegetation resolved IDs exceed their bounded policy")
    for item in value:
        _id(item, "policy entry")
    if value != sorted(set(value)):
        raise ValueError("Vegetation resolved IDs must be sorted and unique")
    return set(value)


def _policy(policy):
    if (
        not isinstance(policy, dict)
        or policy.get("minecraftVersion") != "1.21.11"
        or policy.get("precedence") != list(CATEGORIES)
    ):
        raise ValueError("Unsupported vegetation classification policy")
    resolved = policy.get("resolvedBlockIds")
    tags, explicit = policy.get("tagBlockIds"), policy.get("explicitBlockIds")
    if not isinstance(resolved, dict) or set(resolved) != set(CATEGORIES):
        raise ValueError("Vegetation policy requires all resolved category lists")
    if not isinstance(tags, dict) or set(tags) != {
        "minecraft:leaves",
        "minecraft:logs",
        "minecraft:flowers",
        "minecraft:saplings",
    }:
        raise ValueError(
            "Vegetation policy requires resolved leaf/log/flower/sapling tags"
        )
    if not isinstance(explicit, dict) or set(explicit) != {
        "aquatic-plants",
        "land-plants",
    }:
        raise ValueError("Vegetation policy requires versioned explicit plant lists")
    excluded = _ids(policy.get("excludedBlockIds"))
    expected = {
        name: _ids(tags[tag])
        for name, tag in zip(
            CATEGORIES[:4],
            (
                "minecraft:leaves",
                "minecraft:logs",
                "minecraft:flowers",
                "minecraft:saplings",
            ),
        )
    }
    expected.update({name: _ids(ids) for name, ids in explicit.items()})
    result = {name: _ids(ids) for name, ids in resolved.items()}
    if any(result[name] != expected[name] - excluded for name in CATEGORIES):
        raise ValueError(
            "Vegetation resolved categories differ from their published tags/lists"
        )
    return result, excluded


def decode_columns(document):
    """Validate complete scored coverage and every retained column invariant."""
    if (
        not isinstance(document, dict)
        or type(document.get("schemaVersion")) is not int
        or document.get("schemaVersion") != 1
        or document.get("kind") != "vegetation-columns-v1"
        or document.get("policyVersion") != POLICY_VERSION
        or document.get("phase") != PHASE
    ):
        raise ValueError("Unsupported vegetation column evidence")
    budget = preflight(
        document.get("blockBounds"), document.get("minY"), document.get("maxYExclusive")
    )
    if (
        integer(document.get("columnCount"), "vegetation column count", 1, MAX_COLUMNS)
        != budget["columnCount"]
    ):
        raise ValueError("Vegetation column count differs from its scored bounds")
    for field in ("tick", "gameTime"):
        integer(document.get(field), "vegetation " + field, 0, (1 << 63) - 1)
    resolved, excluded = _policy(document.get("policy"))
    columns = document.get("columns")
    if not isinstance(columns, list) or len(columns) != budget["columnCount"]:
        raise ValueError("Vegetation is missing scored columns")
    b, lo, hi = budget["blockBounds"], budget["minY"], budget["maxYExclusive"]
    width = b["maxXExclusive"] - b["minX"]
    for position, row in enumerate(columns):
        if not isinstance(row, dict):
            raise ValueError("Vegetation column must be an object")
        x, z = b["minX"] + position % width, b["minZ"] + position // width
        if (
            type(row.get("x")) is not int
            or type(row.get("z")) is not int
            or (row["x"], row["z"]) != (x, z)
        ):
            raise ValueError(
                "Vegetation rows must cover each scored pixel once in north-up row-major order"
            )
        _id(row.get("biomeId"), "biome")
        integer(row.get("sampleY"), "vegetation biome sample Y", lo, hi - 1)
        visible = row.get("visibleY")
        if visible is None:
            if row.get("visibleBlockId") is not None:
                raise ValueError("Vegetation absent visible height has a block ID")
        else:
            integer(visible, "vegetation visible Y", lo, hi - 1)
            _id(row.get("visibleBlockId"), "visible block")
        ground = row.get("groundY")
        if type(row.get("unknownGround")) is not bool or row["unknownGround"] != (
            ground is None
        ):
            raise ValueError("Vegetation ground availability differs")
        if ground is None:
            if row.get("groundBlockId") is not None or any(
                row.get(k) is not None
                for k in (
                    "categories",
                    "highestPlantCategory",
                    "highestPlantY",
                    "highestPlantBlockId",
                    "canopyHeight",
                    "waterloggedVoxels",
                    "unmatchedCover",
                )
            ):
                raise ValueError(
                    "Vegetation above-ground metrics must be unavailable for unknown ground"
                )
            continue
        integer(ground, "vegetation ground Y", lo, hi - 1)
        _id(row.get("groundBlockId"), "ground block")
        if visible is None or visible < ground:
            raise ValueError("Vegetation ground exceeds visible height")
        capacity = hi - ground - 1
        categories = row.get("categories")
        if not isinstance(categories, dict) or set(categories) != set(CATEGORIES):
            raise ValueError("Vegetation column requires every category")
        present = []
        for name in CATEGORIES:
            value = categories[name]
            if not isinstance(value, dict):
                raise ValueError("Vegetation category measurement must be an object")
            count = integer(
                value.get("voxelCount"), "vegetation category voxels", 0, capacity
            )
            integer(
                value.get("waterloggedVoxels"),
                "vegetation category waterlogging",
                0,
                count,
            )
            if not count:
                if (
                    value.get("highestY") is not None
                    or value.get("highestBlockId") is not None
                ):
                    raise ValueError("Vegetation empty category has a highest block")
                continue
            highest = integer(
                value.get("highestY"),
                "vegetation category highest Y",
                ground + 1,
                visible,
            )
            if (
                value.get("highestBlockId") not in resolved[name]
                or count > highest - ground
            ):
                raise ValueError(
                    "Vegetation category block ID or voxel count differs from its height/policy"
                )
            present.append((highest, name, value["highestBlockId"]))
        for y, name, identifier in present:
            for other_name, other in categories.items():
                if identifier in resolved[other_name] and (
                    other["highestY"] is None or other["highestY"] < y
                ):
                    raise ValueError(
                        "Vegetation category overlap is missing an observed tagged block"
                    )
                if other["highestY"] == y and other["highestBlockId"] != identifier:
                    raise ValueError(
                        "Vegetation highest blocks disagree at the same column Y"
                    )
        highest = (
            max(present, key=lambda item: (item[0], -CATEGORIES.index(item[1])))
            if present
            else (None, None, None)
        )
        if highest[0] is not None:
            integer(
                row.get("highestPlantY"),
                "vegetation highest plant Y",
                ground + 1,
                visible,
            )
        if (
            row.get("highestPlantY"),
            row.get("highestPlantCategory"),
            row.get("highestPlantBlockId"),
        ) != highest:
            raise ValueError(
                "Vegetation highest plant differs from category heights or precedence"
            )
        leaves = categories["leaves"]["highestY"]
        if leaves is not None:
            integer(row.get("canopyHeight"), "vegetation canopy height", 1, capacity)
        if row.get("canopyHeight") != (None if leaves is None else leaves - ground):
            raise ValueError(
                "Vegetation canopy height differs from leaf Y minus ground Y"
            )
        waterlogged = integer(
            row.get("waterloggedVoxels"),
            "vegetation unique waterlogged voxels",
            0,
            capacity,
        )
        if (
            not max(c["waterloggedVoxels"] for c in categories.values())
            <= waterlogged
            <= sum(c["waterloggedVoxels"] for c in categories.values())
        ):
            raise ValueError(
                "Vegetation unique waterlogged count differs from overlapping categories"
            )
        unmatched = row.get("unmatchedCover")
        if not isinstance(unmatched, dict) or len(unmatched) > 4096:
            raise ValueError("Vegetation unmatched cover exceeds its ID budget")
        for identifier, value in unmatched.items():
            _id(identifier, "unmatched cover")
            if (
                identifier in excluded
                or any(identifier in ids for ids in resolved.values())
                or not isinstance(value, dict)
            ):
                raise ValueError("Vegetation unmatched cover is classified or excluded")
            highest = integer(
                value.get("highestY"), "unmatched cover Y", ground + 1, visible
            )
            integer(
                value.get("voxelCount"), "unmatched cover voxels", 1, highest - ground
            )
        if (
            max(value["voxelCount"] for value in categories.values())
            + sum(value["voxelCount"] for value in unmatched.values())
            > capacity
        ):
            raise ValueError(
                "Vegetation classified and unmatched counts exceed observed above-ground capacity"
            )
    return document


def _load(path, expected_sha256=None):
    path = filesystem_path(path)
    if expected_sha256 is not None and digest(path) != expected_sha256:
        raise ValueError("Vegetation columns SHA-256 differs")
    if path.stat().st_size > MAX_COMPRESSED_BYTES:
        raise ValueError("Vegetation compressed columns exceed their byte budget")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    content = bytearray()
    with path.open("rb") as stream:
        while data := stream.read(1024 * 1024):
            content.extend(
                decoder.decompress(data, MAX_DECODED_BYTES - len(content) + 1)
            )
            if len(content) > MAX_DECODED_BYTES or decoder.unconsumed_tail:
                raise ValueError("Vegetation decoded columns exceed their byte budget")
            if decoder.unused_data:
                raise ValueError("Vegetation columns require exactly one gzip stream")
    if not decoder.eof:
        raise ValueError("Vegetation columns gzip stream is incomplete")
    document = json.loads(
        content, parse_constant=_reject_constant, object_pairs_hook=_unique_object
    )
    _finite_tree(document)
    return decode_columns(document), len(content)


def load_columns(path, *, expected_sha256=None):
    return _load(path, expected_sha256)[0]


def load_evidence(retained, evidence, request, receipt):
    if (
        not isinstance(evidence, dict)
        or type(evidence.get("schemaVersion")) is not int
        or evidence.get("schemaVersion") != 1
        or evidence.get("kind") != "vegetation-evidence"
        or evidence.get("policyVersion") != POLICY_VERSION
    ):
        raise ValueError("Unsupported vegetation capture evidence")
    budget = request["vegetation"]
    for key in ("blockBounds", "minY", "maxYExclusive", "columnCount"):
        if evidence.get(key) != budget[key]:
            raise ValueError(f"Vegetation capture differs from preflight: {key}")
    for key in ("phase", "tick", "gameTime"):
        if evidence.get(key) != receipt[key]:
            raise ValueError(f"Vegetation capture differs from common snapshot: {key}")
    reference = evidence.get("columns")
    if (
        not isinstance(reference, dict)
        or reference.get("path") != "verification/vegetation/columns.json.gz"
    ):
        raise ValueError("Vegetation evidence requires its exact retained columns")
    integer(
        reference.get("bytes"), "vegetation compressed bytes", 1, MAX_COMPRESSED_BYTES
    )
    integer(
        reference.get("decodedBytes"), "vegetation decoded bytes", 1, MAX_DECODED_BYTES
    )
    path = verify_reference(retained, reference)
    if filesystem_path(path).stat().st_size != reference["bytes"]:
        raise ValueError("Vegetation compressed length differs from capture receipt")
    document, size = _load(path, reference["sha256"])
    if size != reference["decodedBytes"]:
        raise ValueError("Vegetation decoded length differs from capture receipt")
    for key in (
        "blockBounds",
        "minY",
        "maxYExclusive",
        "columnCount",
        "phase",
        "tick",
        "gameTime",
        "policy",
    ):
        if document.get(key) != evidence.get(key):
            raise ValueError(
                f"Vegetation column header differs from capture metadata: {key}"
            )
    return document, path


def _counts(rows):
    known = [row for row in rows if row["groundY"] is not None]
    leafy = sum(row["categories"]["leaves"]["voxelCount"] > 0 for row in known)
    return dict(
        columns=len(rows),
        knownGroundColumns=len(known),
        unknownGroundColumns=len(rows) - len(known),
        plantedColumns=sum(row["highestPlantCategory"] is not None for row in known),
        bareGroundColumns=sum(row["highestPlantCategory"] is None for row in known),
        leafColumns=leafy,
        leafCover=None if not known else leafy / len(known),
        leafCoverNumerator=leafy,
        leafCoverDenominator=len(known),
        denominator="unique scored columns with known ground; unknown-ground columns excluded",
        waterloggedPlantVoxels=sum(row["waterloggedVoxels"] for row in known),
        categories={
            name: dict(
                columns=sum(row["categories"][name]["voxelCount"] > 0 for row in known),
                voxels=sum(row["categories"][name]["voxelCount"] for row in known),
                waterloggedVoxels=sum(
                    row["categories"][name]["waterloggedVoxels"] for row in known
                ),
                columnDenominator=len(known),
            )
            for name in CATEGORIES
        },
    )


def summarize(document):
    rows = document["columns"]
    biomes, unmatched = {}, {}
    for row in rows:
        biomes.setdefault(row["biomeId"], []).append(row)
        for identifier, value in (row["unmatchedCover"] or {}).items():
            totals = unmatched.setdefault(identifier, dict(columns=0, voxels=0))
            totals["columns"] += 1
            totals["voxels"] += value["voxelCount"]
    return dict(
        counts=_counts(rows),
        byBiome={biome: _counts(biomes[biome]) for biome in sorted(biomes)},
        unmatchedCover=unmatched,
    )


def canopy_color(height):
    for (lo, left), (hi, right) in zip(CANOPY_STOPS, CANOPY_STOPS[1:]):
        if height <= hi:
            ratio = max(0, (height - lo) / (hi - lo))
            return tuple(round(a + (b - a) * ratio) for a, b in zip(left, right)) + (
                255,
            )
    return CANOPY_STOPS[-1][1] + (255,)


def _reference(root, path):
    return dict(path=path.relative_to(root).as_posix(), sha256=digest(path))


def write_analysis(output, retained, probe_dir, evidence, request, receipt, result):
    """Pin raw rows, recompute counts, derive maps and publish inspect records."""
    document, source = load_evidence(retained, evidence, request, receipt)
    target = probe_dir / "columns.json.gz"
    with filesystem_path(target).open("xb") as stream, filesystem_path(source).open(
        "rb"
    ) as original:
        shutil.copyfileobj(original, stream)
    if digest(target) != evidence["columns"]["sha256"]:
        raise ValueError("Vegetation columns changed during publication")
    columns_link = _reference(output, target)
    summary = summarize(document)
    bounds = document["blockBounds"]
    width, height = (
        bounds["maxXExclusive"] - bounds["minX"],
        bounds["maxZExclusive"] - bounds["minZ"],
    )
    cover, canopy = bytearray(), bytearray()
    for row in document["columns"]:
        category = (
            "unknown" if row["unknownGround"] else row["highestPlantCategory"] or "bare"
        )
        cover.extend(COLORS[category])
        canopy.extend(
            COLORS["unknown"]
            if row["unknownGround"]
            else (
                COLORS["bare"]
                if row["canopyHeight"] is None
                else canopy_color(row["canopyHeight"])
            )
        )
    paths = [target]
    for name, pixels in (("cover", cover), ("canopy-height", canopy)):
        path = probe_dir / (name + ".png")
        write_new(filesystem_path(path), rgba_png(width, height, pixels))
        paths.append(path)
    legend: dict[str, Any] = dict(
        schemaVersion=1,
        kind="vegetation-map-legend",
        policyVersion=POLICY_VERSION,
        blockBounds=bounds,
        width=width,
        height=height,
        orientation="north-up; X east, Z south",
        pixelConvention="pixel(u,v) = block(minX+u,minZ+v); one exact column per pixel",
        cover=dict(
            path="cover.png",
            category="highest plant voxel above measured ground; precedence breaks equal-Y ties only",
            precedence=list(CATEGORIES),
            colors={
                name: "#" + bytes(color[:3]).hex() for name, color in COLORS.items()
            },
            bare="known ground with no classified plants; unmatched cover remains separately available",
            labels={
                "bare": "no classified plant (may contain unmatched cover)",
                "unknown": "unknown ground",
            },
        ),
        canopyHeight=dict(
            path="canopy-height.png",
            units="blocks",
            value="highest leaf Y minus measured ground Y",
            stops=[
                dict(height=y, color="#" + bytes(color).hex())
                for y, color in CANOPY_STOPS
            ],
            noLeaves="#" + bytes(COLORS["bare"][:3]).hex(),
            unknown="#" + bytes(COLORS["unknown"][:3]).hex(),
        ),
    )
    legend_path = probe_dir / "map-legend.json"
    atomic_json(legend_path, legend)
    paths.append(legend_path)
    report = probe_dir / "report.html"
    filesystem_path(report).write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Placed vegetation</title>'
        "<style>body{font:16px system-ui;max-width:70rem;margin:2rem auto}img{image-rendering:pixelated;max-width:100%;min-width:320px}</style>"
        "<h1>Placed vegetation</h1><p>North is up. Each pixel is one exact generated column. "
        "Canopy height is highest leaf Y minus measured ground Y. Category overlaps remain in the retained rows and coordinate lookup.</p>"
        "<p>Leaf cover: "
        + escape(str(summary["counts"]["leafColumns"]))
        + "/"
        + escape(str(summary["counts"]["knownGroundColumns"]))
        + " columns with known ground.</p>"
        '<figure><img src="cover.png" alt="Highest plant category"><figcaption>Highest plant category</figcaption></figure>'
        "<p>"
        + " · ".join(
            '<span style="background:'
            + color
            + '">&nbsp;&nbsp;</span> '
            + escape(legend["cover"]["labels"].get(name, name))
            for name, color in legend["cover"]["colors"].items()
        )
        + "</p>"
        '<figure><img src="canopy-height.png" alt="Canopy height in blocks"><figcaption>Canopy height in blocks; beige: no leaves, purple: unknown ground.</figcaption></figure>'
        "<p>"
        + " · ".join(
            '<span style="background:#'
            + bytes(color).hex()
            + '">&nbsp;&nbsp;</span> '
            + str(y)
            + " blocks"
            for y, color in CANOPY_STOPS
        )
        + "</p>"
        '<p><a href="map-legend.json">Exact map legend</a> · <a href="columns.json.gz">Lossless columns and resolved classification policy</a> · <a href="result.json">Counts and coordinate observations</a></p>'
        "<p>Coordinate lookup: <code>python scripts/visualtest/cli.py inspect BUNDLE --probe vegetation --at X Z</code>. "
        "Measurements cannot identify individual trees or the origin of placed logs.</p></html>",
        encoding="utf-8",
    )
    paths.append(report)
    links = [_reference(output, path) for path in paths]
    fields = dict(
        groundY=dict(units="block-Y"),
        visibleY=dict(units="block-Y"),
        biomeId=dict(units="registry-ID"),
        highestPlantCategory=dict(units="classification"),
        highestPlantY=dict(units="block-Y"),
        highestPlantBlockId=dict(units="registry-ID"),
        canopyHeight=dict(units="blocks"),
        waterloggedPlantVoxels=dict(units="block-cells"),
        **{
            name.replace("-", "") + "Voxels": dict(units="block-cells")
            for name in CATEGORIES
        },
    )
    observations = []
    for row in document["columns"]:
        values = {
            name: row[name]
            for name in (
                "groundY",
                "visibleY",
                "biomeId",
                "highestPlantCategory",
                "highestPlantY",
                "highestPlantBlockId",
                "canopyHeight",
            )
        }
        values["waterloggedPlantVoxels"] = row["waterloggedVoxels"]
        values.update(
            {
                name.replace("-", "")
                + "Voxels": (
                    None
                    if row["categories"] is None
                    else row["categories"][name]["voxelCount"]
                )
                for name in CATEGORIES
            }
        )
        observations.append(
            dict(
                x=row["x"],
                z=row["z"],
                recordType="vegetation-observation",
                worldId=result["worldId"],
                phase=PHASE,
                clock=deepcopy(result["clock"]),
                values=values,
                evidence=[columns_link],
                details=dict(
                    groundBlockId=row["groundBlockId"],
                    visibleBlockId=row["visibleBlockId"],
                    sampleY=row["sampleY"],
                    unknownGround=row["unknownGround"],
                    unmatchedCover=row["unmatchedCover"],
                    categories=(
                        None
                        if row["categories"] is None
                        else {
                            name: value
                            for name, value in row["categories"].items()
                            if value["voxelCount"]
                        }
                    ),
                ),
            )
        )
    result.update(
        status="complete",
        policyVersion=POLICY_VERSION,
        classificationPolicy=deepcopy(document["policy"]),
        **summary,
        fields=fields,
        observations=observations,
        columns=columns_link,
        maps=[
            _reference(output, probe_dir / name)
            for name in (
                "cover.png",
                "canopy-height.png",
                "map-legend.json",
                "report.html",
            )
        ],
        evidence=result["evidence"] + links,
        interpretation="Above-ground placed cover only. Categories may overlap; category voxel totals must not be summed as unique plants. Individual trees and log origin are not inferred.",
    )
    # The common offline result reader caps probe JSON at 32 MiB. Check the
    # exact pretty-printed representation used by atomic_json before publishing
    # a complete result, without materializing another potentially large copy.
    size = 1
    for part in json.JSONEncoder(indent=2, allow_nan=False).iterencode(result):
        size += len(part.encode("utf-8"))
        if size > MAX_RESULT_BYTES:
            raise ValueError(
                "Vegetation derived result exceeds the 32 MiB coordinate-reader budget; select smaller --block-bounds"
            )
