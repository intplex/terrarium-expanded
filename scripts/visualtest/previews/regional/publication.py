"""Atomically publish regional coverage indexes and local reports."""

from __future__ import annotations

import html
import json
import os
import uuid
from pathlib import Path

from visualtest.maps.map_presentation import (
    STYLE,
    map_cards,
    observed_window,
    planned_area_control,
)
from visualtest.maps.map_viewer import viewer_markup
from visualtest.previews.bundle import filesystem_path
from visualtest.previews.bundle.constants import DENSE_GENERATION
from visualtest.previews.controller import _reference
from visualtest.runtime.publication import atomic_json, replace_file
from visualtest.runtime.timing import timing_markup

from .receipts import _source_identity


def _report(output, index):
    coverage = index["coverage"]
    coverage_href = "preview.json"
    plan_href = "plan.json"
    if index.get("kind") == "preview-render":
        coverage_href = "render.json"
        parent_plan = Path(index["parent"]["path"]) / "plan.json"
        try:
            plan_href = Path(os.path.relpath(parent_plan, output)).as_posix()
        except ValueError:
            # Windows cannot express a relative path across drive letters.
            plan_href = parent_plan.as_uri()
    plan_href = html.escape(plan_href, quote=True)
    grid, window = index.get("grid"), index.get("observedSampleWindow")
    cards = map_cards(index.get("layers", {}), grid=grid, window=window)
    failures = [
        (key, state)
        for key, state in index["tileOutcomes"].items()
        if state in ("failed", "interrupted")
    ]
    sampling_note = (
        f"Estimated from a frozen {index.get('samplePercent', 100):g}% block sample. Unselected native columns are unobserved. North is up."
        if index.get("samplePercent", 100) < 100
        else "Every block column is retained in completed virtual chunks. Hatched holes are unfinished coverage. North is up."
        if index.get("generationMode") == DENSE_GENERATION
        else "Hatched holes are unobserved. Coarse spacing does not observe every block. North is up."
    )
    contents = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Regional terrain preview</title>'
        "<style>body{font:16px system-ui;margin:2rem;background:#172029;color:#eee}a{color:#9ddaff}"
        + STYLE
        + "</style>"
        + f"<h1>Regional terrain preview</h1><p>{html.escape(index['id'])}</p>"
        f"<p>{coverage['completeTiles']} / {coverage['plannedTiles']} tiles; {coverage['completedSamples']} / {coverage['plannedSamples']} retained samples, {coverage['validSamples']} valid. "
        f"{sampling_note}</p>"
        "<p>Production surface decisions; no Minecraft world or placed blocks. "
        f'<a href="{plan_href}">Frozen workload and assumptions</a> · <a href="{coverage_href}">Machine-readable coverage</a></p>'
        + (viewer_markup(output, index["viewer"]) if index.get("viewer") else "")
        + timing_markup(index.get("timings"))
        + "<details open><summary>Static maps and evidence</summary>"
        + planned_area_control(window, grid)
        + (cards if cards else "<p>No verified terrain map is available.</p>")
        + "<details><summary>Pending and failed tiles</summary><pre>"
        + f"{coverage['plannedTiles'] - coverage['completeTiles']} tiles remain incomplete. Full tile coverage is recorded in {coverage_href}.\n"
        + html.escape(json.dumps(failures, indent=2))
        + "</pre></details></details></html>"
    )
    temporary = output / ("report-" + uuid.uuid4().hex + ".tmp")
    filesystem_path(temporary).write_text(contents, encoding="utf-8")
    try:
        replace_file(temporary, output / "report.html")
    finally:
        filesystem_path(temporary).unlink(missing_ok=True)


def _publish(
    output,
    plan,
    records,
    verified,
    outcomes,
    *,
    layers=None,
    metrics=None,
    viewer=None,
    state=None,
    timings=None,
):
    completed = (
        state.completed_samples
        if state is not None
        else sum(
            tile.receipt["statistics"]["plannedSamples"] for tile in verified.values()
        )
    )
    valid = (
        state.valid_samples
        if state is not None
        else sum(
            tile.receipt["statistics"]["validSamples"] for tile in verified.values()
        )
    )
    states = {
        tile["id"]: (
            "complete"
            if tile["id"] in verified
            else outcomes.get(tile["id"], "pending")
        )
        for tile in plan["tiles"]
    }
    coverage = {
        "plannedTiles": len(plan["tiles"]),
        "completeTiles": len(verified),
        "failedTiles": sum(value == "failed" for value in states.values()),
        "interruptedTiles": sum(value == "interrupted" for value in states.values()),
        "plannedSamples": plan["cost"]["retainedSamples"],
        "completedSamples": completed,
        "validSamples": valid,
        "missingSamples": plan["cost"]["retainedSamples"] - valid,
        "complete": len(verified) == len(plan["tiles"]),
    }
    index = {
        "schemaVersion": 1,
        "kind": "preview-regional",
        "id": plan["id"],
        "status": "complete" if coverage["complete"] else "partial",
        "worldCreated": False,
        "plan": _reference(output, output / "plan.json"),
        "seed": plan["seed"],
        "blockBounds": plan["blockBounds"],
        "grid": plan["grid"],
        "globalGrid": plan["globalGrid"],
        "tiles": records,
        "coverage": coverage,
        "tileOutcomes": states,
        "sourceIdentity": state.source_identity()
        if state is not None
        else (
            _source_identity(list(verified.values()))
            if verified
            else {"status": "unavailable"}
        ),
        "layers": layers or {},
        "renderOptions": plan.get(
            "renderOptions", {"mapDetails": "all", "uncertaintyOverlay": True}
        ),
        "observedSampleWindow": observed_window(list(verified.values())),
        "lastBatch": metrics,
        "components": {
            "sampling": "complete" if coverage["complete"] else "partial",
            "rendering": "complete" if layers else "not-requested",
            "minecraftExpectations": "not-requested",
            "captures": "not-requested",
        },
    }
    if viewer:
        index["viewer"] = viewer
    if "generationMode" in plan:
        index["generationMode"] = plan["generationMode"]
        index["samplingPolicy"] = plan["samplingPolicy"]
        index["overviewGrid"] = plan["overviewGrid"]
        index["samplePercent"] = plan.get("samplePercent", 100)
        index["samplingSeed"] = plan.get("samplingSeed", plan["seed"])
    if timings is not None:
        index["timings"] = timings
    atomic_json(output / "preview.json", index)
    _report(output, index)
    return index
