"""Render retained geographic classifications and measurement overlays."""

import base64
import html
import struct
import zlib

from .model import _known_ground, _number


def _png(colors, width, depth):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    rows = b"".join(
        b"\0"
        + bytes(
            channel
            for color in colors[y * width : (y + 1) * width]
            for channel in color
        )
        for y in range(depth)
    )
    data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, depth, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def geography_svg(bundle, analysis):
    """Self-contained derived maps and transect; not a game screenshot."""
    cols, width, depth = bundle["columns"], bundle["width"], bundle["depth"]
    valid = [c["groundY"] for c in cols if _known_ground(c)]
    low, high = (min(valid), max(valid)) if valid else (0, 1)
    ground = []
    for c in cols:
        value = (
            round(40 + 200 * (c["groundY"] - low) / max(1, high - low))
            if _known_ground(c)
            else None
        )
        ground.append((value, value, value) if value is not None else (230, 40, 180))
    water = [
        (40, 105, 215)
        if c.get("waterTopY") is not None
        else (160, 225, 250)
        if c.get("iceY") is not None
        else (95, 155, 100)
        if _known_ground(c)
        else (230, 40, 180)
        for c in cols
    ]
    palette = {
        "offshore": (40, 105, 215),
        "land": (180, 160, 120),
        "reference-water-hole": (160, 225, 250),
        "uncertain": (235, 180, 45),
        "outside-coverage": (110, 110, 110),
    }
    reference = [
        palette.get(kind, (110, 110, 110)) if isinstance(kind, str) else (110, 110, 110)
        for kind in analysis.get("shorelineClasses") or [None] * len(cols)
    ]

    def escape(value):
        return html.escape(str(value), quote=True)

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="840" viewBox="0 0 1120 840" role="img" aria-labelledby="title desc">',
        '<title id="title">Geographic terrain measurements</title>',
        '<desc id="desc">Derived ground, water and reference maps with a coordinate-linked transect. Thresholds identify leads, not terrain correctness.</desc>',
        '<rect width="1120" height="840" fill="#16211d"/>',
        '<g fill="#f0f3ef" font-family="system-ui,sans-serif">',
        '<text x="24" y="30" font-size="21">Geographic terrain measurements · derived evidence</text>',
        f'<text x="24" y="54" font-size="13">North ↑ · East → · run {escape(bundle["manifest"].get("runId", "unknown"))} · one source pixel per block</text>',
    ]
    b = bundle["bounds"]
    parts.append(
        f'<text x="24" y="75" font-size="13">X [{b["minX"]}, {b["maxXExclusive"]}) · Z [{b["minZ"]}, {b["maxZExclusive"]}) · ground Y {low}…{high}</text>'
    )
    for index, (title, colors) in enumerate(
        (
            ("Accepted ground height", ground),
            ("Selected water / ice / ground", water),
            ("Independent land reference", reference),
        )
    ):
        left, top, size = 24 + index * 367, 115, 340
        parts.append(
            f'<text x="{left}" y="103" font-size="15">{title}</text><image x="{left}" y="{top}" width="{size}" height="{size}" preserveAspectRatio="none" style="image-rendering:pixelated" href="{_png(colors, width, depth)}"/>'
        )
        for lead in analysis["discontinuities"][:8]:
            if lead["axis"] == "x":
                x1 = x2 = left + (lead["boundary"] - b["minX"]) / width * size
                y1, y2 = (
                    top + (lead["runStart"] - b["minZ"]) / depth * size,
                    top + (lead["runEndExclusive"] - b["minZ"]) / depth * size,
                )
            else:
                y1 = y2 = top + (lead["boundary"] - b["minZ"]) / depth * size
                x1, x2 = (
                    left + (lead["runStart"] - b["minX"]) / width * size,
                    left + (lead["runEndExclusive"] - b["minX"]) / width * size,
                )
            parts.append(
                f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="#ff765c" stroke-width="2"/>'
            )
        axis, fixed = (
            analysis["transect"]["axis"],
            analysis["transect"]["fixedCoordinate"],
        )
        if axis == "x":
            x1, x2 = left, left + size
            y1 = y2 = top + (fixed - b["minZ"] + 0.5) / depth * size
        else:
            y1, y2 = top, top + size
            x1 = x2 = left + (fixed - b["minX"] + 0.5) / width * size
        parts.append(
            f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="white" stroke-width="1" stroke-dasharray="4 4"/>'
        )
    parts.append(
        '<text x="24" y="478" font-size="12">Water blue · ice cyan · ground green · unknown magenta. Reference land tan · offshore blue · holes cyan · uncertainty yellow · unavailable grey.</text>'
    )
    parts.append(
        f'<text x="24" y="497" font-size="12">Shoreline: {escape(analysis["shoreline"]["status"])}. Structure masking: {escape(analysis["structureExclusion"]["status"])}. White dashed line: measured transect.</text>'
    )
    section, samples = analysis["transect"], analysis["transect"]["samples"]
    keys = (
        ("groundY", "#f3f3ef"),
        ("effectiveSolidTopY", "#f9ad53"),
        ("waterTopY", "#55b8ff"),
    )
    ys = [s[key] for s in samples for key, _ in keys if _number(s.get(key))]
    bottom, ceiling = min(ys, default=0) - 1, max(ys, default=1) + 1
    parts.append(
        f'<text x="24" y="533" font-size="16">{escape(section["selection"])} · {section["axis"].upper()} section, fixed {"Z" if section["axis"] == "x" else "X"}={section["fixedCoordinate"]}</text>'
    )
    parts.append('<path d="M55 560 V740 H1080" fill="none" stroke="#83978d"/>')
    for key, color in keys:
        path, active = [], False
        for i, sample in enumerate(samples):
            value = sample.get(key)
            if not _number(value):
                active = False
                continue
            x, y = (
                55 + i / max(1, len(samples) - 1) * 1025,
                740 - (value - bottom) / (ceiling - bottom) * 180,
            )
            path.append(f"{'L' if active else 'M'}{x:.2f},{y:.2f}")
            active = True
        parts.append(
            f'<path d="{" ".join(path)}" fill="none" stroke="{color}" stroke-width="2"/>'
        )
    first, last = samples[0][section["axis"]], samples[-1][section["axis"]]
    parts.append(
        f'<text x="10" y="565" font-size="12">{ceiling}</text><text x="10" y="740" font-size="12">{bottom}</text><text x="55" y="762" font-size="12">{first}</text><text x="1030" y="762" font-size="12">{last}</text><text x="24" y="790" font-size="13">White: generated ground · orange: supporting effective solid top · blue: selected water top. Gaps mean unavailable measurements.</text><text x="24" y="816" font-size="12">Red segments meet user thresholds. Exact geometry and numeric transect remain in the finding JSON. No blocks were edited.</text></g></svg>'
    )
    return "".join(parts)
