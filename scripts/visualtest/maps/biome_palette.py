"""The diagnostic ID palette, preserving Java float32 HSV arithmetic exactly.

Shared golden values in fixtures/biome-palette-v1.json are verified by both
languages against BiomePalette.java. Colours identify IDs, not biome geography.
"""

import hashlib
import struct

VERSION = "vanilla-biome-id-sha256-hsv-v1"


def _f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def biome_color(identifier: str) -> str:
    """Return the existing versioned diagnostic colour for a namespaced ID."""
    hashed = hashlib.sha256(identifier.encode("utf-8")).digest()
    hue = (hashed[0] * 256 + hashed[1]) / 65536
    saturation = _f32(_f32(0.45) + _f32(_f32(hashed[2] / 255) * _f32(0.25)))
    brightness = _f32(_f32(0.7) + _f32(_f32(hashed[3] / 255) * _f32(0.2)))
    h = _f32(hue * 6)
    f = _f32(h - int(h))
    p = _f32(brightness * _f32(1 - saturation))
    q = _f32(brightness * _f32(1 - _f32(saturation * f)))
    t = _f32(brightness * _f32(1 - _f32(saturation * _f32(1 - f))))
    channels = (
        (brightness, t, p),
        (q, brightness, p),
        (p, brightness, t),
        (p, q, brightness),
        (t, p, brightness),
        (brightness, p, q),
    )[int(h)]
    rgb = [int(_f32(_f32(value * 255) + 0.5)) for value in channels]
    return "#" + "".join(f"{value:02x}" for value in rgb)
