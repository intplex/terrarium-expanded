"""Bounded UTF-8 diagnostic JSON streaming with strict gzip and record validation."""

from __future__ import annotations

import json
import zlib

from visualtest.previews.bundle import (
    _finite_tree,
    _reject_constant,
    _unique_object,
    filesystem_path,
)

from .schema import MAX_COLUMNS, _encoded


def _gzip_chunks(path):
    decoder = zlib.decompressobj(31)
    total = 0
    with filesystem_path(path).open("rb") as stream:
        while chunk := stream.read(65536):
            if decoder.eof:
                raise ValueError(
                    "Diagnostic contains trailing or multiple gzip streams"
                )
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
                    raise ValueError(
                        "Diagnostic contains trailing or multiple gzip streams"
                    )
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
        self.decoder = json.JSONDecoder(
            object_pairs_hook=_unique_object, parse_constant=_reject_constant
        )

    def fill(self):
        self.buffer = self.buffer[self.position :]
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
            while (
                self.position < len(self.buffer)
                and self.buffer[self.position] in " \t\r\n"
            ):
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
    if (
        "columns" not in seen
        or type(metadata.get("schemaVersion")) is not int
        or metadata["schemaVersion"] != 1
    ):
        raise ValueError("Expected version 1 diagnostic columns")
