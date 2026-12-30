"""Verify bounded retained captures and immutable observation receipts."""

from __future__ import annotations

import json
import zlib
from typing import Any

from visualtest.previews.bundle import (
    _finite_tree,
    _reject_constant,
    _unique_object,
    digest,
    filesystem_path,
    integer,
    verify_reference,
)

from .model import _at, _band, _boolean, _state
from .policy import (
    MAX_COMPRESSED_BYTES,
    MAX_DECODED_BYTES,
    MODEL_FIELDS,
    PHASE,
    POLICY_VERSION,
    preflight,
)


def decode_observation(document: dict[str, Any]) -> dict[str, Any]:
    if (
        not isinstance(document, dict)
        or type(document.get("schemaVersion")) is not int
        or document.get("schemaVersion") != 1
        or document.get("kind") != "water-placement-columns-v1"
        or document.get("policyVersion") != POLICY_VERSION
        or document.get("phase") != PHASE
    ):
        raise ValueError(
            "Expected water-placement-columns-v1 at the common observation phase"
        )
    budget = preflight(
        document.get("blockBounds"), document.get("minY"), document.get("maxYExclusive")
    )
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
            if not isinstance(model, dict) or any(
                key not in model for key in MODEL_FIELDS
            ):
                raise ValueError("Water column lacks explicit model reference fields")
            for key in ("oceanMask", "inlandWaterInterior", "waterDataComplete"):
                _boolean(model[key], key)
            for key in (
                "terrainY",
                "effectiveSolidTopY",
                "inlandWaterY",
                "mappedWaterSurfaceY",
                "permittedWaterCeilingY",
            ):
                if model.get(key) is not None:
                    integer(model[key], key, -(1 << 31), (1 << 31) - 1)
            if model["waterBodyKind"] not in ("NONE", "LAKE", "RIVER"):
                raise ValueError("Unknown mapped water kind")
            _band(model, document)
        elif not isinstance(column.get("modelReferenceError"), str):
            raise ValueError("Missing water model requires an explicit reason")
        runs = column.get("intervals")
        if (
            not isinstance(runs, list)
            or len(runs) > budget["maxYExclusive"] - budget["minY"]
        ):
            raise ValueError("Invalid water intervals")
        next_y = budget["minY"]
        for run in runs:
            if not isinstance(run, dict):
                raise ValueError("Invalid water interval")
            lo = integer(
                run.get("minY"),
                "water run minimum",
                budget["minY"],
                budget["maxYExclusive"] - 1,
            )
            hi = integer(
                run.get("maxYExclusive"),
                "water run maximum",
                lo + 1,
                budget["maxYExclusive"],
            )
            if lo < next_y:
                raise ValueError("Water intervals overlap or are out of order")
            next_y = hi
            _state(run)
        bed = model.get("effectiveSolidTopY") if model else None
        for key, y in (
            ("mappedBed", bed),
            ("belowMappedBed", None if bed is None else bed - 1),
        ):
            state = column.get(key)
            if state is not None:
                if (
                    y is None
                    or not isinstance(state, dict)
                    or state.get("y") != y
                    or not budget["minY"] <= y < budget["maxYExclusive"]
                ):
                    raise ValueError(
                        "Mapped bed evidence has incorrect Y or lies outside the dimension"
                    )
                _state(state)
                matching = _at(runs, y)
                if matching is None or any(
                    state.get(field) != matching.get(field)
                    for field in (
                        "blockId",
                        "state",
                        "fluidId",
                        "source",
                        "amount",
                        "waterlogged",
                        "falling",
                        "air",
                        "ice",
                        "upperFaceFull",
                        "collisionFull",
                    )
                ):
                    raise ValueError(
                        "Mapped bed evidence differs from observed interval"
                    )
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
    value = json.loads(
        raw, parse_constant=_reject_constant, object_pairs_hook=_unique_object
    )
    _finite_tree(value)
    return decode_observation(value), len(raw)


def load_observation(path, *, expected_sha256=None):
    if expected_sha256 is not None and digest(path) != expected_sha256:
        raise ValueError("Water snapshot SHA-256 differs")
    return _load(path)[0]


def load_evidence(retained, evidence, request, receipt):
    if (
        not isinstance(evidence, dict)
        or type(evidence.get("schemaVersion")) is not int
        or evidence.get("schemaVersion") != 1
        or evidence.get("kind") != "water-placement-evidence"
        or evidence.get("policyVersion") != POLICY_VERSION
    ):
        raise ValueError("Unsupported water placement evidence")
    plan = request["waterPlacement"]
    for key in ("blockBounds", "minY", "maxYExclusive", "columnCount", "voxelCount"):
        if evidence.get(key) != plan[key]:
            raise ValueError(f"Water capture differs from preflight: {key}")
    for key in ("phase", "tick", "gameTime"):
        if evidence.get(key) != receipt[key]:
            raise ValueError(f"Water capture differs from common snapshot: {key}")
    ref = evidence.get("columns")
    if (
        not isinstance(ref, dict)
        or ref.get("path") != "verification/water-placement/columns.json.gz"
    ):
        raise ValueError("Water evidence requires retained columns")
    integer(ref.get("bytes"), "water compressed bytes", 1, MAX_COMPRESSED_BYTES)
    integer(ref.get("decodedBytes"), "water decoded bytes", 1, MAX_DECODED_BYTES)
    path = verify_reference(retained, ref)
    if filesystem_path(path).stat().st_size != ref["bytes"]:
        raise ValueError("Water compressed length differs")
    document, size = _load(path)
    if size != ref["decodedBytes"]:
        raise ValueError("Water decoded length differs")
    for key in (
        "phase",
        "tick",
        "gameTime",
        "blockBounds",
        "minY",
        "maxYExclusive",
        "columnCount",
        "voxelCount",
    ):
        if document.get(key) != evidence.get(key):
            raise ValueError(f"Water snapshot metadata differs: {key}")
    for key in (
        "sourceReferencePolicyVersion",
        "candidatePolicy",
        "modelReferencePhase",
        "modelReferenceClock",
        "profile",
        "requestedProfile",
        "profileMatchesRetained",
        "profileSha256",
        "generationVersion",
    ):
        if document.get(key) != evidence.get(key):
            raise ValueError(f"Water snapshot reference metadata differs: {key}")
    return document, path
