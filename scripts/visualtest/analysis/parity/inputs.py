"""Pin closed diagnostic runs and join exact retained coordinates without producers."""

from __future__ import annotations

from typing import Any

from visualtest.analysis.comparison import _point, _tile_rows
from visualtest.previews.bundle import (
    BOUND_KEYS,
    _sample_range,
    block_bounds,
    bundle_path,
    digest,
    integer,
    read_json,
)

from .schema import BOOLEAN, FIELDS, HEIGHTS, NULLABLE, SUPPORT, _encoded
from .stream import stream_columns


def _reference(root, path):
    return {"path": path.relative_to(root).as_posix(), "sha256": digest(path)}


def _inside(point, bounds):
    x, z = point
    return (
        bounds["minX"] <= x < bounds["maxXExclusive"]
        and bounds["minZ"] <= z < bounds["maxZExclusive"]
    )


def _intersection(left, right):
    result = dict(
        minX=max(left["minX"], right["minX"]),
        minZ=max(left["minZ"], right["minZ"]),
        maxXExclusive=min(left["maxXExclusive"], right["maxXExclusive"]),
        maxZExclusive=min(left["maxZExclusive"], right["maxZExclusive"]),
    )
    return (
        result
        if result["minX"] < result["maxXExclusive"]
        and result["minZ"] < result["maxZExclusive"]
        else None
    )


def _diagnostic_bounds(value):
    if (
        not isinstance(value, dict)
        or not set(BOUND_KEYS) <= value.keys()
        or set(value) - set(BOUND_KEYS) - {"width", "depth"}
    ):
        raise ValueError(
            "Diagnostic bounds require half-open X/Z coordinates and optional width/depth"
        )
    bounds = block_bounds({name: value[name] for name in BOUND_KEYS})
    for name, axis in (("width", "X"), ("depth", "Z")):
        if name in value and (
            type(value[name]) is not int
            or value[name] != bounds[f"max{axis}Exclusive"] - bounds[f"min{axis}"]
        ):
            raise ValueError("Diagnostic bounds have inconsistent " + name)
    return bounds


def _load_run(root):
    if (root / "map-retention.json").is_file():
        raise ValueError(
            "Compact map bundles omit source-samples.json.gz and columns.json.gz; supply a closed diagnostic run"
        )
    records, pins = {}, {}
    for name in ("manifest.json", "results.json", "launch-status.json"):
        path = bundle_path(root, name)
        pins[name] = digest(path)
        records[name] = read_json(path, max_bytes=16 * 1024**2)
    manifest, results, launcher = (records[name] for name in records)
    if any(
        type(document.get("schemaVersion")) is not int or document["schemaVersion"] != 1
        for document in (manifest, results)
    ):
        raise ValueError("Expected version 1 diagnostic manifest and producer results")
    identifier = manifest.get("runId")
    if not isinstance(identifier, str) or not identifier:
        raise ValueError("Diagnostic manifest has no run identity")
    if (
        results.get("runId") != identifier
        or launcher.get("run_id", launcher.get("runId")) != identifier
    ):
        raise ValueError("Diagnostic producer and launcher run identities differ")
    if (
        manifest.get("status") != "passed"
        or results.get("status") != "passed"
        or launcher.get("status") != "success"
        or launcher.get("task_failed") is True
    ):
        raise ValueError("Parity requires successful producer and launcher outcomes")
    session = manifest.get("reviewSession", {})
    if not isinstance(session, dict):
        raise ValueError("Diagnostic review session must be an object")
    if session and session.get("state") not in (
        "closed",
        "finished",
        "complete",
        "completed",
    ):
        raise ValueError("Parity requires a closed diagnostic run")
    for name in ("review-session.json", "review-session-status.json"):
        if (root / name).is_file():
            state = read_json(bundle_path(root, name)).get("state")
            if state not in ("closed", "finished", "complete", "completed"):
                raise ValueError("Diagnostic review session is still active")
    for name in ("data/source-samples.json.gz", "data/columns.json.gz"):
        try:
            path = bundle_path(root, name)
        except (OSError, ValueError) as error:
            raise ValueError(
                "Parity needs data/source-samples.json.gz and data/columns.json.gz from a closed diagnostic run; compact map evidence omits these inputs"
            ) from error
        pins[name] = digest(path)
    region = manifest.get("region")
    if not isinstance(region, dict) or not isinstance(region.get("completion"), dict):
        raise ValueError("Diagnostic manifest requires declared region completion")
    bounds = _diagnostic_bounds(region.get("interior"))
    if region["completion"].get("complete") is not True:
        raise ValueError("Diagnostic declared chunk generation is incomplete")
    for name in ("data/investigation-inputs.json", "data/diagnostics.json"):
        if (root / name).is_file():
            path = bundle_path(root, name)
            pins[name] = digest(path)
            records[name] = read_json(path)
    inputs = records.get("data/investigation-inputs.json", {})
    if (
        "sourceSamplesSha256" in inputs
        and inputs["sourceSamplesSha256"] != pins["data/source-samples.json.gz"]
    ):
        raise ValueError("Source sample SHA-256 differs from producer receipt")
    if isinstance(inputs.get("modelSourceInventory"), dict):
        from visualtest.previews.bundle import verify_reference

        source_inventory = verify_reference(root, inputs["modelSourceInventory"])
        pins[source_inventory.relative_to(root).as_posix()] = digest(source_inventory)
    return manifest, results, launcher, bounds, records, pins


