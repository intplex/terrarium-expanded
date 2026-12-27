"""Bounded, read-only comparison of mapped surface water and observed blocks."""

from __future__ import annotations
from typing import Any

from copy import deepcopy
import gzip
from html import escape
import json
import shutil
import zlib

from preview import atomic_json
from preview_bundle import (
    _finite_tree, _reject_constant, _unique_object, block_bounds,
    digest, filesystem_path, integer, read_json, verify_reference,
)
from raster_png import rgba_png, write_new

POLICY_VERSION = "water-placement-v1"
PHASE = "server-post-tick-after-full-v1"
REFERENCE_POLICY = "production-source-reference-v11"
MAX_COLUMNS = 16_384
MAX_VOXELS = 1_048_576
MAX_COMPRESSED_BYTES = 64 * 1024 * 1024
MAX_DECODED_BYTES = 256 * 1024 * 1024
MAX_ESTIMATED_RETAINED_BYTES = 512 * 1024 * 1024
MODEL_FIELDS = ("terrainY", "effectiveSolidTopY", "oceanMask", "inlandWaterInterior",
                "waterBodyKind", "inlandWaterY", "mappedWaterSurfaceY", "waterDataComplete")
COLORS = {
    "unobserved": (130, 83, 156, 255), "unknown-model-support": (195, 145, 207, 255),
    "no-candidate": (215, 211, 201, 255), "open-water": (40, 125, 218, 255),
    "flowing-water": (51, 188, 208, 255), "missing-water": (219, 103, 62, 255),
    "ice-covered": (193, 231, 245, 255), "waterlogged": (78, 159, 112, 255),
    "embedded-water": (39, 105, 111, 255), "other-fluid": (233, 161, 48, 255),
}
INTERPRETATION = (
    "One snapshot measures observed block agreement with a later full-resolution model reference. "
    "It cannot establish cause, original placement time, transient history or equilibrium. "
    "Water below the band is descriptive: submerged shafts, isolated bed infill and cave water "
    "are not defects solely because they extend below that band. Original preview samples "
    "are joined only at their exact retained coordinates."
)


