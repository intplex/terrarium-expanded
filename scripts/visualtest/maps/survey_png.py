"""Bounded derived PNG previews; original terrain images remain unchanged."""

from __future__ import annotations

import hashlib
import os
import struct
import time
import uuid
import zlib
from functools import lru_cache
from pathlib import Path

SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_SOURCE_EDGE = 512
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def _chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _paeth(a, b, c):
    estimate = a + b - c
    da, db, dc = abs(estimate - a), abs(estimate - b), abs(estimate - c)
    return a if da <= db and da <= dc else b if db <= dc else c


@lru_cache(maxsize=2)
def _decode(data: bytes) -> tuple[int, int, bytes]:
    if len(data) > MAX_INPUT_BYTES or not data.startswith(SIGNATURE):
        raise ValueError("Overview source must be a bounded PNG")
    position, width, height, color = 8, None, None, None
    palette, transparency, compressed = None, None, bytearray()
    saw_idat = ended_idat = ended = False
    while position < len(data):
        if position + 12 > len(data):
            raise ValueError("Truncated PNG chunk header")
        size = struct.unpack_from(">I", data, position)[0]
        kind = data[position + 4 : position + 8]
        if size > MAX_INPUT_BYTES or position + size + 12 > len(data):
            raise ValueError("PNG chunk exceeds its retained byte bounds")
        if any(not (65 <= ch <= 90 or 97 <= ch <= 122) for ch in kind) or kind[2] & 32:
            raise ValueError("Invalid PNG chunk type")
        payload = data[position + 8 : position + 8 + size]
        crc = struct.unpack_from(">I", data, position + 8 + size)[0]
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != crc:
            raise ValueError("PNG chunk CRC differs")
        position += size + 12
        if width is None and kind != b"IHDR":
            raise ValueError("PNG must start with IHDR")
        if kind == b"IHDR":
            if width is not None or size != 13:
                raise ValueError("PNG requires one 13-byte IHDR")
            width, height, depth, color, compression, filtering, interlace = (
                struct.unpack(">IIBBBBB", payload)
            )
            if not 1 <= width <= MAX_SOURCE_EDGE or not 1 <= height <= MAX_SOURCE_EDGE:
                raise ValueError(
                    "Overview source dimensions must be 1..512 pixels per axis"
                )
            if (
                depth != 8
                or color not in CHANNELS
                or compression
                or filtering
                or interlace
            ):
                raise ValueError(
                    "Overview supports noninterlaced 8-bit RGB, RGBA, grey and palette PNGs only"
                )
        elif kind == b"PLTE":
            if (
                saw_idat
                or palette is not None
                or color in (0, 4)
                or not size
                or size % 3
                or size > 768
            ):
                raise ValueError("Invalid or misplaced PNG palette")
            palette = [tuple(payload[i : i + 3]) for i in range(0, size, 3)]
        elif kind == b"tRNS":
            if saw_idat or transparency is not None:
                raise ValueError("Invalid or misplaced PNG transparency")
            if color == 3:
                if palette is None or not 1 <= size <= len(palette):
                    raise ValueError("Palette transparency exceeds its palette")
                transparency = bytes(payload)
            elif color in (0, 2) and size == (2 if color == 0 else 6):
                transparency = struct.unpack(">" + "H" * (size // 2), payload)
                if any(value > 255 for value in transparency):
                    raise ValueError("Transparency sample exceeds 8-bit range")
            else:
                raise ValueError(
                    "Transparency chunk is incompatible with PNG color type"
                )
        elif kind == b"IDAT":
            if ended_idat or color == 3 and palette is None:
                raise ValueError("PNG IDAT order or palette is invalid")
            saw_idat = True
            compressed.extend(payload)
        elif kind == b"IEND":
            if size or not saw_idat or position != len(data):
                raise ValueError("Invalid PNG end or trailing bytes")
            ended = True
            break
        elif kind in (b"acTL", b"fcTL", b"fdAT") or not kind[0] & 32:
            raise ValueError("Unsupported PNG animation or critical chunk")
        if saw_idat and kind != b"IDAT":
            ended_idat = True
    if not ended or width is None or height is None or color is None:
        raise ValueError("PNG did not contain a complete image and IEND")
    bpp, stride = CHANNELS[color], width * CHANNELS[color]
    expected = (stride + 1) * height
    try:
        decoder = zlib.decompressobj()
        filtered = decoder.decompress(compressed, expected + 1)
    except zlib.error as error:
        raise ValueError("PNG IDAT cannot be decompressed") from error
    if (
        len(filtered) != expected
        or not decoder.eof
        or decoder.unused_data
        or decoder.unconsumed_tail
    ):
        raise ValueError("PNG decoded size or compressed stream is invalid")
    pixels, previous = bytearray(), bytearray(stride)
    for y in range(height):
        offset = y * (stride + 1)
        method, row = (
            filtered[offset],
            bytearray(filtered[offset + 1 : offset + 1 + stride]),
        )
        if method > 4:
            raise ValueError("Unknown PNG row filter")
        if method:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up, upper_left = previous[i], previous[i - bpp] if i >= bpp else 0
                predictor = (
                    left
                    if method == 1
                    else up
                    if method == 2
                    else (left + up) // 2
                    if method == 3
                    else _paeth(left, up, upper_left)
                )
                row[i] = (row[i] + predictor) & 255
        if color == 6:
            pixels.extend(row)
            previous = row
            continue
        for x in range(width):
            start = x * bpp
            if color == 2:
                rgb = tuple(row[start : start + 3])
                rgba = (*rgb, 0 if rgb == transparency else 255)
            elif color == 0:
                grey = row[start]
                rgba = (grey, grey, grey, 0 if transparency == (grey,) else 255)
            elif color == 4:
                grey, alpha = row[start : start + 2]
                rgba = (grey, grey, grey, alpha)
            else:
                index = row[start]
                if palette is None or index >= len(palette):
                    raise ValueError("PNG references an undefined palette index")
                alpha = (
                    transparency[index]
                    if transparency is not None and index < len(transparency)
                    else 255
                )
                rgba = (*palette[index], alpha)
            pixels.extend(rgba)
        previous = row
    return width, height, bytes(pixels)


def thumbnail_png(source: Path, destination: Path, max_edge=64):
    """Write a derived nearest-neighbour overview with verified PNG structure."""
    if type(max_edge) is not int or not 1 <= max_edge <= MAX_SOURCE_EDGE:
        raise ValueError("Overview max_edge must be an integer in 1..512")
    source, destination = (
        Path(source).resolve(strict=True),
        Path(destination).absolute(),
    )
    if (
        destination.resolve() == source
        or destination.exists()
        and os.path.samefile(source, destination)
    ):
        raise ValueError("A derived overview cannot replace its original source")
    with source.open("rb") as stream:
        data = stream.read(MAX_INPUT_BYTES + 1)
    width, height, pixels = _decode(data)
    factor = min(1.0, max_edge / max(width, height))
    tw, th = max(1, round(width * factor)), max(1, round(height * factor))
    rows = bytearray()
    for y in range(th):
        rows.append(0)
        sy = min(height - 1, (2 * y + 1) * height // (2 * th))
        for x in range(tw):
            sx = min(width - 1, (2 * x + 1) * width // (2 * tw))
            offset = (sy * width + sx) * 4
            rows.extend(pixels[offset : offset + 4])
    encoded = (
        SIGNATURE
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", tw, th, 8, 6, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(rows))
        + _chunk(b"IEND", b"")
    )
    if len(encoded) > MAX_OUTPUT_BYTES:
        raise ValueError("Derived PNG exceeds its output byte budget")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        "." + destination.name + "." + uuid.uuid4().hex + ".tmp"
    )
    try:
        with temporary.open("xb") as stream:
            stream.write(encoded)
        for attempt in range(20):
            try:
                os.replace(temporary, destination)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)
    digest = hashlib.sha256(encoded).hexdigest()
    return {
        "sourceSha256": hashlib.sha256(data).hexdigest(),
        "sha256": digest,
        "thumbnailSha256": digest,
        "width": width,
        "height": height,
        "thumbnailWidth": tw,
        "thumbnailHeight": th,
        "bytes": len(encoded),
        "policy": "Derived nearest-neighbour RGBA8 overview; no upscaling; original pixels remain linked separately.",
    }


def regional_png(images, bounds, destination, *, blocks_per_pixel=8):
    """Compose bounded terrain images on one globally aligned, north-up grid.

    Only selected source-column centres contribute. Missing samples are transparent,
    never ocean-coloured filler. Native tiles remain the lossless inspection source.
    """
    if type(blocks_per_pixel) is not int or blocks_per_pixel not in (
        1,
        2,
        4,
        8,
        16,
        32,
        64,
    ):
        raise ValueError("blocks_per_pixel must be a power of two in 1..64")
    x0, z0 = bounds["minX"], bounds["minZ"]
    x1, z1 = bounds["maxXExclusive"], bounds["maxZExclusive"]
    if (
        any(type(value) is not int for value in (x0, z0, x1, z1))
        or x1 <= x0
        or z1 <= z0
    ):
        raise ValueError("Regional PNG bounds require a positive integer rectangle")
    factor = blocks_per_pixel
    width, height = -(-(x1 - x0) // factor), -(-(z1 - z0) // factor)
    if width * height > 16_777_216:
        raise ValueError(
            "Regional overview exceeds 16,777,216 pixels; increase blocks_per_pixel"
        )
    pixels, sources = bytearray(width * height * 4), []
    destination = Path(destination).absolute()
    for image in images:
        source, area = Path(image["path"]).resolve(strict=True), image["bounds"]
        if source == destination.resolve():
            raise ValueError("Regional overview cannot replace a source map")
        with source.open("rb") as stream:
            raw = stream.read(MAX_INPUT_BYTES + 1)
        sw, sh, rgba = _decode(raw)
        sx0, sz0, sx1, sz1 = (
            area[key] for key in ("minX", "minZ", "maxXExclusive", "maxZExclusive")
        )
        if (sw, sh) != (sx1 - sx0, sz1 - sz0) or not (
            x0 <= sx0 < sx1 <= x1 and z0 <= sz0 < sz1 <= z1
        ):
            raise ValueError(
                "Source image bounds/dimensions differ from the regional grid"
            )
        if any(alpha != 255 for alpha in rgba[3::4]):
            raise ValueError(
                "A completed Squaremap tile must contain opaque source columns"
            )
        for oy in range(
            max(0, (sz0 - z0) // factor), min(height, -(-(sz1 - z0) // factor))
        ):
            z = min(z1 - 1, z0 + oy * factor + factor // 2)
            if not sz0 <= z < sz1:
                continue
            for ox in range(
                max(0, (sx0 - x0) // factor), min(width, -(-(sx1 - x0) // factor))
            ):
                x = min(x1 - 1, x0 + ox * factor + factor // 2)
                if not sx0 <= x < sx1:
                    continue
                target = (oy * width + ox) * 4
                if pixels[target + 3]:
                    raise ValueError("Source maps overlap on the regional output grid")
                offset = ((z - sz0) * sw + x - sx0) * 4
                pixels[target : target + 4] = rgba[offset : offset + 4]
        sources.append(
            {"sha256": hashlib.sha256(raw).hexdigest(), "bounds": dict(area)}
        )
    compressor = zlib.compressobj()
    compressed = bytearray()
    for y in range(height):
        compressed.extend(
            compressor.compress(b"\0" + pixels[y * width * 4 : (y + 1) * width * 4])
        )
    compressed.extend(compressor.flush())
    encoded = (
        SIGNATURE
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _chunk(b"IDAT", compressed)
        + _chunk(b"IEND", b"")
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        "." + destination.name + "." + uuid.uuid4().hex + ".tmp"
    )
    try:
        with temporary.open("xb") as stream:
            stream.write(encoded)
        for attempt in range(20):
            try:
                os.replace(temporary, destination)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "width": width,
        "height": height,
        "blocksPerPixel": factor,
        "sha256": hashlib.sha256(encoded).hexdigest(),
        "bytes": len(encoded),
        "sourceTiles": len(sources),
        "sources": sources,
        "policy": "Nearest source column at each output cell centre, anchored to the full survey bounds; absent samples remain transparent. North up, east right. Original native maps retain finer detail.",
    }
