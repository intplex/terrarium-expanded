"""Offline exact model parity; diagnostic arrays stream through a disk-backed join."""
from __future__ import annotations

from collections import Counter
from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import uuid
import zlib
from typing import Any


from preview import atomic_json
from preview_bundle import (
    BOUND_KEYS, block_bounds, bundle_path, digest, filesystem_path, integer, read_json,
    _unique_object, _reject_constant, _finite_tree, _sample_range,
)
from preview_compare import read_comparison_bundle, _tile_rows, _point

FIELDS = ("terrainY", "effectiveSolidTopY", "oceanMask", "waterBodyKind",
          "inlandWaterInterior", "inlandWaterY", "mappedWaterSurfaceY")
HEIGHTS = {"terrainY", "effectiveSolidTopY", "inlandWaterY", "mappedWaterSurfaceY"}
NULLABLE = {"inlandWaterY", "mappedWaterSurfaceY"}
BOOLEAN = {"oceanMask", "inlandWaterInterior"}
SUPPORT = ("waterDataComplete", "inlandWaterEnabled")
SOURCE_POLICIES = {"production-source-reference-v11"}
COLUMN_POLICIES = {"generated-columns-v2"}
MAX_COLUMNS = 512 * 512


def _encoded(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def _gzip_chunks(path):
    decoder = zlib.decompressobj(31)
    total = 0
    with filesystem_path(path).open("rb") as stream:
        while chunk := stream.read(65536):
            if decoder.eof:
                raise ValueError("Diagnostic contains trailing or multiple gzip streams")
            while chunk:
                try:
                    decoded = decoder.decompress(chunk, 65536)
                except zlib.error as error:
                    raise ValueError("Invalid diagnostic gzip stream") from error
                chunk = decoder.unconsumed_tail
                total += len(decoded)
                if total > 2 * 1024**3:
                    raise ValueError("Diagnostic exceeds the 2 GiB decoded limit")
                if decoder.unused_data:
                    raise ValueError("Diagnostic contains trailing or multiple gzip streams")
                if decoded:
                    yield decoded
        if not decoder.eof:
            raise ValueError("Truncated diagnostic gzip stream")


class _JSONStream:
    def __init__(self, path):
        import codecs
        self.chunks = iter(_gzip_chunks(path))
        self.utf8 = codecs.getincrementaldecoder("utf-8")()
        self.buffer, self.position, self.eof = "", 0, False
        self.decoder = json.JSONDecoder(object_pairs_hook=_unique_object, parse_constant=_reject_constant)

    def fill(self):
        self.buffer = self.buffer[self.position:]
        self.position = 0
        try:
            self.buffer += self.utf8.decode(next(self.chunks))
        except StopIteration:
            self.buffer += self.utf8.decode(b"", final=True)
            self.eof = True
        if len(self.buffer) > 4 * 1024**2:
            raise ValueError("Diagnostic JSON record exceeds 4 MiB")

    def peek(self):
        while True:
            while self.position < len(self.buffer) and self.buffer[self.position] in " \t\r\n":
                self.position += 1
            if self.position < len(self.buffer):
                return self.buffer[self.position]
            if self.eof:
                return ""
            self.fill()

    def take(self, token):
        if self.peek() != token:
            raise ValueError(f"Malformed diagnostic JSON: expected {token!r}")
        self.position += 1

    def value(self):
        self.peek()
        while True:
            try:
                value, end = self.decoder.raw_decode(self.buffer, self.position)
                if end == len(self.buffer) and not self.eof:
                    self.fill()
                    continue
                self.position = end
                return value
            except json.JSONDecodeError as error:
                if self.eof:
                    raise ValueError("Malformed diagnostic JSON") from error
                self.fill()


def stream_columns(path, metadata):
    """Read object metadata and stream its columns without loading the array."""
    reader = _JSONStream(path)
    reader.take("{")
    seen, count = set(), 0
    while reader.peek() != "}":
        if seen:
            reader.take(",")
        name = reader.value()
        if not isinstance(name, str) or name in seen:
            raise ValueError("Duplicate or invalid diagnostic object key")
        seen.add(name)
        reader.take(":")
        if name != "columns":
            metadata[name] = reader.value()
            if len(_encoded(metadata)) > 4 * 1024**2:
                raise ValueError("Diagnostic metadata exceeds 4 MiB")
            continue
        reader.take("[")
        while reader.peek() != "]":
            if count:
                reader.take(",")
            row = reader.value()
            if not isinstance(row, dict):
                raise ValueError("Diagnostic column must be an object")
            _finite_tree(row)
            count += 1
            if count > MAX_COLUMNS:
                raise ValueError("Diagnostic exceeds 262144 columns")
            yield row
        reader.take("]")
    reader.take("}")
    if reader.peek():
        raise ValueError("Trailing diagnostic JSON")
    if "columns" not in seen or type(metadata.get("schemaVersion")) is not int or metadata["schemaVersion"] != 1:
        raise ValueError("Expected version 1 diagnostic columns")


def _reference(root, path):
    return {"path": path.relative_to(root).as_posix(), "sha256": digest(path)}


def _inside(point, bounds):
    x, z = point
    return bounds["minX"] <= x < bounds["maxXExclusive"] and bounds["minZ"] <= z < bounds["maxZExclusive"]


def _intersection(left, right):
    result = dict(minX=max(left["minX"], right["minX"]), minZ=max(left["minZ"], right["minZ"]),
                  maxXExclusive=min(left["maxXExclusive"], right["maxXExclusive"]),
                  maxZExclusive=min(left["maxZExclusive"], right["maxZExclusive"]))
    return result if result["minX"] < result["maxXExclusive"] and result["minZ"] < result["maxZExclusive"] else None


def _diagnostic_bounds(value):
    if not isinstance(value, dict) or not set(BOUND_KEYS) <= value.keys() or set(value) - set(BOUND_KEYS) - {"width", "depth"}:
        raise ValueError("Diagnostic bounds require half-open X/Z coordinates and optional width/depth")
    bounds = block_bounds({name: value[name] for name in BOUND_KEYS})
    for name, axis in (("width", "X"), ("depth", "Z")):
        if name in value and (type(value[name]) is not int or value[name] != bounds[f"max{axis}Exclusive"] - bounds[f"min{axis}"]):
            raise ValueError("Diagnostic bounds have inconsistent " + name)
    return bounds


def _load_run(root):
    if (root / "map-retention.json").is_file():
        raise ValueError("Compact map bundles omit source-samples.json.gz and columns.json.gz; supply a closed diagnostic run")
    records, pins = {}, {}
    for name in ("manifest.json", "results.json", "launch-status.json"):
        path = bundle_path(root, name)
        pins[name] = digest(path)
        records[name] = read_json(path, max_bytes=16 * 1024**2)
    manifest, results, launcher = (records[name] for name in records)
    if any(type(document.get("schemaVersion")) is not int or document["schemaVersion"] != 1 for document in (manifest, results)):
        raise ValueError("Expected version 1 diagnostic manifest and producer results")
    identifier = manifest.get("runId")
    if not isinstance(identifier, str) or not identifier:
        raise ValueError("Diagnostic manifest has no run identity")
    if results.get("runId") != identifier or launcher.get("run_id", launcher.get("runId")) != identifier:
        raise ValueError("Diagnostic producer and launcher run identities differ")
    if manifest.get("status") != "passed" or results.get("status") != "passed" or launcher.get("status") != "success" or launcher.get("task_failed") is True:
        raise ValueError("Parity requires successful producer and launcher outcomes")
    session = manifest.get("reviewSession", {})
    if not isinstance(session, dict):
        raise ValueError("Diagnostic review session must be an object")
    if session and session.get("state") not in ("closed", "finished", "complete", "completed"):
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
            raise ValueError("Parity needs data/source-samples.json.gz and data/columns.json.gz from a closed diagnostic run; compact map evidence omits these inputs") from error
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
    if "sourceSamplesSha256" in inputs and inputs["sourceSamplesSha256"] != pins["data/source-samples.json.gz"]:
        raise ValueError("Source sample SHA-256 differs from producer receipt")
    if isinstance(inputs.get("modelSourceInventory"), dict):
        from preview_bundle import verify_reference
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
        return {"state": "inapplicable" if name in NULLABLE else "unknown", "value": None}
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
    ranges = [_sample_range(bounds[f"min{axis}"], bounds[f"max{axis}Exclusive"], grid["blocksPerPixel"], grid[size], footprint[f"min{axis}"], footprint[f"max{axis}Exclusive"])
              for axis, size in (("X", "width"), ("Z", "height"))]
    (min_column, max_column), (min_row, max_row) = ranges
    unknown = _encoded({name: {"state": "unknown", "value": None} for name in FIELDS + SUPPORT})
    for row in range(min_row, max_row):
        for column in range(min_column, max_column):
            point = _point(grid, column, row)
            db.execute("INSERT INTO points(x,z,preview) VALUES(?,?,?)", (point["x"], point["z"], unknown))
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
            for column in range(max(min_column, column_offset), min(max_column, column_offset + width)):
                point = _point(grid, column, row_index)
                values = {}
                for name in FIELDS + SUPPORT:
                    data, validity = row[name]
                    local = column - column_offset
                    code = validity[local]
                    value = data[local] if code == 1 else None
                    if value is not None and name in BOOLEAN:
                        value = value == "ocean" if name == "oceanMask" else bool(value)
                    values[name] = {"state": {0: "unknown", 1: "valid", 2: "inapplicable"}[code], "value": value}
                retained += any(values[name]["state"] != "unknown" for name in FIELDS)
                db.execute("UPDATE points SET preview=? WHERE x=? AND z=?", (_encoded(values), point["x"], point["z"]))
    db.commit()
    return (max_column - min_column) * (max_row - min_row), retained


def _validate_clocks(metadata, label):
    for name in ("snapshotTick", "snapshotGameTime"):
        if name in metadata:
            integer(metadata[name], label + " " + name, 0, (1 << 63) - 1)


def _consume(db, path, bounds, column, metadata):
    area = (bounds["maxXExclusive"] - bounds["minX"]) * (bounds["maxZExclusive"] - bounds["minZ"])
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
            values = {name: row.get(name) for name in ("groundY", "unknownGround", "visibleY", "visibleBlockId", "treeCover",
                      "waterTopY", "waterFloorY", "surfaceWater", "biomeId", "sampleY")}
            for name in ("groundY", "visibleY", "waterTopY", "waterFloorY", "sampleY"):
                if values[name] is not None:
                    integer(values[name], name, -(1 << 31), (1 << 31) - 1)
            for name in ("unknownGround", "treeCover"):
                if values[name] is not None and type(values[name]) is not bool:
                    raise ValueError(f"Diagnostic {name} must be boolean")
            for name in ("visibleBlockId", "surfaceWater", "biomeId"):
                if values[name] is not None and (not isinstance(values[name], str) or not values[name] or len(values[name]) > 256):
                    raise ValueError(f"Diagnostic {name} must be a bounded string")
        db.execute(f"UPDATE points SET {column}=? WHERE x=? AND z=?", (_encoded(values), x, z))
    if _diagnostic_bounds(metadata.get("bounds")) != bounds:
        raise ValueError("Diagnostic stream bounds differ from manifest")
    db.commit()
    return count


def _nullable_delta(actual, model):
    return actual - model if type(actual) is int and type(model) is int else None


class _JsonLines:
    def __init__(self, path):
        self.raw = filesystem_path(path).open("xb")
        self.stream = gzip.GzipFile(fileobj=self.raw, mode="wb", mtime=0, filename="")
        self.count = self.decoded = 0

    def write(self, value):
        payload = (_encoded(value) + "\n").encode("utf-8")
        if len(payload) > 1024**2 or self.decoded + len(payload) > 512 * 1024**2:
            raise ValueError("Parity observations exceed the 512 MiB product or 1 MiB row budget; select a smaller diagnostic footprint")
        self.stream.write(payload)
        self.count += 1
        self.decoded += len(payload)

    def close(self, root, path):
        self.stream.close()
        self.raw.close()
        return {**_reference(root, path), "format": "jsonl-gzip-v1", "recordCount": self.count, "decodedBytes": self.decoded}


def _compare(db, output, summary, evidence, source_meta, diagnostics, policy_supported):
    counts = dict(matched=0, missing=0, degraded=0, excluded=summary["support"]["previewSamplesOutsideFootprint"], mismatched=0)
    fields = {name: dict(matched=0, mismatched=0, missing=0, inapplicable=0) for name in FIELDS}
    placement, ground, water = Counter(), Counter(), Counter()
    observations_path, mismatch_path = output / "observations.jsonl.gz", output / "mismatches.jsonl.gz"
    observations, mismatches = _JsonLines(observations_path), _JsonLines(mismatch_path)
    field_descriptions = {}
    placement_policy_supported = diagnostics.get("extractionPolicyVersion") in COLUMN_POLICIES
    try:
        for x, z, preview_json, source_json, placed_json in db.execute("SELECT x,z,preview,source,placed FROM points ORDER BY z,x"):
            preview = json.loads(preview_json)
            source = json.loads(source_json) if source_json else None
            placed = json.loads(placed_json) if placed_json else None
            details, values, differences, validity = {}, {}, {}, {}
            missing = source is None
            for name in FIELDS:
                left = preview[name]
                right = source[name] if source else {"state": "unknown", "value": None}
                unknown = "unknown" in (left["state"], right["state"]) or not policy_supported
                equal = left == right
                outcome = "missing" if unknown else "matched" if equal else "mismatched"
                fields[name][outcome] += 1
                if equal and left["state"] == "inapplicable":
                    fields[name]["inapplicable"] += 1
                missing |= unknown
                if not equal and "unknown" not in (left["state"], right["state"]):
                    differences[name] = {"preview": left, "reference": right}
                for suffix, item in (("preview", left), ("reference", right)):
                    key = name + "." + suffix
                    values[key] = item["value"]
                    if item["state"] != "valid":
                        validity[key] = "unobserved" if item["state"] == "unknown" else item["state"]
                if name in HEIGHTS:
                    values[name + ".delta"] = _nullable_delta(right["value"], left["value"])
                    if values[name + ".delta"] is None:
                        validity[name + ".delta"] = "unobserved" if "unknown" in (left["state"], right["state"]) else "inapplicable"
            enabled, support = preview["inlandWaterEnabled"], preview["waterDataComplete"]
            degraded = enabled["value"] != 0 and (support["state"] != "valid" or support["value"] != 1 or source is not None and source["waterDataComplete"] is not True)
            counts["missing"] += missing
            counts["degraded"] += bool(degraded)
            counts["mismatched"] += bool(differences)
            counts["matched"] += source is not None and not missing
            if differences:
                discrepancy = {"x": x, "z": z, "fields": differences, "controlled": summary["classification"] == "controlled", "policySupported": policy_supported}
                mismatches.write(discrepancy)
                examples = summary.setdefault("mismatchLocations", [])
                if len(examples) < 20:
                    examples.append(discrepancy)
            ground_delta = water_delta = cover = None
            if placed is None:
                placement["missing"] += 1
            else:
                placement["observed"] += 1
                actual_ground = None if placed["unknownGround"] is not False else placed["groundY"]
                if policy_supported and placement_policy_supported:
                    bed = source["effectiveSolidTopY"]["value"] if source else None
                    mapped = source["mappedWaterSurfaceY"]["value"] if source else None
                    ground_delta = _nullable_delta(actual_ground, bed)
                    water_delta = _nullable_delta(placed["waterTopY"], mapped)
                if placement_policy_supported:
                    cover = _nullable_delta(placed["visibleY"], actual_ground)
                if ground_delta is None:
                    placement["unknownGroundPairs"] += 1
                else:
                    ground[ground_delta] += 1
                if water_delta is None:
                    placement["unknownOrInapplicableWaterPairs"] += 1
                    state = source["mappedWaterSurfaceY"]["state"] if source else "unknown"
                    reason = "unknownModelWaterPairs" if state == "unknown" else "inapplicableMappedWaterPairs" if state == "inapplicable" else "unknownWaterTopPairs" if placed["surfaceWater"] in (None, "unresolved") else "noObservedWaterTopPairs"
                    placement[reason] += 1
                else:
                    water[water_delta] += 1
                placement["treeCover"] += placed["treeCover"] is True
                placement["unknownTreeCover"] += placed["treeCover"] is None
                placement["unknownCoverPairs"] += cover is None
            values.update({"ground.delta": ground_delta, "visibleCover.height": cover, "waterTop.delta": water_delta,
                           "biomeId": placed["biomeId"] if placed else None, "biomeSampleY": placed["sampleY"] if placed else None})
            details.update(missing=bool(missing), degraded=bool(degraded), mismatchedFields=list(differences))
            if placed:
                details["visibleBlockId"] = placed["visibleBlockId"]
                details["surfaceWater"] = placed["surfaceWater"]
            for name in values:
                field_descriptions[name] = {"units": "block-y" if name.split(".")[0] in HEIGHTS or name in ("ground.delta", "visibleCover.height", "waterTop.delta", "biomeSampleY") else "category"}
            observations.write({"x": x, "z": z, "worldId": summary["run"]["id"],
                "phase": "post-generation-production-replay", "clock": {"tick": source_meta.get("snapshotTick"), "gameTime": source_meta.get("snapshotGameTime")},
                "recordType": "model-parity", "values": values, "validity": validity, "details": details, "evidence": [evidence]})
    finally:
        summary["observations"] = observations.close(output, observations_path)
        summary["mismatches"] = mismatches.close(output, mismatch_path)
    summary["fields"] = field_descriptions
    summary["model"] = {**counts, "fields": fields}
    summary["placement"] = {"status": "partial" if placement["observed"] and placement["missing"] else "observed" if placement["observed"] else "incomplete", "policySupported": placement_policy_supported, **dict(placement),
        "groundDifferences": {str(key): value for key, value in sorted(ground.items())},
        "waterTopDifferences": {str(key): value for key, value in sorted(water.items())},
        "sign": "observed-block-minus-production-reference",
        "clocks": {"sourceReplayTick": source_meta.get("snapshotTick"), "blockSnapshotTick": diagnostics.get("snapshotTick"), "blockSnapshotGameTime": diagnostics.get("snapshotGameTime")},
        "limitations": ["Cover, structures, caves and later fluid updates can change placed blocks. Placement does not affect model equality.",
                        "Biome IDs are actual chunk observations at the recorded sample Y, not surface-source biome parity.",
                        "Production reference replay cannot prove every original generation-time decision."]}


def _report(output, summary):
    model = summary.get("model", {})
    reasons = summary.get("identity", {}).get("reasons", [])
    lines = [f"Preview parity: {summary['status']} (exit {summary['exitCode']})", "",
             f"Matched {model.get('matched', 0)} / {summary.get('support', {}).get('plannedSamples', 0)} retained points; "
             f"missing {model.get('missing', 0)}, degraded {model.get('degraded', 0)}, differing {model.get('mismatched', 0)}.", "",
             "Model equality and generated-block placement are independent outcomes. Differences are reference minus preview; placement differences are actual blocks minus reference.", ""]
    if summary.get("error"):
        lines += [summary["error"], ""]
    if reasons:
        lines += ["Input identity:", *["- " + (reason if isinstance(reason, str) else _encoded(reason)) for reason in reasons], ""]
    lines += ["See parity.json for support and per-field counts, observations.jsonl.gz for every retained point, and mismatches.jsonl.gz for both differing values.",
              "Production references are a post-generation sampling replay. They do not reconstruct all original generation decisions."]
    filesystem_path(output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    atomic_json(output / "parity.json", summary)


def run_parity(preview: Path, run: Path, output: Path) -> int:
    """Publish independent evidence: 0 exact, 1 invalid, 2 unresolved, 3 mismatch."""
    started = time.monotonic()
    output = Path(output).resolve()
    if any(output.is_relative_to(Path(parent).resolve()) for parent in (preview, run)):
        raise ValueError("Parity output must be independent of both input bundles")
    filesystem_path(output).mkdir(parents=True, exist_ok=False)
    summary = {"schemaVersion": 1, "kind": "preview-parity", "id": "parity-" + uuid.uuid4().hex,
               "status": "failed", "exitCode": 1, "classification": "descriptive"}
    try:
        parent = read_comparison_bundle(Path(preview))
        run = Path(run).resolve(strict=True)
        if output.resolve().is_relative_to(parent.root) or output.resolve().is_relative_to(run):
            raise ValueError("Parity output must be independent of both input bundles")
        manifest, results, launcher, bounds, records, pins = _load_run(run)
        footprint = _intersection(parent.grid["blockBounds"], bounds)
        summary.update(parent={"id": parent.index["id"], "kind": parent.index["kind"], "indexSha256": parent.index_sha256},
            run={"id": manifest["runId"], "path": str(run), "metadataSha256": pins["manifest.json"]},
            blockBounds=footprint or bounds, scoredBlockBounds=footprint,
            previewSampling=parent.grid, samplingPolicy="exact-retained-coordinates-in-scored-overlap-v1",
            seed=parent.index.get("seed"), provenanceScope="preview-generation-versus-post-generation-production-reference-replay")
        (output / "inputs").mkdir()
        receipt = output / "inputs/diagnostic-inputs.json"
        atomic_json(receipt, {"runId": manifest["runId"], "root": str(run), "artifacts": pins,
                              "previewRoot": str(parent.root), "previewIndexSha256": parent.index_sha256})
        source_meta, columns_meta = {}, {}
        with tempfile.TemporaryDirectory(prefix=".parity-join-", dir=output) as scratch:
            with closing(sqlite3.connect(str(Path(scratch) / "points.sqlite"))) as db:
                db.execute("CREATE TABLE points (x INTEGER,z INTEGER,preview TEXT,source TEXT,placed TEXT,PRIMARY KEY(x,z)) WITHOUT ROWID")
                planned, retained = _preview_points(db, parent, footprint)
                source_count = _consume(db, bundle_path(run, "data/source-samples.json.gz"), bounds, "source", source_meta)
                column_count = _consume(db, bundle_path(run, "data/columns.json.gz"), bounds, "placed", columns_meta)
                source_meta["investigationInputs"] = records.get("data/investigation-inputs.json", {})
                diagnostic_meta = records.get("data/diagnostics.json", columns_meta)
                for label, record in (("source", source_meta), ("columns", columns_meta), ("investigation", source_meta["investigationInputs"]), ("diagnostics", diagnostic_meta)):
                    _validate_clocks(record, label)
                source_meta.setdefault("snapshotGameTime", source_meta["investigationInputs"].get("snapshotGameTime"))
                for key in ("extractionPolicyVersion", "bounds", "snapshotTick", "snapshotGameTime"):
                    if key in diagnostic_meta and key in columns_meta and diagnostic_meta[key] != columns_meta[key]:
                        raise ValueError("Block diagnostic metadata disagrees with column stream: " + key)
                for key in ("snapshotTick", "snapshotGameTime"):
                    if key in source_meta["investigationInputs"] and key in source_meta and source_meta[key] != source_meta["investigationInputs"][key]:
                        raise ValueError("Source clock disagrees with investigation metadata: " + key)
                source_meta["diagnostics"] = diagnostic_meta
                from parity_identity import assess_identity
                identity = assess_identity(parent, run, manifest, results, launcher, source_meta)
                supported = source_meta.get("policyVersion") in SOURCE_POLICIES
                if not supported:
                    identity["status"] = "uncontrolled"
                    identity.setdefault("reasons", []).append("Unsupported historical source-reference policy: " + str(source_meta.get("policyVersion")))
                summary["identity"] = identity
                summary["classification"] = "controlled" if identity["status"] == "matched" else "descriptive"
                area = (bounds["maxXExclusive"] - bounds["minX"]) * (bounds["maxZExclusive"] - bounds["minZ"])
                total = parent.grid["width"] * parent.grid["height"]
                summary["support"] = {"plannedSamples": planned, "retainedSamples": retained,
                    "previewSamplesOutsideFootprint": total - planned, "diagnosticColumns": source_count,
                    "missingDiagnosticColumns": area - source_count, "observedBlockColumns": column_count,
                    "missingBlockColumns": area - column_count, "diagnosticFootprint": bounds,
                    "sourceReferencePolicy": source_meta.get("policyVersion"), "columnExtractionPolicy": columns_meta.get("extractionPolicyVersion")}
                overlap_area = (footprint["maxXExclusive"] - footprint["minX"]) * (footprint["maxZExclusive"] - footprint["minZ"]) if footprint else 0
                summary["support"]["unsampledBlockPositions"] = overlap_area - planned
                _compare(db, output, summary, _reference(output, receipt), source_meta, diagnostic_meta, supported)
        for name, expected in pins.items():
            if digest(bundle_path(run, name)) != expected:
                raise ValueError("Diagnostic evidence changed during parity: " + name)
        if digest(bundle_path(parent.root, "preview.json")) != parent.index_sha256:
            raise ValueError("Preview index changed during parity")
        model = summary["model"]
        controlled = summary["identity"]["status"] == "matched"
        if not controlled:
            status, code = "incomparable", 2
        elif not planned or model["missing"] or model["degraded"]:
            status, code = "incomplete", 2
        elif model["mismatched"]:
            status, code = "mismatched", 3
        else:
            status, code = "passed", 0
        model["policySupported"] = supported
        model["status"] = "incomplete" if not supported else "mismatched" if model["mismatched"] else "incomplete" if not planned or model["missing"] or model["degraded"] else "exact"
        summary.update(status=status, exitCode=code, components={"modelEquality": model["status"], "sourceIdentity": summary["identity"]["status"], "placement": summary["placement"]["status"]})
    except (OSError, ValueError, sqlite3.Error, UnicodeError) as error:
        summary.update(status="failed", exitCode=1, error=str(error))
    summary["wallTimeSeconds"] = time.monotonic() - started
    _report(output, summary)
    return summary["exitCode"]
