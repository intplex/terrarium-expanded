"""Bounded exact endpoint comparison of ordinary Minecraft fluid simulation."""

from __future__ import annotations

import csv
import gzip
from html import escape
import io
import json
import shutil
import zlib
from typing import Any

from preview import atomic_json
from preview_bundle import (
    REGISTRY_ID, _finite_tree, _reject_constant, _unique_object,
    block_bounds, digest, filesystem_path, integer, verify_reference,
)
from raster_png import rgba_png, write_new

POLICY_VERSION = "fluid-updates-v1"
PHASE = "server-post-tick-after-full-v1"
MAX_TICKS = 1200
MAX_COLUMNS = 16_384
MAX_VOXELS = 1_048_576
MAX_COMPRESSED_BYTES = 64 * 1024 * 1024
MAX_DECODED_BYTES = 256 * 1024 * 1024
MAX_ESTIMATED_RETAINED_BYTES = 512 * 1024 * 1024
STATE_FIELDS = ("fluidId", "blockId", "source", "amount", "waterlogged", "falling")
TRANSITIONS = (
    "changed", "newlyWet", "newlyDry", "flowToSource", "sourceToFlow",
    "amountChanged", "fluidReplacement", "fluidIdChanged", "waterlogged",
    "noLongerWaterlogged", "fallingChanged", "blockChanged",
    "outsideMappedBand", "mappedBandUnknown",
)
INTERPRETATION = (
    "Endpoint differences describe observed voxel states only. Elapsed server ticks "
    "are not scheduled fluid update counts. These snapshots cannot establish the "
    "exact sequence, cause, equilibrium, or absence of transient flow. Affected "
    "chunks with interrupted FULL/block-ticking coverage remain unresolved."
)
TRANSITION_SEMANTICS = dict(
    counting="Nonexclusive exact voxel transitions; changed includes retained dry block-ID changes.",
    amountChanged="Both endpoints are wet and their integer fluid amounts differ.",
    fluidReplacement="Both endpoints are wet and their fluid families differ; vanilla source/flow IDs share water or lava families.",
    outsideMappedBand="Complete stable mapped inputs place this changed fluid voxel outside bed < Y <= head; a null head means no mapped water.",
    mappedBandUnknown="Missing mapped support, a missing bed for an applicable head, or changed mapped metadata prevents band attribution.",
    partial="Resolved transition totals exclude interrupted chunks; unresolvedTransitions preserves their observed endpoint differences.",
)


