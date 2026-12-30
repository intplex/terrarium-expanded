"""Bounded decoding of immutable comparison primitives and validity masks."""

from __future__ import annotations

import hashlib
import sys
import zlib
from array import array
from bisect import bisect_left

from visualtest.previews.bundle import filesystem_path, verify_reference

VALIDITY = {0: "unobserved", 1: "valid", 2: "inapplicable"}


PRIMITIVES = {"int64": (8, "q"), "uint32": (4, "I"), "uint8": (1, "B")}


def _comparison_plane(root, metadata, count, shape, *, validity=False):
    primitive = metadata.get("primitive") if isinstance(metadata, dict) else None
    if primitive not in PRIMITIVES or (validity and primitive != "uint8"):
        raise ValueError("Unsupported comparison primitive")
    size, _ = PRIMITIVES[primitive]
    if (
        metadata.get("compression") != "gzip"
        or metadata.get("byteOrder") != "little-endian"
        or type(metadata.get("decodedBytes")) is not int
        or metadata["decodedBytes"] != count * size
    ):
        raise ValueError("Comparison plane length or encoding differs from its grid")
    if not validity and metadata.get("shape") != shape:
        raise ValueError("Comparison plane shape differs from its grid")
    path = verify_reference(root, metadata)
    if filesystem_path(path).stat().st_size > count * size + 65536:
        raise ValueError("Comparison plane exceeds its compressed byte budget")
    return path


def _decode_comparison(path, metadata, count, window, selected=None):
    size, typecode = PRIMITIVES[metadata["primitive"]]
    limit = count * size
    decoder, result, total = zlib.decompressobj(31), bytearray(), 0
    checksum = hashlib.sha256()
    c0, r0, c1, r1, width = window

    def retain(decoded, start):
        stop = start + len(decoded)
        if selected is not None:
            first = bisect_left(selected, start // size)
            last = bisect_left(selected, (stop + size - 1) // size)
            for index in selected[first:last]:
                lo, hi = max(start, index * size), min(stop, (index + 1) * size)
                if lo < hi:
                    result.extend(decoded[lo - start : hi - start])
            return
        first_row, last_row = start // (width * size), (stop - 1) // (width * size)
        for row in range(max(r0, first_row), min(r1 - 1, last_row) + 1):
            lo = max(start, (row * width + c0) * size)
            hi = min(stop, (row * width + c1) * size)
            if lo < hi:
                result.extend(decoded[lo - start : hi - start])

    try:
        with filesystem_path(path).open("rb") as stream:
            for chunk in iter(lambda: stream.read(65536), b""):
                checksum.update(chunk)
                while chunk:
                    decoded = decoder.decompress(chunk, min(65536, limit - total + 1))
                    retain(decoded, total)
                    total += len(decoded)
                    if total > limit or decoder.unused_data:
                        raise ValueError(
                            "Comparison plane exceeds its grid or has trailing streams"
                        )
                    chunk = decoder.unconsumed_tail
        if not decoder.eof or total != limit:
            raise ValueError("Truncated comparison plane or wrong decoded length")
        if checksum.hexdigest() != metadata["sha256"]:
            raise ValueError("Comparison plane SHA-256 changed while reading")
    except zlib.error as error:
        raise ValueError("Invalid comparison gzip stream") from error
    values = array(typecode)
    values.frombytes(result)
    if sys.byteorder != "little" and size > 1:
        values.byteswap()
    return values
