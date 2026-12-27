"""Dependency-free lossless RGBA output shared by offline raster renderers."""

from pathlib import Path
import struct
import zlib


def write_new(path: Path, content: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(content)


def _chunk(kind: bytes, content: bytes) -> bytes:
    return (
        struct.pack(">I", len(content))
        + kind
        + content
        + struct.pack(">I", zlib.crc32(kind + content) & 0xFFFFFFFF)
    )


def rgba_png(width: int, height: int, pixels: bytes | bytearray) -> bytes:
    if width < 1 or height < 1 or len(pixels) != width * height * 4:
        raise ValueError("RGBA payload does not match its image dimensions")
    stride = width * 4
    rows = b"".join(
        b"\0" + pixels[offset : offset + stride]
        for offset in range(0, len(pixels), stride)
    )
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(rows))
        + _chunk(b"IEND", b"")
    )
