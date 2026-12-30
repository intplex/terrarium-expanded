"""Verify bounded retained captures and immutable observation receipts."""

from __future__ import annotations

import json
import zlib
from typing import Any

from visualtest.previews.bundle import (
    REGISTRY_ID,
    _finite_tree,
    _reject_constant,
    _unique_object,
    digest,
    filesystem_path,
    integer,
    verify_reference,
)

from .policy import (
    MAX_COMPRESSED_BYTES,
    MAX_DECODED_BYTES,
    MAX_TICKS,
    PHASE,
    POLICY_VERSION,
    STATE_FIELDS,
    preflight,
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
    if not isinstance(state["blockId"], str) or not REGISTRY_ID.fullmatch(
        state["blockId"]
    ):
        raise ValueError(
            "Fluid interval requires a registered block ID, including dry blocks"
        )
    if type(state["source"]) is not bool or type(state["waterlogged"]) is not bool:
        raise ValueError("Fluid source and waterlogged states must be boolean")
    integer(state["amount"], "fluid amount", 0, 8)
    if state["falling"] is not None and type(state["falling"]) is not bool:
        raise ValueError("Fluid falling state must be boolean or inapplicable null")
    if state["fluidId"] is None:
        if (
            state["source"]
            or state["amount"]
            or state["waterlogged"]
            or state["falling"] is not None
        ):
            raise ValueError("Dry interval contains nonempty fluid state")
    elif (
        not isinstance(state["fluidId"], str)
        or not REGISTRY_ID.fullmatch(state["fluidId"])
        or state["fluidId"] == "minecraft:empty"
        or state["amount"] < 1
        or state["source"]
        and state["amount"] != 8
    ):
        raise ValueError("Invalid nonempty fluid identity/source/amount")
    if state["waterlogged"] and _family(state["fluidId"]) != "water":
        raise ValueError("Waterlogged interval requires water")
    return state


def decode_observation(document: dict[str, Any]) -> dict[str, Any]:
    if (
        not isinstance(document, dict)
        or type(document.get("schemaVersion")) is not int
        or document.get("schemaVersion") != 1
        or document.get("kind") != "fluid-update-columns-v1"
        or document.get("policyVersion") != POLICY_VERSION
        or document.get("phase") != PHASE
    ):
        raise ValueError(
            "Expected fluid-update-columns-v1 at the common end-of-tick phase"
        )
    budget = preflight(
        document.get("blockBounds"),
        document.get("minY"),
        document.get("maxYExclusive"),
        halo_chunks=document.get("haloChunks"),
    )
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
        if (
            not isinstance(intervals, list)
            or len(intervals) > budget["maxYExclusive"] - budget["minY"]
        ):
            raise ValueError("Invalid fluid interval inventory")
        next_y = budget["minY"]
        for interval in intervals:
            if not isinstance(interval, dict):
                raise ValueError("Invalid fluid interval")
            lo = integer(
                interval.get("minY"),
                "fluid run minimum",
                budget["minY"],
                budget["maxYExclusive"] - 1,
            )
            hi = integer(
                interval.get("maxYExclusive"),
                "fluid run maximum",
                lo + 1,
                budget["maxYExclusive"],
            )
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
    document = json.loads(
        data, parse_constant=_reject_constant, object_pairs_hook=_unique_object
    )
    _finite_tree(document)
    return decode_observation(document), len(data)


def load_observation(path, *, expected_sha256=None):
    return _load(path, expected_sha256)[0]


def _coverage(coverage, document, requested_ticks):
    if not isinstance(coverage, dict) or not isinstance(coverage.get("chunks"), list):
        raise ValueError("Missing per-chunk fluid ticking coverage")
    b, halo = document["blockBounds"], document["haloChunks"]
    expected = {
        (x, z)
        for z in range(
            b["minZ"] // 16 - halo, (b["maxZExclusive"] - 1) // 16 + halo + 1
        )
        for x in range(
            b["minX"] // 16 - halo, (b["maxXExclusive"] - 1) // 16 + halo + 1
        )
    }
    indexed = {}
    for chunk in coverage["chunks"]:
        if not isinstance(chunk, dict):
            raise ValueError("Invalid fluid ticking chunk")
        coordinate = (
            integer(chunk.get("x"), "ticking chunk X", -(1 << 27), (1 << 27) - 1),
            integer(chunk.get("z"), "ticking chunk Z", -(1 << 27), (1 << 27) - 1),
        )
        if coordinate in indexed or coordinate not in expected:
            raise ValueError("Duplicate or unexpected fluid ticking chunk")
        for field in ("complete", "fullThroughout", "blockTickingThroughout"):
            if type(chunk.get(field)) is not bool:
                raise ValueError(
                    "Fluid ticking coverage flags must be explicit booleans"
                )
        observed = integer(
            chunk.get("observedTicks"),
            "observed ticking callbacks",
            0,
            requested_ticks + 1,
        )
        if observed != requested_ticks + 1:
            raise ValueError("Fluid measurement missed a server-tick callback")
        interruptions = chunk.get("interruptedTicks")
        if (
            not isinstance(interruptions, list)
            or len(interruptions) > requested_ticks + 1
        ):
            raise ValueError("Invalid fluid interrupted tick inventory")
        for tick in interruptions:
            integer(
                tick,
                "interrupted server tick",
                document["tick"],
                document["tick"] + requested_ticks,
            )
        if interruptions != sorted(set(interruptions)):
            raise ValueError("Interrupted ticks must be unique and ordered")
        if bool(interruptions) != (
            not (chunk["fullThroughout"] and chunk["blockTickingThroughout"])
        ):
            raise ValueError(
                "Fluid interruption ticks contradict FULL/block-ticking coverage flags"
            )
        complete = (
            observed == requested_ticks + 1
            and not interruptions
            and chunk["fullThroughout"]
            and chunk["blockTickingThroughout"]
        )
        if chunk["complete"] != complete:
            raise ValueError("Fluid coverage completeness differs from tick accounting")
        indexed[coordinate] = chunk
    if set(indexed) != expected:
        raise ValueError(
            "Fluid ticking coverage differs from the declared footprint and halo"
        )
    return indexed


def _validate_pair(initial, final, requested_ticks, coverage):
    integer(requested_ticks, "requested fluid ticks", 1, MAX_TICKS)
    decode_observation(initial)
    decode_observation(final)
    for key in (
        "blockBounds",
        "minY",
        "maxYExclusive",
        "haloChunks",
        "columnCount",
        "voxelCount",
    ):
        if initial[key] != final[key]:
            raise ValueError(f"Fluid endpoints differ in {key}")
    if (
        final["tick"] - initial["tick"] != requested_ticks
        or final["gameTime"] - initial["gameTime"] != requested_ticks
    ):
        raise ValueError(
            "Fluid endpoints have an incorrect server-tick/game-time interval"
        )
    return _coverage(coverage, initial, requested_ticks)


def load_evidence(retained, evidence, request, receipt):
    if (
        not isinstance(evidence, dict)
        or type(evidence.get("schemaVersion")) is not int
        or evidence.get("schemaVersion") != 1
        or evidence.get("kind") != "fluid-updates-evidence"
        or evidence.get("policyVersion") != POLICY_VERSION
    ):
        raise ValueError("Unsupported fluid endpoint capture evidence")
    budget = request["fluidUpdates"]
    for key in (
        "blockBounds",
        "minY",
        "maxYExclusive",
        "columnCount",
        "voxelCount",
        "haloChunks",
    ):
        if evidence.get(key) != budget[key]:
            raise ValueError(f"Fluid capture differs from preflight: {key}")
    for key in ("phase", "tick", "gameTime"):
        if evidence.get(key) != receipt[key]:
            raise ValueError(
                f"Fluid initial capture differs from common snapshot: {key}"
            )
    requested = integer(
        request.get("fluidTicks"), "requested fluid ticks", 1, MAX_TICKS
    )
    for key in ("requestedTickDelta", "actualTickDelta"):
        integer(evidence.get(key), key, 1, MAX_TICKS)
    for key in ("initialTick", "finalTick", "initialGameTime", "finalGameTime"):
        integer(evidence.get(key), key, 0, (1 << 63) - 1)
    if (
        evidence.get("requestedTickDelta") != requested
        or evidence.get("actualTickDelta") != requested
    ):
        raise ValueError(
            "Fluid capture did not measure the exact requested server tick interval"
        )
    snapshots, paths = {}, {}
    for label in ("initial", "final"):
        references = evidence.get("snapshots")
        ref = references.get(label) if isinstance(references, dict) else None
        if (
            not isinstance(ref, dict)
            or ref.get("path") != f"verification/fluid-updates/{label}.json.gz"
        ):
            raise ValueError(f"Fluid evidence requires the retained {label} snapshot")
        integer(ref.get("bytes"), "fluid compressed bytes", 1, MAX_COMPRESSED_BYTES)
        integer(ref.get("decodedBytes"), "fluid decoded bytes", 1, MAX_DECODED_BYTES)
        path = verify_reference(retained, ref)
        if filesystem_path(path).stat().st_size != ref["bytes"]:
            raise ValueError("Fluid snapshot compressed length differs")
        document, size = _load(path, ref["sha256"])
        if size != ref["decodedBytes"]:
            raise ValueError("Fluid snapshot decoded length differs")
        for key in (
            "phase",
            "blockBounds",
            "minY",
            "maxYExclusive",
            "columnCount",
            "voxelCount",
            "haloChunks",
        ):
            if document.get(key) != evidence.get(key):
                raise ValueError(
                    f"Fluid snapshot differs from its capture metadata: {key}"
                )
        for key, field in (("tick", label + "Tick"), ("gameTime", label + "GameTime")):
            if document[key] != evidence.get(field):
                raise ValueError(
                    f"Fluid snapshot clock differs from capture metadata: {field}"
                )
        snapshots[label], paths[label] = document, path
    if (
        snapshots["initial"]["tick"] != receipt["tick"]
        or snapshots["initial"]["gameTime"] != receipt["gameTime"]
    ):
        raise ValueError("Fluid initial snapshot clock differs from the common phase")
    _validate_pair(
        snapshots["initial"], snapshots["final"], requested, evidence.get("coverage")
    )
    return snapshots["initial"], snapshots["final"], paths