def preflight(bounds, min_y, max_y_exclusive, *, halo_chunks: object = 2) -> dict[str, Any]:
    bounds = block_bounds(bounds)
    lo = integer(min_y, "fluid minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "fluid maximum Y", lo + 1, 32768)
    halo = integer(halo_chunks, "fluid halo chunks", 0, 8)
    columns = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    voxels = columns * (hi - lo)
    # Reserve both immutable snapshots and their run/encoding overhead before
    # launching a server. This limit is independent of the simulation duration.
    estimated = 2 * (voxels * 192 + columns * 1024)
    if (hi - lo > 4096 or columns > MAX_COLUMNS or voxels > MAX_VOXELS
            or estimated > MAX_ESTIMATED_RETAINED_BYTES):
        raise ValueError(
            f"Fluid endpoint observations exceed the pair memory/voxel budget: "
            f"{columns} columns, {voxels} voxels, {estimated} estimated bytes; "
            "choose smaller --block-bounds."
        )
    return dict(
        blockBounds=bounds, minY=lo, maxYExclusive=hi, haloChunks=halo,
        columnCount=columns, voxelCount=voxels,
        estimatedRetainedBytes=estimated, snapshotCount=2,
        tickingTicketRadius=1, additionalFullLoadHaloChunks=1,
        estimatedFullLoadChunks=((bounds["maxXExclusive"] - 1) // 16 - bounds["minX"] // 16 + 1 + 2 * (halo + 1))
        * ((bounds["maxZExclusive"] - 1) // 16 - bounds["minZ"] // 16 + 1 + 2 * (halo + 1)),
        limits=dict(maxTicks=MAX_TICKS, maxColumns=MAX_COLUMNS,
                    maxVoxels=MAX_VOXELS, maxCompressedBytes=MAX_COMPRESSED_BYTES,
                    maxDecodedBytes=MAX_DECODED_BYTES,
                    maxEstimatedRetainedBytes=MAX_ESTIMATED_RETAINED_BYTES),
    )


def _family(identifier):
    if identifier in ("minecraft:water", "minecraft:flowing_water"):
        return "water"
    if identifier in ("minecraft:lava", "minecraft:flowing_lava"):
        return "lava"
    return identifier


def _state(interval):
    if not isinstance(interval, dict) or any(k not in interval for k in STATE_FIELDS):
        raise ValueError("Fluid interval lacks immutable state fields")
    state = {k: interval[k] for k in STATE_FIELDS}
    if not isinstance(state["blockId"], str) or not REGISTRY_ID.fullmatch(state["blockId"]):
        raise ValueError("Fluid interval requires a registered block ID, including dry blocks")
    if type(state["source"]) is not bool or type(state["waterlogged"]) is not bool:
        raise ValueError("Fluid source and waterlogged states must be boolean")
    integer(state["amount"], "fluid amount", 0, 8)
    if state["falling"] is not None and type(state["falling"]) is not bool:
        raise ValueError("Fluid falling state must be boolean or inapplicable null")
    if state["fluidId"] is None:
        if state["source"] or state["amount"] or state["waterlogged"] or state["falling"] is not None:
            raise ValueError("Dry interval contains nonempty fluid state")
    elif (not isinstance(state["fluidId"], str)
          or not REGISTRY_ID.fullmatch(state["fluidId"])
          or state["fluidId"] == "minecraft:empty"
          or state["amount"] < 1 or state["source"] and state["amount"] != 8):
        raise ValueError("Invalid nonempty fluid identity/source/amount")
    if state["waterlogged"] and _family(state["fluidId"]) != "water":
        raise ValueError("Waterlogged interval requires water")
    return state


def decode_observation(document: dict[str, Any]) -> dict[str, Any]:
    if (not isinstance(document, dict) or type(document.get("schemaVersion")) is not int
            or document.get("schemaVersion") != 1
            or document.get("kind") != "fluid-update-columns-v1"
            or document.get("policyVersion") != POLICY_VERSION
            or document.get("phase") != PHASE):
        raise ValueError("Expected fluid-update-columns-v1 at the common end-of-tick phase")
    budget = preflight(document.get("blockBounds"), document.get("minY"),
                       document.get("maxYExclusive"), halo_chunks=document.get("haloChunks"))
    for key in ("columnCount", "voxelCount"):
        if document.get(key) != budget[key]:
            raise ValueError(f"Fluid observation differs from its declared {key}")
    for key in ("tick", "gameTime"):
        integer(document.get(key), f"fluid {key}", 0, (1 << 63) - 1)
    columns = document.get("columns")
    if not isinstance(columns, list) or len(columns) > budget["columnCount"]:
        raise ValueError("Invalid fluid column inventory")
    seen, b = set(), budget["blockBounds"]
    for column in columns:
        if not isinstance(column, dict):
            raise ValueError("Invalid fluid column")
        x = integer(column.get("x"), "fluid X", b["minX"], b["maxXExclusive"] - 1)
        z = integer(column.get("z"), "fluid Z", b["minZ"], b["maxZExclusive"] - 1)
        if (x, z) in seen:
            raise ValueError("Duplicate fluid column")
        seen.add((x, z))
        if type(column.get("waterDataComplete")) is not bool:
            raise ValueError("Fluid column requires explicit mapped-water support")
        for field in ("mappedWaterSurfaceY", "effectiveSolidTopY"):
            if column.get(field) is not None:
                integer(column[field], field, -32768, 32767)
        intervals = column.get("intervals")
        if not isinstance(intervals, list) or len(intervals) > budget["maxYExclusive"] - budget["minY"]:
            raise ValueError("Invalid fluid interval inventory")
        next_y = budget["minY"]
        for interval in intervals:
            if not isinstance(interval, dict):
                raise ValueError("Invalid fluid interval")
            lo = integer(interval.get("minY"), "fluid run minimum", budget["minY"], budget["maxYExclusive"] - 1)
            hi = integer(interval.get("maxYExclusive"), "fluid run maximum", lo + 1, budget["maxYExclusive"])
            if lo < next_y:
                raise ValueError("Fluid intervals overlap or are out of order")
            next_y = hi
            _state(interval)
    return document


def _load(path, expected_sha256=None):
    path = filesystem_path(path)
    if path.stat().st_size > MAX_COMPRESSED_BYTES:
        raise ValueError("Fluid compressed snapshot exceeds its byte budget")
    if expected_sha256 is not None and digest(path) != expected_sha256:
        raise ValueError("Fluid snapshot SHA-256 differs")
    decoder, data = zlib.decompressobj(16 + zlib.MAX_WBITS), bytearray()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            data.extend(decoder.decompress(chunk, MAX_DECODED_BYTES - len(data) + 1))
            if len(data) > MAX_DECODED_BYTES or decoder.unconsumed_tail:
                raise ValueError("Fluid decoded snapshot exceeds its byte budget")
            if decoder.unused_data:
                raise ValueError("Fluid snapshot must contain exactly one gzip stream")
    if not decoder.eof:
        raise ValueError("Fluid snapshot gzip stream is incomplete")
    document = json.loads(data, parse_constant=_reject_constant, object_pairs_hook=_unique_object)
    _finite_tree(document)
    return decode_observation(document), len(data)


def load_observation(path, *, expected_sha256=None):
    return _load(path, expected_sha256)[0]


def _coverage(coverage, document, requested_ticks):
    if not isinstance(coverage, dict) or not isinstance(coverage.get("chunks"), list):
        raise ValueError("Missing per-chunk fluid ticking coverage")
    b, halo = document["blockBounds"], document["haloChunks"]
    expected = {(x, z) for z in range(b["minZ"] // 16 - halo, (b["maxZExclusive"] - 1) // 16 + halo + 1)
                for x in range(b["minX"] // 16 - halo, (b["maxXExclusive"] - 1) // 16 + halo + 1)}
    indexed = {}
    for chunk in coverage["chunks"]:
        if not isinstance(chunk, dict):
            raise ValueError("Invalid fluid ticking chunk")
        coordinate = (integer(chunk.get("x"), "ticking chunk X", -(1 << 27), (1 << 27) - 1),
                      integer(chunk.get("z"), "ticking chunk Z", -(1 << 27), (1 << 27) - 1))
        if coordinate in indexed or coordinate not in expected:
            raise ValueError("Duplicate or unexpected fluid ticking chunk")
        for field in ("complete", "fullThroughout", "blockTickingThroughout"):
            if type(chunk.get(field)) is not bool:
                raise ValueError("Fluid ticking coverage flags must be explicit booleans")
        observed = integer(chunk.get("observedTicks"), "observed ticking callbacks", 0, requested_ticks + 1)
        if observed != requested_ticks + 1:
            raise ValueError("Fluid measurement missed a server-tick callback")
        interruptions = chunk.get("interruptedTicks")
        if not isinstance(interruptions, list) or len(interruptions) > requested_ticks + 1:
            raise ValueError("Invalid fluid interrupted tick inventory")
        for tick in interruptions:
            integer(tick, "interrupted server tick", document["tick"], document["tick"] + requested_ticks)
        if interruptions != sorted(set(interruptions)):
            raise ValueError("Interrupted ticks must be unique and ordered")
        if bool(interruptions) != (not (chunk["fullThroughout"] and chunk["blockTickingThroughout"])):
            raise ValueError("Fluid interruption ticks contradict FULL/block-ticking coverage flags")
        complete = (observed == requested_ticks + 1 and not interruptions
                    and chunk["fullThroughout"] and chunk["blockTickingThroughout"])
        if chunk["complete"] != complete:
            raise ValueError("Fluid coverage completeness differs from tick accounting")
        indexed[coordinate] = chunk
    if set(indexed) != expected:
        raise ValueError("Fluid ticking coverage differs from the declared footprint and halo")
    return indexed


def _validate_pair(initial, final, requested_ticks, coverage):
    integer(requested_ticks, "requested fluid ticks", 1, MAX_TICKS)
    decode_observation(initial)
    decode_observation(final)
    for key in ("blockBounds", "minY", "maxYExclusive", "haloChunks", "columnCount", "voxelCount"):
        if initial[key] != final[key]:
            raise ValueError(f"Fluid endpoints differ in {key}")
    if final["tick"] - initial["tick"] != requested_ticks or final["gameTime"] - initial["gameTime"] != requested_ticks:
        raise ValueError("Fluid endpoints have an incorrect server-tick/game-time interval")
    return _coverage(coverage, initial, requested_ticks)


def load_evidence(retained, evidence, request, receipt):
    if (not isinstance(evidence, dict) or type(evidence.get("schemaVersion")) is not int
            or evidence.get("schemaVersion") != 1
            or evidence.get("kind") != "fluid-updates-evidence"
            or evidence.get("policyVersion") != POLICY_VERSION):
        raise ValueError("Unsupported fluid endpoint capture evidence")
    budget = request["fluidUpdates"]
    for key in ("blockBounds", "minY", "maxYExclusive", "columnCount", "voxelCount", "haloChunks"):
        if evidence.get(key) != budget[key]:
            raise ValueError(f"Fluid capture differs from preflight: {key}")
    for key in ("phase", "tick", "gameTime"):
        if evidence.get(key) != receipt[key]:
            raise ValueError(f"Fluid initial capture differs from common snapshot: {key}")
    requested = integer(request.get("fluidTicks"), "requested fluid ticks", 1, MAX_TICKS)
    for key in ("requestedTickDelta", "actualTickDelta"):
        integer(evidence.get(key), key, 1, MAX_TICKS)
    for key in ("initialTick", "finalTick", "initialGameTime", "finalGameTime"):
        integer(evidence.get(key), key, 0, (1 << 63) - 1)
    if evidence.get("requestedTickDelta") != requested or evidence.get("actualTickDelta") != requested:
        raise ValueError("Fluid capture did not measure the exact requested server tick interval")
    snapshots, paths = {}, {}
    for label in ("initial", "final"):
        references = evidence.get("snapshots")
        ref = references.get(label) if isinstance(references, dict) else None
        if not isinstance(ref, dict) or ref.get("path") != f"verification/fluid-updates/{label}.json.gz":
            raise ValueError(f"Fluid evidence requires the retained {label} snapshot")
        integer(ref.get("bytes"), "fluid compressed bytes", 1, MAX_COMPRESSED_BYTES)
        integer(ref.get("decodedBytes"), "fluid decoded bytes", 1, MAX_DECODED_BYTES)
        path = verify_reference(retained, ref)
        if filesystem_path(path).stat().st_size != ref["bytes"]:
            raise ValueError("Fluid snapshot compressed length differs")
        document, size = _load(path, ref["sha256"])
        if size != ref["decodedBytes"]:
            raise ValueError("Fluid snapshot decoded length differs")
        for key in ("phase", "blockBounds", "minY", "maxYExclusive", "columnCount", "voxelCount", "haloChunks"):
            if document.get(key) != evidence.get(key):
                raise ValueError(f"Fluid snapshot differs from its capture metadata: {key}")
        for key, field in (("tick", label + "Tick"), ("gameTime", label + "GameTime")):
            if document[key] != evidence.get(field):
                raise ValueError(f"Fluid snapshot clock differs from capture metadata: {field}")
        snapshots[label], paths[label] = document, path
    if snapshots["initial"]["tick"] != receipt["tick"] or snapshots["initial"]["gameTime"] != receipt["gameTime"]:
        raise ValueError("Fluid initial snapshot clock differs from the common phase")
    _validate_pair(snapshots["initial"], snapshots["final"], requested, evidence.get("coverage"))
    return snapshots["initial"], snapshots["final"], paths


def _spans(a, b):
    """Join overlapping observed ranges; an interval gap never means dry."""
    i = j = 0
    while i < len(a) and j < len(b):
        left, right = a[i], b[j]
        lo, hi = max(left["minY"], right["minY"]), min(left["maxYExclusive"], right["maxYExclusive"])
        if lo < hi:
            yield lo, hi, _state(left), _state(right)
        if left["maxYExclusive"] <= right["maxYExclusive"]:
            i += 1
        else:
            j += 1


def _mapped_band(column, y):
    if not column["waterDataComplete"]:
        return None
    head = column.get("mappedWaterSurfaceY")
    if head is None:
        return False
    bed = column.get("effectiveSolidTopY")
    return None if bed is None else bed < y <= head


def _changes(a, b, before, after, y):
    wet_a, wet_b = a["fluidId"] is not None, b["fluidId"] is not None
    mapped_a, mapped_b = _mapped_band(before, y), _mapped_band(after, y)
    same_band = all(before.get(k) == after.get(k) for k in ("mappedWaterSurfaceY", "effectiveSolidTopY", "waterDataComplete"))
    flags = dict(
        changed=True, newlyWet=not wet_a and wet_b, newlyDry=wet_a and not wet_b,
        flowToSource=wet_a and wet_b and not a["source"] and b["source"] and _family(a["fluidId"]) == _family(b["fluidId"]),
        sourceToFlow=wet_a and wet_b and a["source"] and not b["source"] and _family(a["fluidId"]) == _family(b["fluidId"]),
        amountChanged=wet_a and wet_b and a["amount"] != b["amount"],
        fluidReplacement=wet_a and wet_b and _family(a["fluidId"]) != _family(b["fluidId"]),
        fluidIdChanged=wet_a and wet_b and a["fluidId"] != b["fluidId"],
        waterlogged=not a["waterlogged"] and b["waterlogged"],
        noLongerWaterlogged=a["waterlogged"] and not b["waterlogged"],
        fallingChanged=a["falling"] != b["falling"], blockChanged=a["blockId"] != b["blockId"],
        outsideMappedBand=(wet_a or wet_b) and same_band and mapped_a is False and mapped_b is False,
        mappedBandUnknown=(wet_a or wet_b) and (not same_band or mapped_a is None or mapped_b is None),
    )
    return [name for name in TRANSITIONS if flags[name]]


def compare_observations(initial, final, *, requested_ticks, coverage) -> dict[str, Any]:
    chunks = _validate_pair(initial, final, requested_ticks, coverage)
    before = {(c["x"], c["z"]): c for c in initial["columns"]}
    after = {(c["x"], c["z"]): c for c in final["columns"]}
    totals, unresolved = ({name: 0 for name in TRANSITIONS} for _ in range(2))
    paired = resolved = changed = 0
    records, columns = [], []
    bounds = initial["blockBounds"]
    for z in range(bounds["minZ"], bounds["maxZExclusive"]):
        for x in range(bounds["minX"], bounds["maxXExclusive"]):
            a, b = before.get((x, z)), after.get((x, z))
            eligible = chunks[(x // 16, z // 16)]["complete"]
            observed, delta, count = 0, 0, 0
            if a is not None and b is not None:
                for lo, hi, old, new in _spans(a["intervals"], b["intervals"]):
                    length = hi - lo
                    paired += length
                    observed += length
                    if eligible:
                        resolved += length
                    delta += length * (int(new["fluidId"] is not None) - int(old["fluidId"] is not None))
                    if old == new:
                        continue
                    changed += length
                    count += length
                    for y in range(lo, hi):
                        changes = _changes(old, new, a, b, y)
                        destination = totals if eligible else unresolved
                        for name in changes:
                            destination[name] += 1
                        records.append(dict(x=x, y=y, z=z, before=old, after=new,
                                            transitions=changes, coverage="complete" if eligible else "unresolved"))
            full_column = observed == initial["maxYExclusive"] - initial["minY"]
            columns.append(dict(x=x, z=z, pairedVoxels=observed, changedVoxels=count,
                                complete=eligible and full_column,
                                wetCellDelta=delta if eligible and full_column else None,
                                observedWetCellDelta=delta))
    return dict(
        schemaVersion=1, kind="fluid-update-comparison", policyVersion=POLICY_VERSION,
        status="complete" if resolved == initial["voxelCount"] and all(c["complete"] for c in chunks.values()) else "partial", interpretation=INTERPRETATION,
        blockBounds=bounds, minY=initial["minY"], maxYExclusive=initial["maxYExclusive"],
        requestedTickDelta=requested_ticks, actualTickDelta=final["tick"] - initial["tick"],
        initialTick=initial["tick"], finalTick=final["tick"],
        initialGameTime=initial["gameTime"], finalGameTime=final["gameTime"],
        coverage=dict(plannedVoxels=initial["voxelCount"], pairedEndpointVoxels=paired,
                      resolvedVoxels=resolved, unresolvedVoxels=initial["voxelCount"] - resolved,
                      unobservedVoxels=initial["voxelCount"] - paired,
                      completeChunks=sum(c["complete"] for c in chunks.values()),
                      requestedChunks=len(chunks), chunks=list(chunks.values())),
        transitions=totals, unresolvedTransitions=unresolved, transitionSemantics=TRANSITION_SEMANTICS,
        counts=dict(changedEndpointVoxels=changed, unchangedEndpointVoxels=paired - changed,
                    resolvedChangedVoxels=totals["changed"], unresolvedChangedVoxels=unresolved["changed"]),
        columns=columns, changes=records,
    )


def _reference(root, path):
    return dict(path=path.relative_to(root).as_posix(), sha256=digest(path))


def _json_gzip(path, document):
    # Streaming avoids a second full serialized copy of the exact coordinate
    # inventory while both endpoint documents are still retained in memory.
    decoded = 0
    with filesystem_path(path).open("xb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as stream:
        encoder = json.JSONEncoder(sort_keys=True, separators=(",", ":"), allow_nan=False)
        for text in encoder.iterencode(document):
            content = text.encode("utf-8")
            decoded += len(content)
            if decoded > MAX_DECODED_BYTES:
                raise ValueError("Fluid derived coordinate records exceed the decoded byte budget")
            stream.write(content)
    if filesystem_path(path).stat().st_size > MAX_COMPRESSED_BYTES:
        raise ValueError("Fluid derived coordinate records exceed the compressed byte budget")


def write_analysis(output, retained, probe_dir, evidence, request, receipt, result):
    """Pin snapshots, derive exact changes and publish a signed column map."""
    initial, final, sources = load_evidence(retained, evidence, request, receipt)
    analysis = compare_observations(initial, final, requested_ticks=request["fluidTicks"], coverage=evidence["coverage"])
    paths, snapshots = [], {}
    for label, source in sources.items():
        path = probe_dir / (label + ".json.gz")
        with filesystem_path(path).open("xb") as target, filesystem_path(source).open("rb") as stream:
            shutil.copyfileobj(stream, target)
        if digest(path) != evidence["snapshots"][label]["sha256"]:
            raise ValueError("Fluid snapshot changed during publication")
        paths.append(path)
        snapshots[label] = _reference(output, path)
    changes_path = probe_dir / "changes.json.gz"
    _json_gzip(changes_path, dict(schemaVersion=1, kind="fluid-update-coordinate-changes", policyVersion=POLICY_VERSION,
                                initialTick=initial["tick"], finalTick=final["tick"], changes=analysis["changes"]))
    paths.append(changes_path)
    csv_path = probe_dir / "changes.csv.gz"
    with filesystem_path(csv_path).open("xb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as zipped:
        with io.TextIOWrapper(zipped, encoding="utf-8", newline="") as text:
            writer = csv.writer(text)
            writer.writerow(["x", "y", "z", "coverage", "transitions"] + [side + "." + key for side in ("before", "after") for key in STATE_FIELDS])
            for row in analysis["changes"]:
                writer.writerow([row["x"], row["y"], row["z"], row["coverage"], ";".join(row["transitions"])] +
                                [row[side][key] for side in ("before", "after") for key in STATE_FIELDS])
    paths.append(csv_path)
    bounds = initial["blockBounds"]
    width, height = bounds["maxXExclusive"] - bounds["minX"], bounds["maxZExclusive"] - bounds["minZ"]
    peak = max([abs(row["wetCellDelta"]) for row in analysis["columns"] if row["wetCellDelta"] is not None] or [1]) or 1
    pixels = bytearray()
    for row in analysis["columns"]:
        delta = row["wetCellDelta"]
        if delta is None:
            color = (177, 90, 190, 255)
        elif delta == 0:
            color = (238, 238, 238, 255)
        else:
            fraction = min(1.0, abs(delta) / peak)
            endpoint = (35, 121, 220) if delta > 0 else (210, 90, 40)
            color = tuple(round(238 + (value - 238) * fraction) for value in endpoint) + (255,)
        pixels.extend(color)
    image = probe_dir / "wet-cell-change.png"
    write_new(filesystem_path(image), rgba_png(width, height, pixels))
    paths.append(image)
    values = probe_dir / "wet-cell-change.json"
    atomic_json(values, dict(schemaVersion=1, kind="fluid-update-wet-cell-map", policyVersion=POLICY_VERSION,
                            blockBounds=bounds, width=width, height=height, units="final minus initial wet voxels per column",
                            orientation="north-up; X east, Z south", symmetricRange=[-peak, peak],
                            colors=dict(positive="#2379dc", negative="#d25a28", zero="#eeeeee", unresolved="#b15abe"),
                            columns=analysis["columns"]))
    paths.append(values)
    report = probe_dir / "report.html"
    filesystem_path(report).write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Fluid updates</title>'
        '<style>body{font:16px system-ui;max-width:70rem;margin:2rem auto}img{image-rendering:pixelated;max-width:100%;min-width:320px}</style>'
        '<h1>Fluid updates</h1><p>' + escape(INTERPRETATION) + '</p><p>'
        + escape(str(analysis["actualTickDelta"])) + ' elapsed server ticks; '
        + escape(str(analysis["counts"]["changedEndpointVoxels"])) + ' observed changed endpoint voxels.</p>'
        '<img src="wet-cell-change.png" alt="Signed wet-cell count change, north up">'
        '<p>Blue: more wet cells; orange: fewer; gray: zero net change; purple: unresolved coverage. '
        'Zero net change can include fluid replacements and motion.</p>'
        '<p><a href="wet-cell-change.json">Exact per-column values</a> · '
        '<a href="changes.csv.gz">Exact changed coordinates (gzip CSV)</a> · '
        '<a href="changes.json.gz">Lossless changes</a> · <a href="initial.json.gz">Initial snapshot</a> · '
        '<a href="final.json.gz">Final snapshot</a> · <a href="result.json">Result</a></p></html>', encoding="utf-8")
    paths.append(report)
    links = [_reference(output, path) for path in paths]
    result.update(
        status=analysis["status"], policyVersion=POLICY_VERSION,
        requestedTickDelta=analysis["requestedTickDelta"], actualTickDelta=analysis["actualTickDelta"],
        initialTick=analysis["initialTick"], finalTick=analysis["finalTick"],
        initialGameTime=analysis["initialGameTime"], finalGameTime=analysis["finalGameTime"],
        coverage=analysis["coverage"], transitions=analysis["transitions"],
        unresolvedTransitions=analysis["unresolvedTransitions"], counts=analysis["counts"],
        transitionSemantics=analysis["transitionSemantics"],
        interpretation=INTERPRETATION, snapshots=snapshots,
        changes=_reference(output, changes_path), map=_reference(output, values),
        evidence=result.get("evidence", []) + links,
        fields=dict(wetCellDelta=dict(units="voxels"), changedVoxels=dict(units="voxels"),
                    coverage=dict(units="classification")),
    )
    clock = dict(startTick=initial["tick"], endTick=final["tick"],
                 startGameTime=initial["gameTime"], endGameTime=final["gameTime"])
    result["observations"] = [dict(x=row["x"], z=row["z"], recordType="fluid-interval", worldId=result["worldId"],
                                   phase=result["phase"], clock=clock,
                                   values=dict(wetCellDelta=row["wetCellDelta"], changedVoxels=row["changedVoxels"],
                                               coverage="complete" if row["complete"] else "unresolved"),
                                   details=dict(pairedVoxels=row["pairedVoxels"], observedWetCellDelta=row["observedWetCellDelta"]),
                                   evidence=links) for row in analysis["columns"]]
    return analysis
