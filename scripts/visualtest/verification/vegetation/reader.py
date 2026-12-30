"""Verified reader operations for vegetation."""

from __future__ import annotations

import json
import zlib

from visualtest.previews.bundle import (
    _finite_tree,
    _reject_constant,
    _unique_object,
    digest,
    filesystem_path,
    integer,
    verify_reference,
)

from .classification import _policy
from .columns import validate_column
from .policy import (
    MAX_COLUMNS,
    MAX_COMPRESSED_BYTES,
    MAX_DECODED_BYTES,
    PHASE,
    POLICY_VERSION,
    preflight,
)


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
        validate_column(row, position, b, lo, hi, width, resolved, excluded)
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
