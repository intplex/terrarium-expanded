"""Offline source support and bounded replay evidence on retained sample grids.

Coverage comes from original planes. Recovery colours require an observed
decision in the separate pre-refinement replay; batch input identity never
supplies a per-column recovery claim.
"""

from __future__ import annotations

from collections import Counter
from html import escape
import json
from pathlib import Path

from preview_bundle import VerifiedTile
from raster_png import rgba_png, write_new
from relief import ReliefRaster, tile_destinations

COVERAGE_STOPS = [
    {
        "category": "valid",
        "label": "Valid model and recorded source support",
        "color": "#368c63",
    },
    {
        "category": "degraded",
        "label": "Valid model; incomplete or unobserved source support",
        "color": "#e0a83b",
    },
    {
        "category": "unavailable",
        "label": "Attempted; required model value unavailable",
        "color": "#c95263",
    },
    {
        "category": "outside-coverage",
        "label": "Observed outside production coverage",
        "color": "#697888",
    },
    {
        "category": "pending",
        "label": "Unattempted region / absent tile",
        "color": "#c9d0d5",
    },
]
RECOVERY_STOPS = [
    {
        "category": "actual-replacement",
        "label": "Replay observed changed metres and applied recovery",
        "color": "#ec694b",
    },
    {
        "category": "osm-shallow",
        "label": "Replay observed OSM shallow-channel decision",
        "color": "#19b9c1",
    },
    {
        "category": "osm-decision",
        "label": "Replay observed OSM classification with preserved metres",
        "color": "#a17bdf",
    },
    {
        "category": "configured-preserved",
        "label": "Replay observed configured recovery preserve input",
        "color": "#c8ae63",
    },
    {
        "category": "applied-preserved",
        "label": "Replay observed applied recovery with unchanged metres",
        "color": "#e4cb40",
    },
    {
        "category": "observed-no-replacement",
        "label": "Replay examined a decision; no replacement observed",
        "color": "#7b9592",
    },
    {
        "category": "unclassified",
        "label": "Unexamined, failed or insufficient decision evidence",
        "color": None,
    },
]
CONVENTIONS = {
    "version": "source-quality-v1",
    "coordinates": "north up; X east; Z south; one PNG pixel per retained sample",
    "coverage": "Original base validity and water support only; valid model values can have degraded support. Missing support never supplies a recovery reason.",
    "disabled": "Disabled inland water requires no water input; default support flags do not establish that a water tile was read.",
    "inventoryScope": "Consumed inputs form a conservative batch inventory including shared snapshots, halo samples and lake lookups; never per-column attribution or proof of equal terrain.",
    "recovery": "Optional preview-replay production sampling before snapshot-level refinement in the algorithm; execution occurs after original sampling. These are replay decisions, not original generation-time decisions.",
    "unclassified": "Unretained replay points, failed replay points and decisions without evidence remain unclassified and transparent on the recovery overlay.",
    "identity": "Code and consumed-source hashes are separate. A source hash verifies a later copy but cannot reconstruct source bytes.",
}


def recovery_category(observation: dict) -> str:
    """Classify explicit successful decisions, keeping OSM shallow visible."""
    trace = observation.get("provenance")
    if observation.get("status") != "complete" or not isinstance(trace, dict):
        return "unclassified"
    if trace.get("inBounds") is not True or trace.get("phase") != "preview-replay":
        return "unclassified"
    configured, automatic = (
        trace.get("configuredOverride") or {},
        trace.get("automaticRecovery") or {},
    )
    reasons = (configured.get("reason"), automatic.get("reason"))
    raw, effective = trace.get("rawMeters"), trace.get("effectiveMeters")
    measured = all(type(value) in (int, float) for value in (raw, effective))
    osm = any(
        isinstance(reason, str) and reason.startswith("osm-") for reason in reasons
    )
    applied = "applied" in reasons
    if "osm-shallow" in reasons:
        return "osm-shallow"
    if measured and raw != effective and (applied or osm):
        return "actual-replacement"
    if not measured:
        return "unclassified"
    if applied:
        return "applied-preserved" if raw == effective else "unclassified"
    if any(
        reason
        in ("positive-input-preserved", "negative-input-preserved", "osm-primary-depth")
        for reason in reasons
    ):
        return "configured-preserved"
    if osm and raw == effective:
        return "osm-decision"
    examined = {
        "nonzero-input",
        "zoom-below-recovery-range",
        "ecoregion-unavailable",
        "ecoregion-has-data",
        "surface-water-gate-failed",
        "no-negative-recovery-sample",
    }
    if raw == effective and any(reason in examined for reason in reasons):
        return "observed-no-replacement"
    return "unclassified"


