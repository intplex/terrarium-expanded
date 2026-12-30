"""Render source coverage and bounded replay decisions on a retained grid."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from visualtest.maps.quality_policy import (
    CONVENTIONS,
    COVERAGE_STOPS,
    RECOVERY_STOPS,
    _coverage_category,
    _pixels,
    recovery_category,
)
from visualtest.maps.quality_report import _html, _records_html
from visualtest.maps.raster_png import rgba_png, write_new
from visualtest.maps.relief import ReliefRaster, tile_destinations
from visualtest.previews.bundle import VerifiedTile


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
        from visualtest.maps.preview_layers import LayerResult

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
