"""Publish verified comparison products through shared plane and viewer writers."""

from __future__ import annotations

from pathlib import Path

from visualtest.maps.comparison_maps import (
    _images,
    _json,
    _plane,
    _transitions,
    _validated,
)
from visualtest.maps.comparison_viewer import _report, _viewer


def write_comparison_products(output, comparison, grid, planes, validity, regions=None):
    """Return product references for ``comparison.products``; caller saves its index.

    ``planes`` maps field names to sequences under ``values``, ``kind``
    (numeric/categorical), optional ``units``, categorical ``dictionary`` and
    ``unchangedCodes``. ``validity`` maps the same fields to 0/1/2 sequences.
    Numeric values are signed integer after-minus-before differences and use
    int64 on disk, preserving even the difference of extreme int32 heights.
    """
    output = Path(output)
    bounds, fields = _validated(grid, planes, validity)
    regions = regions or {}
    receipts, layers = {}, {}
    for name, field in fields.items():
        slug, codes = field["slug"], field["validity"]
        primitive = "int64" if field["kind"] == "numeric" else "uint32"
        receipt = _plane(
            output,
            f"planes/{slug}.bin.gz",
            field["values"],
            codes,
            grid["width"],
            primitive,
        )
        receipt.update(
            shape=[grid["height"], grid["width"]],
            units=field["units"],
            role="signed-delta" if field["kind"] == "numeric" else "transition",
            validity=_plane(
                output,
                f"planes/{slug}-valid.bin.gz",
                codes,
                bytearray([1]) * len(codes),
                grid["width"],
                "uint8",
            ),
        )
        if field["kind"] == "categorical":
            receipt["dictionary"] = field["dictionary"]
        receipts[name] = receipt
        layers.update(_images(output, name, field, grid, receipt))
    plane_reference = _json(
        output,
        "planes.json",
        dict(
            schemaVersion=1,
            kind="preview-comparison-planes",
            id=comparison["id"],
            grid=grid,
            fields=receipts,
        ),
    )
    region_reference = _json(
        output,
        "regions.json",
        dict(
            schemaVersion=1,
            kind="preview-comparison-regions",
            id=comparison["id"],
            fields=regions,
        ),
    )
    transitions = _transitions(output, comparison)
    viewer = _viewer(output, comparison, grid, bounds, fields, layers)
    report = _report(
        output,
        comparison,
        grid,
        regions,
        layers,
        viewer,
        plane_reference,
        region_reference,
        transitions,
    )
    return dict(
        planes=plane_reference,
        regions=region_reference,
        transitions=transitions,
        layers=layers,
        viewer=viewer,
        report=report,
    )