def _pixels(categories, stops, alpha=255):
    colors = {stop["category"]: stop["color"] for stop in stops}
    return b"".join(
        bytes.fromhex(colors[value][1:]) + bytes([alpha]) if colors[value] else bytes(4)
        for value in categories
    )


def _coverage_category(raster, index, column_code):
    if column_code == 2:
        return "outside-coverage", ["production snapshot reported out-of-bounds"]
    if (
        column_code != 1
        or raster.heights[index] is None
        or raster.terrain_heights[index] is None
    ):
        return "unavailable", ["required terrain or effective-bed value unobserved"]
    enabled = raster.inland_water_enabled[index]
    reasons = []
    if enabled is None:
        reasons.append("inland-water enablement unobserved")
    elif enabled:
        for value, missing, incomplete in (
            (
                raster.water_data_complete[index],
                "snapshot water completeness unobserved",
                "snapshot water inputs incomplete, including halo/lake lookups",
            ),
            (
                raster.source_water_data_available[index],
                "source-water availability unobserved",
                "source-water input unavailable",
            ),
            (
                raster.source_water_pixel_known[index],
                "source-water pixel support unobserved",
                "source-water pixel unknown",
            ),
        ):
            if value is None:
                reasons.append(missing)
            elif not value:
                reasons.append(incomplete)
    return ("degraded" if reasons else "valid"), reasons


