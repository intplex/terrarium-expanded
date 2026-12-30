"""Verified reader operations for aquifer behavior."""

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
    DRY,
    MAX_COMPRESSED_BYTES,
    MAX_DECODED_BYTES,
    PHASE,
    POLICY_VERSION,
    preflight,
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
