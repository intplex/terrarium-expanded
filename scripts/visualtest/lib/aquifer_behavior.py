"""Bounded, read-only comparison of two pre-probe aquifer fluid observations.

Direction is always enabled minus disabled. Missing runs never mean dry cells.
This experiment has a narrowly scoped identity policy of its own; it does not
relax the ordinary identical-input preview comparison.
"""

from __future__ import annotations

from copy import deepcopy
import gzip
import json
from pathlib import Path
from urllib.parse import urlsplit
import zlib
from typing import Any

from preview_bundle import (
    REGISTRY_ID,
    SHA256,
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

POLICY_VERSION = "aquifer-fluid-intervals-v1"
PHASE = "server-post-tick-after-full-v1"
MAX_VOXELS = 4_194_304
MAX_COLUMNS = 16_384
MAX_COMPRESSED_BYTES = 64 * 1024 * 1024
MAX_DECODED_BYTES = 256 * 1024 * 1024
PRESET_PATH = "data/terrarium_expanded/worldgen/world_preset/earth.json"
PATCH_PATH = (
    "/dimensions/minecraft:overworld/generator/biome_source/generation/aquifers"
)
METRICS = (
    "dry",
    "wet",
    "water",
    "lava",
    "otherFluid",
    "waterlogged",
    "flowing",
    "source",
    "waterSource",
    "waterFlowing",
    "lavaSource",
    "lavaFlowing",
)
RELATIONS = ("below", "at", "above")
DRY = {
    "fluidId": None,
    "blockId": None,
    "source": False,
    "amount": 0,
    "waterlogged": False,
}


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def preflight(bounds, min_y, max_y_exclusive) -> dict[str, Any]:
    bounds = block_bounds(bounds)
    lo = integer(min_y, "aquifer minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "aquifer maximum Y", lo + 1, 32768)
    columns = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    voxels = columns * (hi - lo)
    if hi - lo > 4096 or columns > MAX_COLUMNS or voxels > MAX_VOXELS:
        raise ValueError(
            f"Aquifer observation exceeds its pre-generation budget: {columns} columns, {voxels} voxels; "
            "choose smaller --block-bounds (at most 16384 columns and 4194304 scored voxels)."
        )
    return dict(
        blockBounds=bounds,
        minY=lo,
        maxYExclusive=hi,
        columnCount=columns,
        voxelCount=voxels,
        limits=dict(
            maxVoxels=MAX_VOXELS,
            maxColumns=MAX_COLUMNS,
            maxCompressedBytes=MAX_COMPRESSED_BYTES,
            maxDecodedBytes=MAX_DECODED_BYTES,
        ),
    )


def effective_mode(preset):
    generation = preset["dimensions"]["minecraft:overworld"]["generator"][
        "biome_source"
    ]["generation"]
    for field in ("aquifers", "lava_aquifers"):
        if type(generation.get(field)) is not bool:
            raise ValueError(f"Resolved preset requires boolean generation.{field}")
    return (
        "off"
        if not generation["aquifers"]
        else "water_and_lava" if generation["lava_aquifers"] else "water_only"
    )


def _source_identity(inventory):
    # Generation and the later read-only modeled-bed sampling have separate
    # inventories. Neither phase may borrow identity from the other.
    if isinstance(inventory, dict) and set(inventory) == {"generation", "model"}:
        model = inventory["model"]
        # All model reads can hit snapshots already observed during generation.
        # An explicitly empty model scope is not a missing generation identity.
        if (
            isinstance(model, dict)
            and type(model.get("schemaVersion")) is int
            and model.get("schemaVersion") == 1
            and model.get("kind") == "source-input-inventory"
            and model.get("scope") == "conservative-batch"
            and model.get("identityPolicy") == "sha256-of-exact-decoder-input-bytes-v1"
            and model.get("records") == []
            and model.get("recordCount") == 0
            and model.get("changedKeys") == 0
            and model.get("missingKeys") == 0
            and model.get("stableBatchIdentity") is False
        ):
            return [
                ("generation", _source_identity(inventory["generation"])),
                ("model", []),
            ]
        return [
            (phase, _source_identity(inventory[phase]))
            for phase in ("generation", "model")
        ]
    if (
        not isinstance(inventory, dict)
        or type(inventory.get("schemaVersion")) is not int
        or inventory.get("schemaVersion") != 1
        or inventory.get("kind") != "source-input-inventory"
        or inventory.get("scope") != "conservative-batch"
        or inventory.get("identityPolicy") != "sha256-of-exact-decoder-input-bytes-v1"
        or inventory.get("stableBatchIdentity") is not True
        or inventory.get("changedKeys") != 0
        or inventory.get("missingKeys") != 0
    ):
        raise ValueError("Missing or unstable consumed source byte identities")
    records = inventory.get("records")
    if (
        not isinstance(records, list)
        or not 1 <= len(records) <= 65536
        or inventory.get("recordCount") != len(records)
    ):
        raise ValueError("Missing or invalid consumed source records")
    result = {}
    for record in records:
        if not isinstance(record, dict) or any(
            not isinstance(record.get(k), str) or not record[k]
            for k in ("dataset", "provider", "resource")
        ):
            raise ValueError("Consumed source requires dataset, provider and resource")
        provider = urlsplit(record["provider"])
        if (
            record["provider"] == "unavailable"
            or provider.username
            or provider.password
            or provider.query
            or provider.fragment
        ):
            raise ValueError(
                "Consumed source provider is unavailable or contains credentials"
            )
        zoom = integer(record.get("zoom"), "source zoom", -1, 30)
        versions = record.get("versions")
        if (
            record.get("outcomes") != ["decoded"]
            or record.get("changedBytes") is not False
            or not isinstance(versions, list)
            or len(versions) != 1
            or not isinstance(versions[0], dict)
            or not SHA256.fullmatch(str(versions[0].get("sha256", "")))
        ):
            raise ValueError(
                "Consumed source is missing, changed or lacks decoder byte identity"
            )
        version = versions[0]
        integer(version.get("bytes"), "source bytes", 0, (1 << 63) - 1)
        integer(record.get("observations"), "source observations", 1, (1 << 63) - 1)
        key = (record["dataset"], record["provider"], zoom, record["resource"])
        if key in result:
            raise ValueError("Duplicate consumed source key")
        result[key] = (version["sha256"], version["bytes"])
    return sorted(result.items())


def _coverage(footprint):
    if not isinstance(footprint, dict) or footprint.get("complete") is not True:
        raise ValueError("Missing indexed FULL footprint")
    chunks = footprint.get("chunks")
    if not isinstance(chunks, list) or not chunks or len(chunks) > 65536:
        raise ValueError("Missing indexed FULL chunks")
    indexed = set()
    for chunk in chunks:
        if (
            not isinstance(chunk, dict)
            or chunk.get("complete") is not True
            or chunk.get("generation_failed") is not False
        ):
            raise ValueError("A requested chunk was not FULL")
        coordinate = (
            integer(chunk.get("x"), "FULL X", -(1 << 27), (1 << 27) - 1),
            integer(chunk.get("z"), "FULL Z", -(1 << 27), (1 << 27) - 1),
        )
        if coordinate in indexed:
            raise ValueError("Duplicate indexed FULL chunk")
        indexed.add(coordinate)
    if any(
        footprint.get(k) != len(indexed)
        for k in ("requested_chunk_count", "completed_chunk_count")
    ):
        raise ValueError("FULL chunk counts differ from their index")
    return sorted(indexed)


def _packs(packs):
    if not isinstance(packs, list) or not packs or len(packs) > 256:
        raise ValueError("Missing ordered pack contents")
    ids, result = set(), []
    for pack in packs:
        if (
            not isinstance(pack, dict)
            or not isinstance(pack.get("id"), str)
            or not pack["id"]
            or pack["id"] in ids
        ):
            raise ValueError("Invalid or duplicate ordered pack identity")
        ids.add(pack["id"])
        files = pack.get("files")
        if not isinstance(files, dict) or not files or len(files) > 65536:
            raise ValueError("Missing pack content byte identities")
        for name, sha in files.items():
            if (
                not isinstance(name, str)
                or name.startswith(("/", "\\"))
                or "\\" in name
                or any(p in ("", ".", "..") for p in name.split("/"))
                or ":" in name
                or not SHA256.fullmatch(str(sha))
            ):
                raise ValueError("Invalid pack content path or byte identity")
        result.append((pack["id"], files))
    return result


def compare_identities(primary, control) -> dict[str, Any]:
    """Explain every controlled-input mismatch; only the aquifer boolean may differ."""
    comparisons = []

    def check(field, operation):
        try:
            matched = operation()
            reason = None if matched else f"Paired {field} differ"
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
            matched, reason = False, str(error)
        record = dict(field=field, status="matched" if matched else "mismatched")
        if reason:
            record["reason"] = reason
        comparisons.append(record)

    def same(field):
        if (
            field not in primary
            or field not in control
            or primary[field] in (None, {}, [])
        ):
            raise ValueError(f"Missing paired {field} identity")
        return _encoded(primary[field]) == _encoded(control[field])

    def preset_check():
        a, b = primary["preset"], deepcopy(control["preset"])
        effective_mode(a)
        effective_mode(b)
        ag = a["dimensions"]["minecraft:overworld"]["generator"]["biome_source"][
            "generation"
        ]
        bg = b["dimensions"]["minecraft:overworld"]["generator"]["biome_source"][
            "generation"
        ]
        if ag["aquifers"] is bg["aquifers"]:
            raise ValueError("Control does not invert generation.aquifers")
        bg["aquifers"] = ag["aquifers"]
        return _encoded(a) == _encoded(b)

    check("preset", preset_check)
    for field in ("seed", "runtime", "region", "resources"):
        check(field, lambda field=field: same(field))
    check(
        "sourceIdentity",
        lambda: _source_identity(primary.get("sourceIdentity"))
        == _source_identity(control.get("sourceIdentity")),
    )
    check(
        "footprint",
        lambda: _coverage(primary.get("footprint"))
        == _coverage(control.get("footprint")),
    )

    def pack_check():
        a, b = _packs(primary.get("packs")), _packs(control.get("packs"))
        if [p[0] for p in a] != [p[0] for p in b]:
            raise ValueError("Loaded pack priority differs")
        changed = []
        for (identifier, af), (_, bf) in zip(a, b, strict=True):
            if af.keys() != bf.keys():
                raise ValueError(f"Pack {identifier} file inventory differs")
            for path in af:
                if af[path] != bf[path]:
                    if path != PRESET_PATH:
                        raise ValueError(
                            f"Unexpected changed pack file {identifier}/{path}"
                        )
                    changed.append((identifier, path))
        if len(changed) != 1:
            raise ValueError("Expected exactly one changed Earth preset pack resource")
        return True

    check("packs", pack_check)
    patch: dict[str, Any] = dict(op="replace", path=PATCH_PATH)
    try:
        patch.update(
            before=effective_mode(primary["preset"]) != "off",
            after=effective_mode(control["preset"]) != "off",
        )
    except (ValueError, KeyError, TypeError):
        pass
    controlled = all(c["status"] == "matched" for c in comparisons)
    return dict(
        controlled=controlled,
        status="matched" if controlled else "mismatched",
        comparisons=comparisons,
        expectedPatch=patch,
        scope="Matching stable decoder inputs establish the observed conservative batches only; unobserved bytes and individual fluid ticking ages remain unknown.",
    )


def _state(interval):
    if not isinstance(interval, dict):
        raise ValueError("Invalid aquifer interval")
    state: dict[str, Any] = {key: interval.get(key) for key in DRY}
    if type(state["source"]) is not bool or type(state["waterlogged"]) is not bool:
        raise ValueError("Aquifer interval lacks source/waterlogged state")
    integer(state["amount"], "fluid amount", 0, 8)
    if state["fluidId"] is None:
        if state != DRY:
            raise ValueError("Dry interval contains fluid evidence")
    else:
        if any(
            not isinstance(state[k], str) or not REGISTRY_ID.fullmatch(state[k])
            for k in ("fluidId", "blockId")
        ):
            raise ValueError("Fluid interval requires registered fluid and block IDs")
        if (
            state["fluidId"] == "minecraft:empty"
            or state["amount"] < 1
            or state["source"]
            and state["amount"] != 8
        ):
            raise ValueError("Fluid interval has an inconsistent source/amount")
        if state["waterlogged"] and state["fluidId"] not in (
            "minecraft:water",
            "minecraft:flowing_water",
        ):
            raise ValueError("Waterlogged interval requires water")
    return state


def decode_observation(document):
    if (
        not isinstance(document, dict)
        or type(document.get("schemaVersion")) is not int
        or document.get("schemaVersion") != 1
        or document.get("kind") != "aquifer-fluid-columns-v1"
        or document.get("policyVersion") != POLICY_VERSION
        or document.get("phase") != PHASE
    ):
        raise ValueError(
            "Expected an aquifer-fluid-columns-v1 observation at the common phase"
        )
    budget = preflight(
        document.get("blockBounds"), document.get("minY"), document.get("maxYExclusive")
    )
    for field in ("columnCount", "voxelCount"):
        if document.get(field) != budget[field]:
            raise ValueError(f"Aquifer observation differs from its declared {field}")
    for field in ("tick", "gameTime"):
        integer(document.get(field), f"aquifer {field}", 0, (1 << 63) - 1)
    integer(document.get("haloChunks"), "aquifer halo", 0, 8)
    if document.get("effectiveMode") not in ("off", "water_only", "water_and_lava"):
        raise ValueError("Unknown effective aquifer mode")
    columns = document.get("columns")
    if not isinstance(columns, list) or len(columns) > budget["columnCount"]:
        raise ValueError("Invalid aquifer column inventory")
    positions = set()
    b = budget["blockBounds"]
    for column in columns:
        if not isinstance(column, dict):
            raise ValueError("Invalid aquifer column")
        x = integer(column.get("x"), "aquifer X", b["minX"], b["maxXExclusive"] - 1)
        z = integer(column.get("z"), "aquifer Z", b["minZ"], b["maxZExclusive"] - 1)
        if (x, z) in positions:
            raise ValueError("Duplicate aquifer column")
        positions.add((x, z))
        if column.get("effectiveSolidTopY") is not None:
            integer(column["effectiveSolidTopY"], "modeled bed", -32768, 32767)
        intervals = column.get("intervals")
        if (
            not isinstance(intervals, list)
            or len(intervals) > budget["maxYExclusive"] - budget["minY"]
        ):
            raise ValueError("Invalid aquifer fluid intervals")
        next_y = budget["minY"]
        for interval in intervals:
            if not isinstance(interval, dict):
                raise ValueError("Invalid aquifer fluid interval")
            lo = integer(
                interval.get("minY"),
                "fluid minimum Y",
                budget["minY"],
                budget["maxYExclusive"] - 1,
            )
            hi = integer(
                interval.get("maxYExclusive"),
                "fluid maximum Y",
                lo + 1,
                budget["maxYExclusive"],
            )
            if lo < next_y:
                raise ValueError("Aquifer intervals overlap or are out of order")
            next_y = hi
            _state(interval)
    return document


def _load_observation(path, expected_sha256):
    """Read exactly one bounded gzip stream and validate half-open observations."""
    path = filesystem_path(path)
    if expected_sha256 is not None and digest(path) != expected_sha256:
        raise ValueError("Aquifer observation SHA-256 differs")
    if path.stat().st_size > MAX_COMPRESSED_BYTES:
        raise ValueError("Aquifer compressed observation exceeds its byte budget")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    content = bytearray()
    with path.open("rb") as stream:
        while data := stream.read(1024 * 1024):
            content.extend(
                decoder.decompress(data, MAX_DECODED_BYTES - len(content) + 1)
            )
            if len(content) > MAX_DECODED_BYTES or decoder.unconsumed_tail:
                raise ValueError("Aquifer decoded observation exceeds its byte budget")
            if decoder.unused_data:
                raise ValueError(
                    "Aquifer observation must contain exactly one gzip stream"
                )
    if not decoder.eof:
        raise ValueError("Aquifer observation gzip stream is incomplete")
    document = json.loads(
        content, parse_constant=_reject_constant, object_pairs_hook=_unique_object
    )
    _finite_tree(document)
    decode_observation(document)
    return document, len(content)


def load_observation(path, *, expected_sha256=None):
    """Read exactly one bounded gzip stream and validate half-open observations."""
    return _load_observation(path, expected_sha256)[0]


def load_evidence(retained, evidence, request, receipt):
    """Pin encoded columns to their capture receipt and pre-generation budget."""
    if (
        not isinstance(evidence, dict)
        or type(evidence.get("schemaVersion")) is not int
        or evidence.get("schemaVersion") != 1
        or evidence.get("kind") != "aquifer-fluid-evidence"
        or evidence.get("policyVersion") != POLICY_VERSION
    ):
        raise ValueError("Unsupported aquifer evidence")
    budget = request["aquifers"]
    for key in ("blockBounds", "minY", "maxYExclusive", "columnCount", "voxelCount"):
        if evidence.get(key) != budget[key]:
            raise ValueError(f"Aquifer capture differs from preflight: {key}")
    for key in ("phase", "tick", "gameTime", "haloChunks"):
        expected = request[key] if key == "haloChunks" else receipt[key]
        if evidence.get(key) != expected:
            raise ValueError(f"Aquifer capture differs from observation receipt: {key}")
    reference = evidence.get("columns")
    if (
        not isinstance(reference, dict)
        or reference.get("path") != "verification/aquifers/columns.json.gz"
    ):
        raise ValueError("Aquifer evidence is missing exact fluid intervals")
    path = verify_reference(retained, reference)
    integer(reference.get("bytes"), "aquifer compressed bytes", 1, MAX_COMPRESSED_BYTES)
    integer(
        reference.get("decodedBytes"), "aquifer decoded bytes", 1, MAX_DECODED_BYTES
    )
    if filesystem_path(path).stat().st_size != reference["bytes"]:
        raise ValueError("Aquifer compressed byte length differs")
    document, decoded_length = _load_observation(path, reference["sha256"])
    if decoded_length != reference["decodedBytes"]:
        raise ValueError("Aquifer decoded byte length differs")
    for key in (
        "blockBounds",
        "minY",
        "maxYExclusive",
        "columnCount",
        "voxelCount",
        "phase",
        "tick",
        "gameTime",
        "haloChunks",
        "effectiveMode",
    ):
        if document.get(key) != evidence.get(key):
            raise ValueError(
                f"Aquifer column header differs from capture evidence: {key}"
            )
    return document


def _metrics(state):
    fluid = state["fluidId"]
    water = fluid in ("minecraft:water", "minecraft:flowing_water")
    lava = fluid in ("minecraft:lava", "minecraft:flowing_lava")
    wet, source = fluid is not None, state["source"]
    return dict(
        dry=not wet,
        wet=wet,
        water=water,
        lava=lava,
        otherFluid=wet and not water and not lava,
        waterlogged=state["waterlogged"],
        flowing=wet and not source,
        source=source,
        waterSource=water and source,
        waterFlowing=water and not source,
        lavaSource=lava and source,
        lavaFlowing=lava and not source,
    )


def _empty_counts():
    return {metric: 0 for metric in METRICS}


def compare_observations(
    primary, control, *, primary_identity=None, control_identity=None
):
    """Join exact span boundaries; gaps and missing beds are excluded explicitly."""
    decode_observation(primary)
    decode_observation(control)
    if any(
        primary[k] != control[k]
        for k in ("blockBounds", "minY", "maxYExclusive", "haloChunks")
    ):
        raise ValueError("Paired aquifer observation bounds, height or halo differ")
    if (primary["effectiveMode"] == "off") == (control["effectiveMode"] == "off"):
        raise ValueError(
            "Aquifer observations require one enabled and one disabled mode"
        )
    enabled, disabled = (
        (control, primary) if primary["effectiveMode"] == "off" else (primary, control)
    )
    identity = compare_identities(primary_identity or {}, control_identity or {})
    for label, doc, supplied in (
        ("primary", primary, primary_identity),
        ("control", control, control_identity),
    ):
        try:
            matches = supplied is not None and doc["effectiveMode"] == effective_mode(
                supplied["preset"]
            )
        except (ValueError, KeyError, TypeError):
            matches = False
        if not matches:
            identity["comparisons"].append(
                dict(
                    field=label + ".effectiveMode",
                    status="mismatched",
                    reason="Capture mode differs from decoded preset or preset unavailable",
                )
            )
            identity.update(controlled=False, status="mismatched")
    lo, hi = primary["minY"], primary["maxYExclusive"]
    b = primary["blockBounds"]
    ecolumns = {(c["x"], c["z"]): c for c in enabled["columns"]}
    dcolumns = {(c["x"], c["z"]): c for c in disabled["columns"]}
    totals = {mode: _empty_counts() for mode in ("enabled", "disabled", "delta")}
    relations = {
        relation: {mode: _empty_counts() for mode in totals} for relation in RELATIONS
    }
    palette, states = [], {}

    def code(state):
        key = tuple(state.items())
        if key not in states:
            states[key] = len(palette)
            palette.append(state)
        return states[key]

    changed, columns, excluded = [], [], []
    transitions, changed_cells, unchanged_wet, valid = {}, 0, 0, 0
    relation_transitions = {relation: {} for relation in RELATIONS}
    for z in range(b["minZ"], b["maxZExclusive"]):
        for x in range(b["minX"], b["maxXExclusive"]):
            ec, dc = ecolumns.get((x, z)), dcolumns.get((x, z))
            reason = "missing-column" if ec is None or dc is None else None
            bed = None if ec is None else ec.get("effectiveSolidTopY")
            if ec is not None and dc is not None and (
                bed is None or dc.get("effectiveSolidTopY") is None
            ):
                reason = "missing-modeled-bed"
            if not reason and dc is not None and bed != dc["effectiveSolidTopY"]:
                reason = "different-modeled-bed"
            if reason:
                excluded.append(
                    dict(
                        x=x,
                        z=z,
                        minY=lo,
                        maxYExclusive=hi,
                        cells=hi - lo,
                        reason=reason,
                    )
                )
                continue
            assert ec is not None and dc is not None and bed is not None
            cuts = {lo, hi}
            for column in (ec, dc):
                for span in column["intervals"]:
                    cuts.update((span["minY"], span["maxYExclusive"]))
            cuts.update(y for y in (bed, bed + 1) if lo < y < hi)
            eruns, druns, ei, di = ec["intervals"], dc["intervals"], 0, 0
            col_totals = {mode: _empty_counts() for mode in totals}
            col_changed, col_wet, col_valid, spans = 0, 0, 0, []
            boundaries = sorted(cuts)
            for start, end in zip(boundaries, boundaries[1:]):
                while ei < len(eruns) and eruns[ei]["maxYExclusive"] <= start:
                    ei += 1
                while di < len(druns) and druns[di]["maxYExclusive"] <= start:
                    di += 1
                es = (
                    _state(eruns[ei])
                    if ei < len(eruns) and eruns[ei]["minY"] <= start
                    else None
                )
                ds = (
                    _state(druns[di])
                    if di < len(druns) and druns[di]["minY"] <= start
                    else None
                )
                length = end - start
                if es is None or ds is None:
                    excluded.append(
                        dict(
                            x=x,
                            z=z,
                            minY=start,
                            maxYExclusive=end,
                            cells=length,
                            reason="missing-interval",
                        )
                    )
                    continue
                relation = "below" if end <= bed else "above" if start > bed else "at"
                valid += length
                col_valid += length
                em, dm = _metrics(es), _metrics(ds)
                for metric in METRICS:
                    amounts = dict(
                        enabled=int(em[metric]),
                        disabled=int(dm[metric]),
                        delta=int(em[metric]) - int(dm[metric]),
                    )
                    for mode, amount in amounts.items():
                        count = amount * length
                        totals[mode][metric] += count
                        col_totals[mode][metric] += count
                        relations[relation][mode][metric] += count
                dcode, ecode = code(ds), code(es)
                transition = f"{dcode}->{ecode}"
                transitions[transition] = transitions.get(transition, 0) + length
                relation_transitions[relation][transition] = (
                    relation_transitions[relation].get(transition, 0) + length
                )
                if es != ds:
                    changed_cells += length
                    col_changed += length
                    spans.append([start, end, dcode, ecode, relation])
                elif es["fluidId"] is not None:
                    unchanged_wet += length
                    col_wet += length
            if spans:
                changed.append(dict(x=x, z=z, intervals=spans))
            columns.append(
                dict(
                    x=x,
                    z=z,
                    effectiveSolidTopY=bed,
                    validCells=col_valid,
                    excludedCells=hi - lo - col_valid,
                    changedFluidCells=col_changed,
                    unchangedWetCells=col_wet,
                    delta=col_totals["delta"],
                    enabled=col_totals["enabled"],
                    disabled=col_totals["disabled"],
                )
            )
    expected_cells = primary["voxelCount"]
    excluded_cells = sum(c["cells"] for c in excluded)
    if valid + excluded_cells != expected_cells or sum(transitions.values()) != valid:
        raise ValueError("Aquifer interval accounting failed")
    return dict(
        policyVersion=POLICY_VERSION,
        status="complete" if identity["controlled"] and not excluded else "partial",
        outcome=(
            "uncontrolled-observation"
            if not identity["controlled"]
            else (
                "controlled-partial-observation"
                if excluded
                else (
                    "controlled-difference" if changed_cells else "controlled-no-change"
                )
            )
        ),
        direction="enabled-minus-disabled",
        controlled=identity["controlled"],
        comparisons=identity,
        modes=dict(
            primary=primary["effectiveMode"],
            control=control["effectiveMode"],
            enabled=enabled["effectiveMode"],
            disabled="off",
        ),
        counts=dict(
            valid=valid,
            excluded=excluded_cells,
            total=expected_cells,
            denominator="block cells in the requested full-height rectangle",
            changed=changed_cells,
            unchanged=valid - changed_cells,
            unchangedWet=unchanged_wet,
            changedColumns=len(changed),
            totals=totals,
            byModeledBed=relations,
        ),
        excluded=excluded,
        transitionCounts=transitions,
        transitionCountsByModeledBed=relation_transitions,
        palette=palette,
        changedIntervals=changed,
        columns=columns,
        blockBounds=b,
        minY=lo,
        maxYExclusive=hi,
        timing=dict(
            primary=dict(
                tick=primary["tick"],
                gameTime=primary["gameTime"],
                observation=primary.get("timing", {}),
            ),
            control=dict(
                tick=control["tick"],
                gameTime=control["gameTime"],
                observation=control.get("timing", {}),
            ),
            uncertainty="The common post-FULL phase precedes optional extra probe ticks. Server ticks, game time and inhabited time do not establish individual chunk fluid ticking ages or equal generation histories.",
        ),
        interpretation="Aquifers OFF can retain ocean repair, inland submersion and subsequent flow. An unchanged wet cell is observed persistence, not attribution to a generation stage.",
    )


def _json_new(path, document, *, compressed=False):
    encoder = json.JSONEncoder(
        ensure_ascii=True, allow_nan=False, separators=(",", ":")
    )
    with filesystem_path(path).open("xb") as stream:
        if compressed:
            with gzip.GzipFile(fileobj=stream, mode="wb", mtime=0) as zipped:
                for piece in encoder.iterencode(document):
                    zipped.write(piece.encode("utf-8"))
        else:
            for piece in encoder.iterencode(document):
                stream.write(piece.encode("utf-8"))


def write_analysis(primary, control, output, *, primary_identity, control_identity):
    """Retain exact spans and signed north-up per-column maps with explicit gaps."""
    result = compare_observations(
        primary,
        control,
        primary_identity=primary_identity,
        control_identity=control_identity,
    )
    output = Path(output)
    filesystem_path(output).mkdir(parents=True, exist_ok=True)
    changed = result.pop("changedIntervals")
    columns = result.pop("columns")
    common = dict(
        schemaVersion=1,
        policyVersion=POLICY_VERSION,
        direction=result["direction"],
        blockBounds=result["blockBounds"],
        minY=result["minY"],
        maxYExclusive=result["maxYExclusive"],
        controlled=result["controlled"],
    )
    paths = []
    exact = output / "changed-intervals.json.gz"
    _json_new(
        exact,
        dict(
            common,
            kind="aquifer-changed-intervals",
            palette=result["palette"],
            intervalFields=[
                "minY",
                "maxYExclusive",
                "disabledState",
                "enabledState",
                "modeledBedRelation",
            ],
            columns=changed,
        ),
        compressed=True,
    )
    paths.append(exact)
    signed = output / "column-changes.json.gz"
    _json_new(
        signed,
        dict(
            common,
            kind="aquifer-column-changes",
            units="enabled minus disabled block cells",
            metrics=list(METRICS),
            columns=columns,
            excluded=result["excluded"],
        ),
        compressed=True,
    )
    paths.append(signed)
    b = result["blockBounds"]
    width, height = b["maxXExclusive"] - b["minX"], b["maxZExclusive"] - b["minZ"]
    legends = []
    for metric in METRICS:
        pixels = bytearray(width * height * 4)
        scale = max([abs(c["delta"][metric]) for c in columns] + [1])
        for column in columns:
            # A partly excluded column cannot claim a complete signed total.
            if column["excludedCells"]:
                continue
            value = column["delta"][metric]
            strength = round(220 * abs(value) / scale)
            color = (
                (255 - strength, 255 - strength, 255, 255)
                if value > 0
                else (255, 255 - strength, 255 - strength, 255)
            )
            offset = ((column["z"] - b["minZ"]) * width + column["x"] - b["minX"]) * 4
            pixels[offset : offset + 4] = bytes(color)
        path = output / f"delta-{metric}.png"
        write_new(filesystem_path(path), rgba_png(width, height, pixels))
        paths.append(path)
        legends.append(
            dict(
                metric=metric,
                path=path.name,
                minimum=-scale,
                maximum=scale,
                negative="#ff2323",
                zero="#ffffff",
                positive="#2323ff",
                excluded="transparent",
            )
        )
    legend = output / "map-legend.json"
    _json_new(
        legend,
        dict(
            common,
            kind="aquifer-map-legend",
            orientation="north-up; X east, Z south",
            units="block cells per column",
            maps=legends,
        ),
    )
    paths.append(legend)
    result.update(
        evidence=[dict(path=p.name, sha256=digest(p)) for p in paths],
        maps=legends,
        changedIntervals=dict(path=exact.name, sha256=digest(exact)),
        columnChanges=dict(path=signed.name, sha256=digest(signed)),
        fields=dict(
            deltaWaterCells=dict(units="block-cells"),
            deltaLavaCells=dict(units="block-cells"),
            changedFluidCells=dict(units="block-cells"),
            unchangedWetCells=dict(units="block-cells"),
        ),
        observations=[
            dict(
                x=c["x"],
                z=c["z"],
                deltaWaterCells=None if c["excludedCells"] else c["delta"]["water"],
                deltaLavaCells=None if c["excludedCells"] else c["delta"]["lava"],
                changedFluidCells=c["changedFluidCells"],
                unchangedWetCells=c["unchangedWetCells"],
                validCells=c["validCells"],
                excludedCells=c["excludedCells"],
            )
            for c in columns
        ],
    )
    return result