def preflight(bounds, min_y, max_y_exclusive) -> dict[str, Any]:
    bounds = block_bounds(bounds)
    lo = integer(min_y, "water minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "water maximum Y", lo + 1, 32768)
    columns = (bounds["maxXExclusive"] - bounds["minX"]) * (bounds["maxZExclusive"] - bounds["minZ"])
    voxels = columns * (hi - lo)
    memory = voxels * 192 + columns * 2048
    if hi - lo > 4096 or columns > MAX_COLUMNS or voxels > MAX_VOXELS or memory > MAX_ESTIMATED_RETAINED_BYTES:
        raise ValueError("Water placement scan exceeds column/voxel/memory budget; choose smaller --block-bounds")
    return dict(blockBounds=bounds, minY=lo, maxYExclusive=hi, columnCount=columns,
                voxelCount=voxels, estimatedRetainedBytes=memory, snapshotCount=1,
                limits=dict(maxColumns=MAX_COLUMNS, maxVoxels=MAX_VOXELS,
                            maxCompressedBytes=MAX_COMPRESSED_BYTES, maxDecodedBytes=MAX_DECODED_BYTES,
                            maxEstimatedRetainedBytes=MAX_ESTIMATED_RETAINED_BYTES))


def _boolean(value, label):
    if type(value) is not bool:
        raise ValueError(f"Water {label} must be an explicit boolean")


def _state(run):
    from fluid_updates import _state as fluid_state
    fluid_state(run)
    for key in ("air", "ice"):
        _boolean(run.get(key), key)
    for key in ("upperFaceFull", "collisionFull"):
        if key not in run:
            raise ValueError("Water intervals require explicit nullable support fields")
        if run.get(key) is not None:
            _boolean(run[key], key)
    if not isinstance(run.get("state"), str) or len(run["state"]) > 4096:
        raise ValueError("Water intervals require bounded block state strings")
    if run["air"] and (run["fluidId"] is not None or run["ice"] or run["collisionFull"] or run["upperFaceFull"]):
        raise ValueError("Water interval has inconsistent air state")
    if run["ice"] and run["fluidId"] is not None:
        raise ValueError("Ice interval contains a fluid")


def _at(runs, y):
    return next((run for run in runs if run["minY"] <= y < run["maxYExclusive"]), None)


def _band(model, document):
    """Check the interval already selected by the shared Java production policy."""
    lo, hi = model.get("candidateMinY"), model.get("candidateMaxYExclusive")
    if ("candidateMinY" not in model or "candidateMaxYExclusive" not in model
            or model.get("candidatePolicy") != "mapped-water-band-v1"):
        raise ValueError("Water model requires its shared candidate policy and explicit endpoints")
    if lo is None and hi is None:
        bed, head = model.get("effectiveSolidTopY"), model.get("mappedWaterSurfaceY")
        if bed is not None and head is not None and max(document["minY"], bed + 1) < min(document["maxYExclusive"], head + 1):
            raise ValueError("Water model omitted an eligible candidate band")
        return None
    integer(lo, "candidate minimum Y", document["minY"], document["maxYExclusive"] - 1)
    integer(hi, "candidate maximum Y", lo + 1, document["maxYExclusive"])
    bed, head = model.get("effectiveSolidTopY"), model.get("mappedWaterSurfaceY")
    if bed is None or head is None or lo != max(document["minY"], bed + 1) or hi != min(document["maxYExclusive"], head + 1):
        raise ValueError("Candidate band contradicts mapped bed/head or dimension clipping")
    return lo, hi


def decode_observation(document: dict[str, Any]) -> dict[str, Any]:
    if (not isinstance(document, dict) or type(document.get("schemaVersion")) is not int
            or document.get("schemaVersion") != 1
            or document.get("kind") != "water-placement-columns-v1"
            or document.get("policyVersion") != POLICY_VERSION or document.get("phase") != PHASE):
        raise ValueError("Expected water-placement-columns-v1 at the common observation phase")
    budget = preflight(document.get("blockBounds"), document.get("minY"), document.get("maxYExclusive"))
    for key in ("columnCount", "voxelCount"):
        if document.get(key) != budget[key]:
            raise ValueError(f"Water observation differs from declared {key}")
    for key in ("tick", "gameTime"):
        integer(document.get(key), "water " + key, 0, (1 << 63) - 1)
    rows = document.get("columns")
    if not isinstance(rows, list) or len(rows) > budget["columnCount"]:
        raise ValueError("Invalid water column inventory")
    seen, b = set(), budget["blockBounds"]
    for column in rows:
        if not isinstance(column, dict):
            raise ValueError("Invalid water column")
        x = integer(column.get("x"), "water X", b["minX"], b["maxXExclusive"] - 1)
        z = integer(column.get("z"), "water Z", b["minZ"], b["maxZExclusive"] - 1)
        if (x, z) in seen:
            raise ValueError("Duplicate water column")
        seen.add((x, z))
        model = column.get("mapped")
        if model is not None:
            if not isinstance(model, dict) or any(key not in model for key in MODEL_FIELDS):
                raise ValueError("Water column lacks explicit model reference fields")
            for key in ("oceanMask", "inlandWaterInterior", "waterDataComplete"):
                _boolean(model[key], key)
            for key in ("terrainY", "effectiveSolidTopY", "inlandWaterY", "mappedWaterSurfaceY", "permittedWaterCeilingY"):
                if model.get(key) is not None:
                    integer(model[key], key, -(1 << 31), (1 << 31) - 1)
            if model["waterBodyKind"] not in ("NONE", "LAKE", "RIVER"):
                raise ValueError("Unknown mapped water kind")
            _band(model, document)
        elif not isinstance(column.get("modelReferenceError"), str):
            raise ValueError("Missing water model requires an explicit reason")
        runs = column.get("intervals")
        if not isinstance(runs, list) or len(runs) > budget["maxYExclusive"] - budget["minY"]:
            raise ValueError("Invalid water intervals")
        next_y = budget["minY"]
        for run in runs:
            if not isinstance(run, dict):
                raise ValueError("Invalid water interval")
            lo = integer(run.get("minY"), "water run minimum", budget["minY"], budget["maxYExclusive"] - 1)
            hi = integer(run.get("maxYExclusive"), "water run maximum", lo + 1, budget["maxYExclusive"])
            if lo < next_y:
                raise ValueError("Water intervals overlap or are out of order")
            next_y = hi
            _state(run)
        bed = model.get("effectiveSolidTopY") if model else None
        for key, y in (("mappedBed", bed), ("belowMappedBed", None if bed is None else bed - 1)):
            state = column.get(key)
            if state is not None:
                if y is None or not isinstance(state, dict) or state.get("y") != y or not budget["minY"] <= y < budget["maxYExclusive"]:
                    raise ValueError("Mapped bed evidence has incorrect Y or lies outside the dimension")
                _state(state)
                matching = _at(runs, y)
                if matching is None or any(state.get(field) != matching.get(field) for field in
                    ("blockId", "state", "fluidId", "source", "amount", "waterlogged", "falling", "air", "ice", "upperFaceFull", "collisionFull")):
                    raise ValueError("Mapped bed evidence differs from observed interval")
        if not isinstance(column.get("observed"), dict):
            raise ValueError("Water column requires its original column scan")
    return document


def _load(path):
    path = filesystem_path(path)
    if path.stat().st_size > MAX_COMPRESSED_BYTES:
        raise ValueError("Water snapshot exceeds compressed byte budget")
    decoder, raw = zlib.decompressobj(16 + zlib.MAX_WBITS), bytearray()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            raw.extend(decoder.decompress(chunk, MAX_DECODED_BYTES - len(raw) + 1))
            if len(raw) > MAX_DECODED_BYTES or decoder.unconsumed_tail:
                raise ValueError("Water snapshot exceeds decoded byte budget")
            if decoder.unused_data:
                raise ValueError("Water snapshot requires exactly one gzip stream")
    if not decoder.eof:
        raise ValueError("Truncated water snapshot gzip stream")
    value = json.loads(raw, parse_constant=_reject_constant, object_pairs_hook=_unique_object)
    _finite_tree(value)
    return decode_observation(value), len(raw)


def load_observation(path, *, expected_sha256=None):
    if expected_sha256 is not None and digest(path) != expected_sha256:
        raise ValueError("Water snapshot SHA-256 differs")
    return _load(path)[0]


def load_evidence(retained, evidence, request, receipt):
    if (not isinstance(evidence, dict) or type(evidence.get("schemaVersion")) is not int
            or evidence.get("schemaVersion") != 1
            or evidence.get("kind") != "water-placement-evidence" or evidence.get("policyVersion") != POLICY_VERSION):
        raise ValueError("Unsupported water placement evidence")
    plan = request["waterPlacement"]
    for key in ("blockBounds", "minY", "maxYExclusive", "columnCount", "voxelCount"):
        if evidence.get(key) != plan[key]:
            raise ValueError(f"Water capture differs from preflight: {key}")
    for key in ("phase", "tick", "gameTime"):
        if evidence.get(key) != receipt[key]:
            raise ValueError(f"Water capture differs from common snapshot: {key}")
    ref = evidence.get("columns")
    if not isinstance(ref, dict) or ref.get("path") != "verification/water-placement/columns.json.gz":
        raise ValueError("Water evidence requires retained columns")
    integer(ref.get("bytes"), "water compressed bytes", 1, MAX_COMPRESSED_BYTES)
    integer(ref.get("decodedBytes"), "water decoded bytes", 1, MAX_DECODED_BYTES)
    path = verify_reference(retained, ref)
    if filesystem_path(path).stat().st_size != ref["bytes"]:
        raise ValueError("Water compressed length differs")
    document, size = _load(path)
    if size != ref["decodedBytes"]:
        raise ValueError("Water decoded length differs")
    for key in ("phase", "tick", "gameTime", "blockBounds", "minY", "maxYExclusive", "columnCount", "voxelCount"):
        if document.get(key) != evidence.get(key):
            raise ValueError(f"Water snapshot metadata differs: {key}")
    for key in ("sourceReferencePolicyVersion", "candidatePolicy", "modelReferencePhase", "modelReferenceClock",
                "profile", "requestedProfile", "profileMatchesRetained", "profileSha256", "generationVersion"):
        if document.get(key) != evidence.get(key):
            raise ValueError(f"Water snapshot reference metadata differs: {key}")
    return document, path


def _category(run):
    if run["fluidId"] in ("minecraft:water", "minecraft:flowing_water"):
        if run["waterlogged"]:
            return "waterloggedCells"
        return "plainWaterCells" if run["blockId"] == "minecraft:water" else "embeddedWaterCells"
    if run["ice"]:
        return "iceCells"
    return "otherFluidCells" if run["fluidId"] is not None else "absentCells"


def analyze_observation(document, *, preview_samples=None) -> dict[str, Any]:
    decode_observation(document)
    preview_samples = preview_samples or {}
    indexed = {(column["x"], column["z"]): column for column in document["columns"]}
    b, rows = document["blockBounds"], []
    measures = ("expectedWetCells", "observedCandidateCells", "unobservedCandidateCells",
                "plainWaterCells", "sourceWaterCells", "flowingWaterCells", "waterloggedCells",
                "embeddedWaterCells", "iceCells", "otherFluidCells", "absentCells", "absentPlainWaterCells",
                "belowBandWaterCells", "aboveBandWaterCells", "waterWithoutCandidateCells")
    counts: dict[str, int] = dict.fromkeys(measures, 0)
    counts.update(plannedColumns=document["columnCount"], measuredColumns=len(indexed),
                  missingColumns=document["columnCount"] - len(indexed), eligibleColumns=0,
                  noCandidateColumns=0, unknownModelColumns=0, completeBandColumns=0,
                  matchedPreviewSamples=0, comparablePreviewSamples=0,
                  changedPreviewSamples=0, applicableWaterTopPairs=0)
    for z in range(b["minZ"], b["maxZExclusive"]):
        for x in range(b["minX"], b["maxXExclusive"]):
            column = indexed.get((x, z))
            row: dict[str, Any] = dict.fromkeys(measures, 0)
            row.update(x=x, z=z, agreement="unobserved", candidateMinY=None, candidateMaxYExclusive=None,
                       expectedWetCells=None, unobservedCandidateCells=None, actualWaterTopY=None,
                       contiguousWaterBottomY=None, observedFloorY=None, waterTopDelta=None,
                       bedSupport="unknown", preview=None)
            rows.append(row)
            if column is None:
                continue
            model, runs = column["mapped"], column["intervals"]
            row.update(mapped=deepcopy(model), observed=deepcopy(column["observed"]),
                       mappedBed=deepcopy(column.get("mappedBed")), belowMappedBed=deepcopy(column.get("belowMappedBed")))
            row["observedYCells"] = sum(run["maxYExclusive"] - run["minY"] for run in runs)
            row["unobservedYCells"] = document["maxYExclusive"] - document["minY"] - row["observedYCells"]
            bed = column.get("mappedBed")
            if bed is not None and bed["upperFaceFull"] is not None:
                row["bedSupport"] = "upper-face-full" if bed["upperFaceFull"] else "open-or-partial-face"
            water = [run for run in runs if _category(run) == "plainWaterCells"]
            if water:
                row["actualWaterTopY"] = water[-1]["maxYExclusive"] - 1
                bottom = water[-1]["minY"]
                for run in reversed(water[:-1]):
                    if run["maxYExclusive"] != bottom:
                        break
                    bottom = run["minY"]
                row["contiguousWaterBottomY"] = bottom
                floor = _at(runs, bottom - 1)
                if floor and floor["collisionFull"]:
                    row["observedFloorY"] = bottom - 1
            band = _band(model, document) if model else None
            if model is None or not model["waterDataComplete"] or model["effectiveSolidTopY"] is None:
                counts["unknownModelColumns"] += 1
                row["agreement"] = "unknown-model-support"
                if column.get("modelReferenceError"):
                    row["modelReferenceError"] = column["modelReferenceError"]
            elif band is None:
                counts["noCandidateColumns"] += 1
                row["agreement"] = "no-candidate"
                row["waterWithoutCandidateCells"] = sum(run["maxYExclusive"] - run["minY"] for run in water)
            else:
                lo, hi = band
                counts["eligibleColumns"] += 1
                row.update(candidateMinY=lo, candidateMaxYExclusive=hi, expectedWetCells=hi - lo)
                for run in runs:
                    length = max(0, min(hi, run["maxYExclusive"]) - max(lo, run["minY"]))
                    row["observedCandidateCells"] += length
                    category = _category(run)
                    row[category] += length
                    if category == "plainWaterCells":
                        row["sourceWaterCells" if run["source"] else "flowingWaterCells"] += length
                        row["belowBandWaterCells"] += max(0, min(lo, run["maxYExclusive"]) - run["minY"])
                        row["aboveBandWaterCells"] += max(0, run["maxYExclusive"] - max(hi, run["minY"]))
                row["unobservedCandidateCells"] = hi - lo - row["observedCandidateCells"]
                row["absentPlainWaterCells"] = row["observedCandidateCells"] - row["plainWaterCells"]
                counts["completeBandColumns"] += int(not row["unobservedCandidateCells"])
                row["agreement"] = (
                    "unobserved" if row["unobservedCandidateCells"] else
                    "other-fluid" if row["otherFluidCells"] else
                    "ice-covered" if row["iceCells"] else
                    "waterlogged" if row["waterloggedCells"] else
                    "embedded-water" if row["embeddedWaterCells"] else
                    "missing-water" if row["absentCells"] else
                    "flowing-water" if row["flowingWaterCells"] else "open-water")
                if row["actualWaterTopY"] is not None and not row["unobservedYCells"]:
                    row["waterTopDelta"] = row["actualWaterTopY"] - model["mappedWaterSurfaceY"]
                    counts["applicableWaterTopPairs"] += 1
            for name in measures:
                counts[name] += row[name] or 0
            preview = preview_samples.get((x, z))
            if preview is not None:
                counts["matchedPreviewSamples"] += 1
                row["preview"] = deepcopy(preview)
                values, validity = preview.get("fields", {}), preview.get("validity", {})
                differences = {key: dict(preview=values[key], model=model[key]) for key in MODEL_FIELDS
                               if model and key in values and validity.get(key) in ("valid", "inapplicable") and values[key] != model.get(key)}
                row["preview"]["differences"] = differences
                comparable = bool(model) and any(validity.get(key) == "valid" for key in MODEL_FIELDS)
                counts["comparablePreviewSamples"] += int(comparable)
                counts["changedPreviewSamples"] += int(bool(differences))
    discrepancies = sorted((row for row in rows if row["waterTopDelta"] is not None),
                           key=lambda row: (-abs(row["waterTopDelta"]), row["z"], row["x"]))[:16]
    discrepancies = [{key: row[key] for key in ("x", "z", "agreement", "waterTopDelta", "actualWaterTopY",
                     "candidateMinY", "candidateMaxYExclusive", "expectedWetCells", "plainWaterCells", "absentCells", "bedSupport")}
                     for row in discrepancies]
    return dict(status="partial" if counts["missingColumns"] or any(row.get("unobservedYCells", 0) for row in rows) else "complete",
                counts=counts, columns=rows, topDiscrepancies=deepcopy(discrepancies), interpretation=INTERPRETATION)


def _preview_samples(source, bounds, prepared):
    if source is None:
        return {}
    from inspect_data import load_source
    reader = load_source(source, block_bounds=bounds)
    if prepared and reader.index_sha256 != prepared["parent"]["indexSha256"]:
        raise ValueError("Original preview index changed before water join")
    grid, samples = reader.grid, {}
    b, spacing = grid["blockBounds"], grid["blocksPerPixel"]
    names = [key for key in MODEL_FIELDS if key in reader.fields]
    for row in range(max(0, (bounds["minZ"] - b["minZ"]) // spacing), min(grid["height"], (bounds["maxZExclusive"] - b["minZ"] + spacing - 1) // spacing)):
        for col in range(max(0, (bounds["minX"] - b["minX"]) // spacing), min(grid["width"], (bounds["maxXExclusive"] - b["minX"] + spacing - 1) // spacing)):
            sample = reader.cell(col, row, names)
            x, z = sample["sampled"]["x"], sample["sampled"]["z"]
            if bounds["minX"] <= x < bounds["maxXExclusive"] and bounds["minZ"] <= z < bounds["maxZExclusive"] and sample["status"] != "missing":
                samples[x, z] = sample
    return samples


def _source_map(inventory):
    from aquifer_behavior import _source_identity
    # Cached model reads can consume no new decoder bytes.
    if (isinstance(inventory, dict) and type(inventory.get("schemaVersion")) is int
            and inventory.get("schemaVersion") == 1
            and inventory.get("recordCount") == 0 and inventory.get("records") == []
            and inventory.get("changedKeys") == 0 and inventory.get("missingKeys") == 0
            and inventory.get("kind") == "source-input-inventory" and inventory.get("scope") == "conservative-batch"
            and inventory.get("identityPolicy") == "sha256-of-exact-decoder-input-bytes-v1"):
        return {}
    return dict(_source_identity(inventory))


def attribution(evidence, generation, model, prepared, analysis):
    checks = []
    def check(name, status, reason=None):
        item = dict(field=name, status=status)
        if reason:
            item["reason"] = reason
        checks.append(item)
    check("referencePolicy", "matched" if evidence.get("sourceReferencePolicyVersion") == REFERENCE_POLICY else "unresolved")
    check("candidatePolicy", "matched" if evidence.get("candidatePolicy") == "mapped-water-band-v1" else "unresolved")
    check("modelReferencePhase", "matched" if evidence.get("modelReferencePhase") == "water-placement-model-reference-v1" else "unresolved")
    expected_clock = dict(tick=evidence.get("tick"), gameTime=evidence.get("gameTime"))
    check("modelReferenceClock", "matched" if evidence.get("modelReferenceClock") == expected_clock else "unresolved")
    check("profile", "matched" if evidence.get("profileMatchesRetained") is True and
          isinstance(evidence.get("profile"), dict) and evidence["profile"] == evidence.get("requestedProfile") else "unresolved")
    check("generationVersion", "unresolved" if evidence.get("generationVersion") is None else "recorded",
          evidence.get("generationVersionPolicy", "No independent generation version was provided"))
    try:
        gen, after = _source_map(generation), _source_map(model)
        changed = [key for key in gen.keys() & after.keys() if gen[key] != after[key]]
        check("generationToModelSources", "different" if changed else "matched" if gen.keys() & after.keys() else "unresolved",
              "Shared decoder input keys compared; model may add source reads, while cached reads add no records.")
        originals = prepared.get("sourceIdentity", {}).get("generationInventories", []) if prepared else []
        if not originals:
            check("previewSources", "unresolved", "Original preview has no stable source byte inventory")
        else:
            previous = {}
            for inventory in originals:
                for key, value in _source_map(inventory).items():
                    if key in previous and previous[key] != value:
                        raise ValueError("Original preview has conflicting source versions")
                    previous[key] = value
            changed = any(gen[key] != value for key, value in previous.items() if key in gen)
            missing = any(key not in gen for key in previous)
            check("previewSources", "different" if changed else "unresolved" if missing or not previous else "matched")
    except (ValueError, KeyError, TypeError) as error:
        check("sourceIdentity", "unresolved", str(error))
    check("previewModelValues", "different" if analysis["counts"]["changedPreviewSamples"] else
          "matched" if analysis["counts"]["comparablePreviewSamples"] else "unresolved")
    return dict(status="unresolved" if any(item["status"] in ("unresolved", "different") for item in checks) else "matched",
                comparisons=checks, limitation="Identity checks describe conservative source batches; no original generation-time block trace is available.")


def _reference(root, path):
    return dict(path=path.relative_to(root).as_posix(), sha256=digest(path))


def write_analysis(output, retained, probe_dir, evidence, request, receipt, result, *, prepared=None, source=None):
    document, original = load_evidence(retained, evidence, request, receipt)
    samples = _preview_samples(source, document["blockBounds"], prepared)
    analysis = analyze_observation(document, preview_samples=samples)
    paths, inventories = [], {}
    for key in ("sourceInventory", "modelSourceInventory"):
        ref = evidence.get(key)
        if isinstance(ref, dict):
            path = verify_reference(retained, ref)
            inventories[key] = read_json(path, max_bytes=32 * 1024 * 1024)
            paths.append(path)
        else:
            inventories[key] = None
    identity = attribution(evidence, inventories["sourceInventory"], inventories["modelSourceInventory"], prepared, analysis)
    columns = probe_dir / "columns.json.gz"
    shutil.copyfile(filesystem_path(original), filesystem_path(columns))
    paths.append(columns)
    joined = probe_dir / "joined-columns.json.gz"
    with filesystem_path(joined).open("xb") as stream:
        with gzip.GzipFile(fileobj=stream, mode="wb", mtime=0) as compressed:
            compressed.write(json.dumps(dict(schemaVersion=1, kind="water-placement-joined-columns-v1",
                                            policyVersion=POLICY_VERSION, blockBounds=document["blockBounds"],
                                            phase=document["phase"], tick=document["tick"], gameTime=document["gameTime"],
                                            columns=analysis["columns"]), separators=(",", ":"), allow_nan=False).encode())
    paths.append(joined)
    b = document["blockBounds"]
    width, height = b["maxXExclusive"] - b["minX"], b["maxZExclusive"] - b["minZ"]
    peak = max([abs(row["waterTopDelta"]) for row in analysis["columns"] if row["waterTopDelta"] is not None] or [1]) or 1
    pixels, deltas = bytearray(), bytearray()
    for row in analysis["columns"]:
        pixels.extend(COLORS[row["agreement"]])
        delta = row["waterTopDelta"]
        if delta is None:
            color = (177, 90, 190, 255)
        else:
            end = (35, 121, 220) if delta > 0 else (210, 90, 40)
            color = tuple(round(238 + (value - 238) * min(1, abs(delta) / peak)) for value in end) + (255,)
        deltas.extend(color)
    maps = (("agreement", pixels, dict(colors={key: list(value) for key, value in COLORS.items()}, units="classification")),
            ("water-top-delta", deltas, dict(symmetricRange=[-peak, peak], units="actual minus mapped block-Y", missingColor="#b15abe")))
    for name, image, legend in maps:
        png, values = probe_dir / (name + ".png"), probe_dir / (name + ".json")
        write_new(filesystem_path(png), rgba_png(width, height, image))
        atomic_json(values, dict(schemaVersion=1, kind="water-placement-" + name, policyVersion=POLICY_VERSION,
                                blockBounds=b, width=width, height=height, orientation="north-up; X east, Z south",
                                **legend, values=[row["agreement" if name == "agreement" else "waterTopDelta"] for row in analysis["columns"]]))
        paths.extend((png, values))
    selected = analysis["topDiscrepancies"][:3] or analysis["columns"][:1]
    transects = probe_dir / "transects.json"
    selected_z = list(dict.fromkeys(row["z"] for row in selected))
    atomic_json(transects, dict(schemaVersion=1, kind="water-placement-transects", policyVersion=POLICY_VERSION,
                               orientation="X east at fixed Z", tick=document["tick"], gameTime=document["gameTime"],
                               transects=[dict(z=z, columns=[row for row in analysis["columns"] if row["z"] == z]) for z in selected_z]))
    paths.append(transects)
    report = probe_dir / "report.html"
    filesystem_path(report).write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Water placement</title>'
        '<style>body{font:16px system-ui;max-width:70rem;margin:2rem auto}img{image-rendering:pixelated;max-width:100%;min-width:320px}</style>'
        '<h1>Water placement</h1><p>' + escape(INTERPRETATION) + '</p><pre>' + escape(json.dumps(analysis["counts"], indent=2))
        + '</pre><p>Attribution: ' + escape(identity["status"]) + '</p><h2>Band agreement</h2><img src="agreement.png" alt="Categorical band agreement">'
        '<p>Orange: missing water; blue: plain water; cyan: flowing water; pale blue: ice; green: waterlogging; purple: unavailable. '
        'Read the <a href="agreement.json">complete category legend</a> for all categories.</p>'
        '<h2>Actual minus mapped water top</h2><img src="water-top-delta.png" alt="Signed water top discrepancy">'
        '<p>Blue positive; orange negative; gray zero; purple unavailable. Only complete observed columns with an eligible band and plain water have a delta.</p>'
        '<p><a href="result.json">Result, denominators and top discrepancies</a> · <a href="joined-columns.json.gz">Joined rows</a> · '
        '<a href="columns.json.gz">Original intervals and scans</a> · <a href="transects.json">Example transects</a></p>'
        '<p>Follow up explicitly with <code>verify --caves</code> for bounded geometry or <code>verify --fluid-ticks N</code> for time-separated fluids. No follow-up was invoked.</p></html>', encoding="utf-8")
    paths.append(report)
    links = [_reference(output, path) for path in paths]
    result.update(status=analysis["status"], policyVersion=POLICY_VERSION, counts=analysis["counts"],
                  attribution=identity, interpretation=INTERPRETATION,
                  sourceReferencePolicyVersion=evidence.get("sourceReferencePolicyVersion"),
                  modelReferencePhase=evidence.get("modelReferencePhase"), modelReferenceClock=evidence.get("modelReferenceClock"),
                  columns=_reference(output, columns), joinedColumns=_reference(output, joined),
                  topDiscrepancies=analysis["topDiscrepancies"], transects=_reference(output, transects),
                  evidence=result.get("evidence", []) + links,
                  countSemantics=dict(expectedWetCells="Eligible shared-policy candidates clipped to dimension; excludes missing columns and unknown model support.",
                                      observedCandidateCells="Observed candidates only; expectedWetCells = observedCandidateCells + unobservedCandidateCells.",
                                      partition="observedCandidateCells = plainWaterCells + waterloggedCells + embeddedWaterCells + iceCells + otherFluidCells + absentCells.",
                                      absentPlainWaterCells="Observed candidates other than plain water; substitutes reported independently.",
                                      belowBandWaterCells="Observed plain water below band; descriptive, no defect claim."),
                  followUps=[dict(flag="--caves", reason="Investigate bed openings with bounded geometry"),
                             dict(flag="--fluid-ticks N", reason="Observe changes across elapsed server ticks")],
                  fields={name: dict(units=units) for name, units in (
                      ("agreement", "classification"), ("expectedWetCells", "voxels"), ("plainWaterCells", "voxels"),
                      ("absentCells", "voxels"), ("waterTopDelta", "block-Y"), ("actualWaterTopY", "block-Y"),
                      ("mappedWaterSurfaceY", "block-Y"), ("bedSupport", "classification"))})
    # Detailed rows live once in the lossless gzip artifact. Keeping query records
    # compact also keeps the maximum accepted scan below the reader's 32 MiB cap.
    query_links = [_reference(output, columns), _reference(output, joined)]
    result["observations"] = [dict(x=row["x"], z=row["z"], recordType="water-placement", worldId=result["worldId"],
                                   phase=result["phase"], clock=result["clock"], evidence=query_links,
                                   values=dict(agreement=row["agreement"], expectedWetCells=row["expectedWetCells"],
                                               plainWaterCells=row["plainWaterCells"], absentCells=row["absentCells"],
                                               waterTopDelta=row["waterTopDelta"], actualWaterTopY=row["actualWaterTopY"],
                                               mappedWaterSurfaceY=(row.get("mapped") or {}).get("mappedWaterSurfaceY"), bedSupport=row["bedSupport"]),
                                   details=dict(joinedColumnIndex=i, originalPreviewMatched=row["preview"] is not None))
                              for i, row in enumerate(analysis["columns"]) if "observed" in row]
    if len(json.dumps(result, indent=2, allow_nan=False).encode("utf-8")) > 32 * 1024 * 1024:
        raise ValueError("Water placement result exceeds the offline reader byte budget")
    return analysis