def _coordinate(row, bounds, seen):
    x = integer(row.get("x"), "column X", -(1 << 31), (1 << 31) - 1)
    z = integer(row.get("z"), "column Z", -(1 << 31), (1 << 31) - 1)
    if not _inside((x, z), bounds):
        raise ValueError("Diagnostic column lies outside declared bounds")
    width = bounds["maxXExclusive"] - bounds["minX"]
    index = (z - bounds["minZ"]) * width + x - bounds["minX"]
    if seen[index]:
        raise ValueError(f"Duplicate diagnostic coordinate: {x},{z}")
    seen[index] = 1
    return x, z


def _source_value(row, name):
    if name not in row or row[name] is None:
        return {
            "state": "inapplicable" if name in NULLABLE else "unknown",
            "value": None,
        }
    value = row[name]
    if name in HEIGHTS:
        integer(value, name, -(1 << 31), (1 << 31) - 1)
    elif name in BOOLEAN:
        if type(value) is not bool:
            raise ValueError(f"Diagnostic {name} must be boolean")
    elif value not in ("NONE", "LAKE", "RIVER") or not isinstance(value, str):
        raise ValueError("Diagnostic waterBodyKind must be NONE, LAKE or RIVER")
    return {"state": "valid", "value": value}


def _preview_points(db, parent, footprint):
    if footprint is None:
        return 0, 0
    bounds, grid = parent.grid["blockBounds"], parent.grid
    ranges = [
        _sample_range(
            bounds[f"min{axis}"],
            bounds[f"max{axis}Exclusive"],
            grid["blocksPerPixel"],
            grid[size],
            footprint[f"min{axis}"],
            footprint[f"max{axis}Exclusive"],
        )
        for axis, size in (("X", "width"), ("Z", "height"))
    ]
    (min_column, max_column), (min_row, max_row) = ranges
    unknown = _encoded(
        {name: {"state": "unknown", "value": None} for name in FIELDS + SUPPORT}
    )
    for row in range(min_row, max_row):
        for column in range(min_column, max_column):
            point = _point(grid, column, row)
            db.execute(
                "INSERT INTO points(x,z,preview) VALUES(?,?,?)",
                (point["x"], point["z"], unknown),
            )
    retained = 0
    # Receipt verification is global; the additional numeric join visits only
    # physical owners intersecting the bounded diagnostic footprint.
    for tile in parent.tiles:
        if _intersection(tile.receipt["blockBounds"], footprint) is None:
            continue
        for row_index, column_offset, row in _tile_rows(tile, FIELDS + SUPPORT):
            if not min_row <= row_index < max_row:
                continue
            width = tile.receipt["grid"]["width"]
            for column in range(
                max(min_column, column_offset), min(max_column, column_offset + width)
            ):
                point = _point(grid, column, row_index)
                values = {}
                for name in FIELDS + SUPPORT:
                    data, validity = row[name]
                    local = column - column_offset
                    code = validity[local]
                    value = data[local] if code == 1 else None
                    if value is not None and name in BOOLEAN:
                        value = value == "ocean" if name == "oceanMask" else bool(value)
                    values[name] = {
                        "state": {0: "unknown", 1: "valid", 2: "inapplicable"}[code],
                        "value": value,
                    }
                retained += any(values[name]["state"] != "unknown" for name in FIELDS)
                db.execute(
                    "UPDATE points SET preview=? WHERE x=? AND z=?",
                    (_encoded(values), point["x"], point["z"]),
                )
    db.commit()
    return (max_column - min_column) * (max_row - min_row), retained


def _validate_clocks(metadata, label):
    for name in ("snapshotTick", "snapshotGameTime"):
        if name in metadata:
            integer(metadata[name], label + " " + name, 0, (1 << 63) - 1)


def _consume(db, path, bounds, column, metadata):
    area = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    seen, count = bytearray(area), 0
    for row in stream_columns(path, metadata):
        x, z = _coordinate(row, bounds, seen)
        count += 1
        if column == "source":
            values: dict[str, Any] = {name: _source_value(row, name) for name in FIELDS}
            complete = row.get("waterDataComplete")
            if complete is not None and type(complete) is not bool:
                raise ValueError("waterDataComplete must be boolean")
            values["waterDataComplete"] = complete
        else:
            values = {
                name: row.get(name)
                for name in (
                    "groundY",
                    "unknownGround",
                    "visibleY",
                    "visibleBlockId",
                    "treeCover",
                    "waterTopY",
                    "waterFloorY",
                    "surfaceWater",
                    "biomeId",
                    "sampleY",
                )
            }
            for name in ("groundY", "visibleY", "waterTopY", "waterFloorY", "sampleY"):
                if values[name] is not None:
                    integer(values[name], name, -(1 << 31), (1 << 31) - 1)
            for name in ("unknownGround", "treeCover"):
                if values[name] is not None and type(values[name]) is not bool:
                    raise ValueError(f"Diagnostic {name} must be boolean")
            for name in ("visibleBlockId", "surfaceWater", "biomeId"):
                if values[name] is not None and (
                    not isinstance(values[name], str)
                    or not values[name]
                    or len(values[name]) > 256
                ):
                    raise ValueError(f"Diagnostic {name} must be a bounded string")
        db.execute(
            f"UPDATE points SET {column}=? WHERE x=? AND z=?", (_encoded(values), x, z)
        )
    if _diagnostic_bounds(metadata.get("bounds")) != bounds:
        raise ValueError("Diagnostic stream bounds differ from manifest")
    db.commit()
    return count