class QualityRenderer:
    def render(
        self,
        tile: VerifiedTile,
        output: Path,
        *,
        map_details="all",
        uncertainty_overlay=True,
    ):
        return self.render_tiles(
            [tile],
            output,
            map_details=map_details,
            uncertainty_overlay=uncertainty_overlay,
        )

    def render_tiles(
        self,
        tiles: list[VerifiedTile],
        output: Path,
        block_bounds: dict | None = None,
        *,
        map_details="all",
        uncertainty_overlay=True,
    ):
        from preview_layers import LayerResult

        if map_details not in ("none", "json", "html", "all"):
            raise ValueError("map_details must be none, json, html or all")
        detailed = map_details != "none"
        detailed_json = map_details in ("json", "all")
        detailed_html = map_details in ("html", "all")

        raster = ReliefRaster.from_tiles(tiles, block_bounds)
        samples = raster.width * raster.height
        categories = ["pending"] * samples if detailed else []
        reasons = (
            [["no attempted tile retained at this sample"] for _ in range(samples)]
            if detailed
            else []
        )
        recovery = ["unclassified"] * samples if detailed else []
        observations = {}
        observation_links: list[str | None] = [None] * samples if detailed else []
        counts = Counter({"pending": samples})
        recovery_counts = Counter({"unclassified": samples})
        colors = {
            stop["category"]: bytes.fromhex(stop["color"][1:]) + b"\xff"
            for stop in COVERAGE_STOPS
        }
        pixels = bytearray(colors["pending"] * samples) if not detailed else bytearray()
        recovery_pixels = None
        recovery_colors = {
            stop["category"]: (
                bytes.fromhex(stop["color"][1:]) + bytes([210])
                if stop["color"]
                else bytes(4)
            )
            for stop in RECOVERY_STOPS
        }
        records, datasets = [], []
        source_quality_available = False
        for number, tile in enumerate(tiles):
            grid = tile.receipt["grid"]
            destinations = tile_destinations(
                tile, raster.bounds, raster.width, grid["blocksPerPixel"]
            )
            column_codes = list(tile.planes["columnValid"].iter_values())
            for local, destination in enumerate(destinations):
                category, sample_reasons = _coverage_category(
                    raster, destination, column_codes[local]
                )
                counts["pending"] -= 1
                counts[category] += 1
                if detailed:
                    categories[destination], reasons[destination] = (
                        category,
                        sample_reasons,
                    )
                else:
                    pixels[destination * 4 : destination * 4 + 4] = colors[category]
            quality = getattr(tile, "quality", None)
            if not quality:
                continue
            source_quality_available = True
            prefix = f"tile-{number}"
            raw_quality = (
                {
                    key: value
                    for key, value in quality.items()
                    if key
                    not in (
                        "generationInventory",
                        "replayInventory",
                        "provenance",
                        "provenanceReference",
                    )
                }
                if detailed
                else None
            )
            provenance_ref = quality.get("provenanceReference")
            if raw_quality is not None and provenance_ref:
                raw_quality["provenance"] = provenance_ref
            if detailed:
                records.append(
                    {
                        "anchor": prefix + "-source-quality",
                        "role": "source-quality",
                        "document": raw_quality,
                        "reference": tile.receipt.get("sourceQuality"),
                    }
                )
            inventory_refs = quality.get("inventory") or {}
            for key, role in (
                ("generationInventory", "generation"),
                ("replayInventory", "replay"),
            ):
                wrapper = quality.get(key) if detailed else None
                if not isinstance(wrapper, dict):
                    continue
                inventory = wrapper["inventory"]
                anchor = prefix + "-" + role + "-inventory"
                records.append(
                    {
                        "anchor": anchor,
                        "role": role + "-inventory",
                        "document": wrapper,
                        "reference": inventory_refs.get(role),
                    }
                )
                for entry_number, entry in enumerate(inventory.get("records", [])):
                    datasets.append(
                        {
                            "dataset": entry.get("dataset"),
                            "phase": role,
                            "scope": inventory.get("scope"),
                            "record": (
                                f"quality-records.html#{anchor}-entry-{entry_number}"
                                if detailed_html
                                else None
                            ),
                            "input": entry,
                        }
                    )
            provenance = quality.get("provenance")
            if not isinstance(provenance, dict):
                continue
            anchor = prefix + "-provenance"
            if detailed:
                records.append(
                    {
                        "anchor": anchor,
                        "role": "provenance",
                        "document": provenance,
                        "reference": provenance_ref,
                    }
                )
            for record_number, observation in enumerate(
                provenance.get("observations", [])
            ):
                local = observation["sampleIndex"]
                if not 0 <= local < len(destinations):
                    raise ValueError(
                        "Replay sample index falls outside the quality tile"
                    )
                destination = destinations[local]
                expected = (
                    raster.x_coordinates[destination % raster.width],
                    raster.z_coordinates[destination // raster.width],
                )
                if (observation.get("x"), observation.get("z")) != expected:
                    raise ValueError(
                        "Replay coordinates do not match the retained quality sample"
                    )
                if destination in observations:
                    raise ValueError("Duplicate replay observation in quality tile")
                observations[destination] = observation
                category = recovery_category(observation)
                recovery_counts["unclassified"] -= 1
                recovery_counts[category] += 1
                if detailed:
                    recovery[destination] = category
                    if detailed_html:
                        observation_links[destination] = (
                            f"quality-records.html#{anchor}-observation-{record_number}"
                        )
                elif category != "unclassified":
                    if recovery_pixels is None:
                        recovery_pixels = bytearray(samples * 4)
                    recovery_pixels[destination * 4 : destination * 4 + 4] = (
                        recovery_colors[category]
                    )
        retained_observations = list(observations.values())
        coverage = {
            "plannedSamples": samples,
            "validSamples": counts["valid"] + counts["degraded"],
            "supportValidSamples": counts["valid"],
            "degradedSamples": counts["degraded"],
            "missingSamples": counts["unavailable"]
            + counts["outside-coverage"]
            + counts["pending"],
            "categorySampleCounts": {
                stop["category"]: counts[stop["category"]] for stop in COVERAGE_STOPS
            },
            "inlandWaterDisabledSamples": raster.inland_water_enabled.count(0),
            "replayObservationSamples": len(retained_observations),
            "replayCompleteSamples": sum(
                observation.get("status") == "complete"
                for observation in retained_observations
            ),
            "replayFailedSamples": sum(
                observation.get("status") == "failed"
                for observation in retained_observations
            ),
            "recoveryClassifiedSamples": samples - recovery_counts["unclassified"],
            "recoveryCategorySampleCounts": {
                stop["category"]: recovery_counts[stop["category"]]
                for stop in RECOVERY_STOPS
            },
            "sourceIdentity": (
                "recorded-batch-inventory"
                if source_quality_available
                else "unobserved in this historical bundle"
            ),
            "units": "retained samples",
        }
        overlay = (
            "quality-recovery.png" if coverage["recoveryClassifiedSamples"] else None
        )
        legend = {
            "title": "Source coverage and recovery evidence",
            "paletteVersion": "source-quality-categorical-v1",
            "coverageSwatches": COVERAGE_STOPS,
            "recoverySwatches": RECOVERY_STOPS,
            "recoveryOverlay": (
                {"image": overlay, "phase": "preview-replay"} if overlay else None
            ),
            "conventions": CONVENTIONS,
            "data": "quality.json",
        }
        if detailed_html:
            legend["report"] = "quality.html"
        summary = {
            "schemaVersion": 1,
            "kind": "preview-source-quality-map",
            "id": tiles[0].receipt["id"],
            "layer": "quality",
            "blockBounds": raster.bounds,
            "grid": raster.grid,
            "legend": legend,
            "coverage": coverage,
            "mapDetails": map_details,
        }
        document = (
            dict(
                summary,
                xCoordinates=raster.x_coordinates,
                zCoordinates=raster.z_coordinates,
                datasets=datasets,
                records=records,
                values={
                    "coverageCategory": categories,
                    "supportReasons": reasons,
                    "inlandWaterEnabled": raster.inland_water_enabled,
                    "waterDataComplete": raster.water_data_complete,
                    "sourceWaterDataAvailable": raster.source_water_data_available,
                    "sourceWaterPixelKnown": raster.source_water_pixel_known,
                    "recoveryCategory": recovery,
                    "replayObservation": [observations.get(i) for i in range(samples)],
                    "replayRecord": observation_links,
                },
            )
            if detailed
            else summary
        )
        output.mkdir(parents=True, exist_ok=True)
        image = output / "quality.png"
        write_new(
            image,
            rgba_png(
                raster.width,
                raster.height,
                _pixels(categories, COVERAGE_STOPS) if detailed else pixels,
            ),
        )
        if overlay:
            overlay_pixels = (
                _pixels(recovery, RECOVERY_STOPS, 210) if detailed else recovery_pixels
            )
            assert overlay_pixels is not None
            write_new(
                output / overlay,
                rgba_png(
                    raster.width,
                    raster.height,
                    overlay_pixels,
                ),
            )
        write_new(
            output / "quality.json",
            (
                json.dumps(
                    document if detailed_json else summary,
                    allow_nan=False,
                    separators=(",", ":"),
                )
                + "\n"
            ).encode("utf-8"),
        )
        if detailed_html:
            write_new(
                output / "quality.html",
                _html(document, detailed_json=detailed_json).encode("utf-8"),
            )
            write_new(
                output / "quality-records.html", _records_html(records).encode("utf-8")
            )
        return LayerResult(image, legend, coverage)


def _records_html(records: list[dict]) -> str:
    sections = []
    for record in records:
        title, anchor, document = record["role"], record["anchor"], record["document"]
        sections.append(
            f'<section id="{anchor}"><h2>{escape(title)}</h2><p>Verified original reference: <code>{escape(json.dumps(record["reference"]))}</code></p><pre>{escape(json.dumps(document, indent=2))}</pre>'
        )
        label = "observation" if record["role"] == "provenance" else "entry"
        items = (
            document.get("observations", [])
            if label == "observation"
            else document.get("inventory", {}).get("records", [])
        )
        for number, item in enumerate(items):
            sections.append(
                f'<details id="{anchor}-{label}-{number}" open><summary>{label} {number}</summary><pre>{escape(json.dumps(item, indent=2))}</pre></details>'
            )
        sections.append("</section>")
    return (
        '<!doctype html><meta charset="utf-8"><title>Verified source record values</title><style>body{font:16px system-ui;margin:2rem;max-width:1100px}pre,code{white-space:pre-wrap;overflow-wrap:anywhere}section{border-top:1px solid #aaa;margin-top:2rem}</style><h1>Verified source record values</h1><p>These are decoded records from verified parent receipts. Original paths and byte hashes identify the originals. Inventory scope includes shared snapshots, halo samples and lake lookups; no per-column input attribution is inferred.</p><a href="quality.html">Source quality map</a>'
        + "".join(sections)
    )


def _html(document: dict, *, detailed_json=True) -> str:
    legend, coverage = document["legend"], document["coverage"]

    def swatches(stops, counts):
        return "".join(
            f'<tr><td><span class="swatch" style="background:{stop["color"] or "transparent"}"></span>{escape(stop["label"])}</td><td>{counts[stop["category"]]}</td></tr>'
            for stop in stops
        )

    dataset_rows = (
        "".join(
            f'<li><a href="{escape(row["record"], quote=True)}">{escape(str(row["dataset"]))}</a> · {row["phase"]} · scope: {escape(str(row["scope"]))}</li>'
            for row in document["datasets"]
        )
        or "<li>No consumed-input identities were retained.</li>"
    )
    data = (
        json.dumps(document, allow_nan=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    overlay = legend["recoveryOverlay"]
    overlay_image = (
        '<img class="overlay" id="recovery" src="quality-recovery.png" alt="" hidden>'
        if overlay
        else ""
    )
    overlay_toggle = (
        '<label><input type="checkbox" id="show-recovery">Show observed replay decisions</label>'
        if overlay
        else "<p>No classified recovery replay is available. Unexamined decisions remain unclassified.</p>"
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Source coverage and recovery evidence</title>'
        "<style>body{font:16px system-ui;margin:2rem;max-width:1100px;color:#203036;line-height:1.5}.stack{position:relative;width:min(100%,768px);line-height:0}.map{width:100%;display:block;height:auto;cursor:crosshair;image-rendering:pixelated}.overlay{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;image-rendering:pixelated}.swatch{display:inline-block;width:1rem;height:1rem;vertical-align:middle;margin-right:.5rem;border:1px solid #777}td{padding:.2rem 1rem .2rem 0}pre,code{white-space:pre-wrap;overflow-wrap:anywhere}pre{background:#f2f4f3;padding:.7rem}a{color:#175974}</style>"
        "<h1>Source coverage and recovery evidence</h1><p>↑ N · X east; Z south. One PNG pixel is one retained sample. Spacing above one leaves unobserved columns between samples.</p>"
        f"<p>Original model values: {coverage['validSamples']} / {coverage['plannedSamples']} retained samples; degraded support: {coverage['degradedSamples']}. Inland water disabled: {coverage['inlandWaterDisabledSamples']}.</p>"
        '<div class="stack"><img class="map" id="map" src="quality.png" alt="Original source coverage">'
        + overlay_image
        + "</div><p>"
        + overlay_toggle
        + "</p>"
        "<p>Coverage describes the original retained model. The separate recovery overlay describes optional <code>preview-replay</code> decisions before snapshot-level refinement in the algorithm. Execution occurs later; it does not establish original generation-time recovery. A configured recovery rule alone never colours the overlay.</p>"
        f"<p>Replay observations: {coverage['replayObservationSamples']} / {coverage['plannedSamples']} samples; complete {coverage['replayCompleteSamples']}, failed {coverage['replayFailedSamples']}, classified decisions {coverage['recoveryClassifiedSamples']}.</p>"
        '<pre id="coordinate" role="status" aria-live="polite">Click a sample to inspect coordinates, support and its exact replay record.</pre><p id="record-link"></p>'
        "<h2>Original coverage · retained samples</h2><table>"
        + swatches(legend["coverageSwatches"], coverage["categorySampleCounts"])
        + "</table><h2>Replay decisions · retained samples</h2><table>"
        + swatches(legend["recoverySwatches"], coverage["recoveryCategorySampleCounts"])
        + "</table>"
        "<h2>Consumed datasets</h2><p>Inventories cover the batch, shared snapshots, halo samples and lake lookups. They do not attribute a particular dataset read to the selected column. Code and source hashes are separate; hashes alone cannot reconstruct bytes.</p><ul>"
        + dataset_rows
        + "</ul>"
        '<p><a href="quality.png">Coverage PNG</a> · <a href="quality.json">Coordinates, values and legend</a> · <a href="quality-records.html">Verified source record values</a></p>'
        f"<details><summary>Coverage and conventions</summary><pre>{escape(json.dumps({'coverage': coverage, 'conventions': CONVENTIONS}, indent=2))}</pre></details>"
        '<script type="application/json" id="data">' + data + "</script>"
        r"""<script>
const data=JSON.parse(document.getElementById('data').textContent),map=document.getElementById('map');
const toggle=document.getElementById('show-recovery');if(toggle)toggle.addEventListener('change',event=>{document.getElementById('recovery').hidden=!event.target.checked;});
map.addEventListener('click',event=>{
 const box=map.getBoundingClientRect();
 const u=Math.min(data.grid.width-1,Math.max(0,Math.floor((event.clientX-box.left)/box.width*data.grid.width)));
 const v=Math.min(data.grid.height-1,Math.max(0,Math.floor((event.clientY-box.top)/box.height*data.grid.height))),i=v*data.grid.width+u;
 const rows=[`X ${data.xCoordinates[u]}, Z ${data.zCoordinates[v]}; retained sample (${u}, ${v})`];
 for(const [field,values]of Object.entries(data.values))if(field!=='replayRecord')rows.push(`${field}: ${JSON.stringify(values[i])}`);
 document.getElementById('coordinate').textContent=rows.join('\n');
 const links=document.getElementById('record-link');links.replaceChildren();
 if(data.values.replayRecord[i]){const a=document.createElement('a');a.href=data.values.replayRecord[i];a.textContent='Exact retained replay observation';links.appendChild(a);}
});
</script></html>"""
    ).replace(
        "Coordinates, values and legend",
        "Coordinates, values and legend" if detailed_json else "Map summary and legend",
    )
