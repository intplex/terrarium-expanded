"""Synthetic hash-verified preview and diagnostic bundle builders."""

import contextlib
import gzip
import io
import json
import struct
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import visualtest.previews.bundle as bundle
import visualtest.previews.controller as preview
from visualtest.tests.support.parity_model import (
    BOUNDS,
    EXTRACTION_POLICY,
    PRODUCTION_IDENTITY,
    SEA_LEVEL,
    SEED,
    SOURCE_POLICY,
    frozen_column,
    observed_column,
    source_inventory,
)
from visualtest.tests.test_preview import (
    effective_fixture,
    make_fixture,
    reference,
    write_json,
)


def write_gzip_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        gzip.compress(json.dumps(document, allow_nan=False).encode(), mtime=0)
    )


def _plane(root, receipt, name, values):
    field = receipt["fields"][name]
    size, packing = bundle.TYPES[field["type"]]
    path = root / "tiles/0000/attempt-1" / (name + ".bin.gz")
    payload = b"".join(struct.pack(packing, value) for value in values)
    path.write_bytes(gzip.compress(payload, mtime=0))
    field.update(
        reference(root, path),
        shape=[receipt["grid"]["height"], receipt["grid"]["width"]],
        decodedLength=len(values) * size,
    )


def parity_fixture(root, *, spacing=1, bounds=None):
    """Build a fully hash-verified preview and producer-shaped diagnostic pair."""
    root = Path(root)
    bounds = dict(bounds or BOUNDS)
    diagnostic_bounds = dict(
        bounds,
        width=bounds["maxXExclusive"] - bounds["minX"],
        depth=bounds["maxZExclusive"] - bounds["minZ"],
    )
    parent, run = root / "preview", root / "diagnostic"
    scenario = root / "scenario.json"
    write_json(
        scenario,
        dict(
            schemaVersion=1,
            id="frozen-parity",
            seed=SEED,
            settings=dict(base="bundled", worldPreset="terrarium_expanded:earth"),
            region=dict(blockBounds=bounds),
            additionalDatapacks=[],
            datapackOrder=[],
        ),
    )
    code = dict(
        status="complete",
        sourceTreeSha256="a" * 64,
        commit="b" * 40,
        dirty=False,
        filesHashed=1,
        policy="fixture-exact-source-bytes-v1",
        scope="preview-production-v1",
    )
    settings = effective_fixture()
    settings["sea_level"] = SEA_LEVEL
    profile_names = (
        "zoom",
        "sea_level",
        "ocean_floor_y",
        "below_sea_height_mode",
        "above_sea_height_mode",
        "terrain_base_url",
        "biomes_base_url",
        "surface_water_base_url",
        "coastline_base_url",
        "terrain_fixes",
        "world_border",
        "spawn_latitude",
        "spawn_longitude",
        "generation",
        "inland_water",
    )
    profile = {name: deepcopy(settings[name]) for name in profile_names}
    profile.update(
        max_mountain_y=settings["requested_max_mountain_y"], biome_integration="vanilla"
    )
    preset = dict(
        dimensions={
            "minecraft:overworld": dict(
                type="minecraft:overworld",
                generator=dict(
                    type="minecraft:noise",
                    settings="terrarium_expanded:earth_overworld",
                    biome_source=dict(
                        profile, type="terrarium_expanded:ecoregion_tiles"
                    ),
                ),
            )
        }
    )
    models = [
        frozen_column(x, z)
        for z in range(bounds["minZ"], bounds["maxZExclusive"])
        for x in range(bounds["minX"], bounds["maxXExclusive"])
    ]
    by_coordinate = {(row["x"], row["z"]): row for row in models}

    def worker(request_path):
        request = bundle.read_json(request_path)
        receipt, tile_ref = make_fixture(parent, request)
        width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
        receipt.update(
            blockBounds=bounds,
            grid=dict(
                width=width,
                height=height,
                blocksPerPixel=spacing,
                anchorX=bounds["minX"],
                anchorZ=bounds["minZ"],
                sampleRule="clamped-cell-centre-v1",
                rowOrder="z-south-x-east",
            ),
        )
        sampled = [
            by_coordinate[(x, z)]
            for z in bundle.tile_axes(receipt)[1]
            for x in bundle.tile_axes(receipt)[0]
        ]
        for name, metadata in receipt["fields"].items():
            if name == "waterBodyKind":
                values = [
                    {"NONE": 0, "LAKE": 1, "RIVER": 2}[row[name]] for row in sampled
                ]
            elif metadata.get("role") == "validity":
                field_name = (
                    name[:-5]
                    if name.endswith("Valid") and name != "columnValid"
                    else None
                )
                values = [
                    2 if field_name and row.get(field_name) is None else 1
                    for row in sampled
                ]
            elif name in (
                "inlandWaterEnabled",
                "sourceWaterDataAvailable",
                "sourceWaterPixelKnown",
            ):
                values = [1] * len(sampled)
            else:
                values = [
                    int(row[name]) if row.get(name) is not None else -999
                    for row in sampled
                ]
            _plane(parent, receipt, name, values)
        receipt["statistics"] = dict(
            plannedSamples=len(sampled),
            validSamples=len(sampled),
            missingSamples=0,
            degradedSamples=0,
            waterDataCompleteSamples=len(sampled),
            inlandWaterEnabledSamples=len(sampled),
            **{
                name: dict(
                    min=min(row[name] for row in sampled),
                    max=max(row[name] for row in sampled),
                )
                for name in ("terrainY", "effectiveSolidTopY")
            },
        )
        result_path = parent / "worker-result.json"
        result = bundle.read_json(result_path)
        settings_path = parent / result["inputs"]["effectiveSettings"]["path"]
        effective = bundle.read_json(settings_path)
        effective["settings"] = settings
        write_json(settings_path, effective)
        result["inputs"]["effectiveSettings"] = reference(parent, settings_path)
        preset_path = parent / result["inputs"]["preset"]["path"]
        write_json(preset_path, preset)
        result["inputs"]["preset"] = reference(parent, preset_path)
        quality_path = parent / receipt["sourceQuality"]["path"]
        quality = bundle.read_json(quality_path)
        source_path = parent / quality["inventory"]["generation"]["path"]
        wrapper = bundle.read_json(source_path)
        wrapper["inventory"] = source_inventory("preview-generation")
        write_json(source_path, wrapper)
        quality["inventory"]["generation"] = reference(parent, source_path)
        write_json(quality_path, quality)
        receipt["sourceQuality"] = reference(parent, quality_path)
        tile_path = parent / tile_ref["path"]
        write_json(tile_path, receipt)
        result["tile"] = reference(parent, tile_path)
        inventory_path = parent / result["inputs"]["inventory"]["path"]
        inventory = bundle.read_json(inventory_path)
        resources = []
        for name, contents in (
            (
                "/data/minecraft/dimension_type/overworld.json",
                dict(min_y=-64, height=384, logical_height=384),
            ),
            (
                "/data/terrarium_expanded/worldgen/noise_settings/earth_overworld.json",
                dict(
                    noise=dict(min_y=-64, height=384),
                    default_block=dict(Name="minecraft:stone"),
                    default_fluid=dict(Name="minecraft:water"),
                ),
            ),
        ):
            resource_path = parent / "inputs/resources" / name.lstrip("/")
            write_json(resource_path, contents)
            resources.append(dict(reference(parent, resource_path), resource=name))
        inventory.update(
            javaVersion="21.0.9",
            javaVendor="Fixture JVM",
            minecraftVersion="1.21.11",
            requestedIntegration="vanilla",
            effectiveIntegration="vanilla",
            packOrder=[],
            resources=resources,
            sourceQuality=receipt["sourceQuality"],
            productionIdentity=PRODUCTION_IDENTITY,
        )
        write_json(inventory_path, inventory)
        result["inputs"]["inventory"] = reference(parent, inventory_path)
        result["statistics"] = receipt["statistics"]
        write_json(result_path, result)
        return 0

    with (
        patch.object(preview, "code_identity", return_value=code),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        status = preview.execute_preview(
            parent,
            scenario=scenario,
            project=root,
            bounds=bounds,
            spacing=spacing,
            layers="none",
            runner=worker,
        )
    if status:
        raise AssertionError("Frozen preview fixture failed")
    run.mkdir(parents=True)
    source = dict(
        schemaVersion=1,
        policyVersion=SOURCE_POLICY,
        snapshotTick=143,
        bounds=deepcopy(diagnostic_bounds),
        inlandWaterPlacementEnabled=True,
        terrainFixesMode="isolated_columns",
        waterSuppressionEnabled=True,
        waterInfillEnabled=True,
        columns=deepcopy(models),
    )
    columns = dict(
        schemaVersion=1,
        extractionPolicyVersion=EXTRACTION_POLICY,
        bounds=deepcopy(diagnostic_bounds),
        order="z-major/x-minor; one record per column; null means unknown or inapplicable",
        snapshotTick=141,
        snapshotGameTime=721,
        columns=[observed_column(row) for row in models],
    )
    source_metadata = dict(
        schemaVersion=1,
        sourceReferencePolicyVersion=SOURCE_POLICY,
        snapshotTick=143,
        snapshotGameTime=723,
        sourceSamples="data/source-samples.json.gz",
        dimensionMinY=-64,
        dimensionMaxYExclusive=320,
        inlandWaterPlacementEnabled=True,
        terrainFixesMode="isolated_columns",
        waterSuppressionEnabled=True,
        waterInfillEnabled=True,
        productionIdentity=PRODUCTION_IDENTITY,
        dimension="minecraft:overworld",
    )
    result = bundle.read_json(parent / "worker-result.json")
    inventory = bundle.read_json(parent / result["inputs"]["inventory"]["path"])
    source_metadata["modelResources"] = [
        {name: record[name] for name in ("resource", "sha256")}
        for record in inventory["resources"]
    ]
    manifest = dict(
        schemaVersion=1,
        runId="frozen-run",
        status="passed",
        evidenceMode="diagnostics",
        scenarioId="frozen-parity",
        requestedSeed=SEED,
        resolvedPresetPath="configuration/resolved-earth-preset.json",
        settings=dict(worldPreset="terrarium_expanded:earth", base="bundled"),
        serverProperties={"generate-structures": True},
        configurationSource=dict(kind="bundled", packs=[]),
        code=dict(commit="b" * 40, dirty=False),
        runtime=dict(
            java_version="21.0.9",
            java_vendor="Fixture JVM",
            minecraft_version="1.21.11",
        ),
        region=dict(
            interior=deepcopy(diagnostic_bounds),
            haloChunks=2,
            zoom=10,
            completion=dict(complete=True),
        ),
        reviewSession=dict(state="closed"),
    )
    observed = dict(
        actual_seed=SEED,
        dimension="minecraft:overworld",
        dimension_min_y=-64,
        dimension_height=384,
        resolved_max_mountain_y=settings["max_mountain_y"],
        generate_structures=True,
        biome_integration="vanilla",
        resolved_biome_integration="vanilla",
        profile_options=profile,
        generator=preset["dimensions"]["minecraft:overworld"]["generator"],
        loaded_packs=[],
    )
    manifest["world"] = deepcopy(observed)
    manifest["runtime"]["mods"] = [dict(id="minecraft", version="1.21.11")]
    results = dict(
        schemaVersion=1,
        runId="frozen-run",
        status="passed",
        assertions=[
            dict(id="active-earth-profile", status="passed", observed=observed)
        ],
    )
    launcher = dict(
        run_id="frozen-run",
        status="success",
        task_failed=False,
        finished_at="2026-12-26T00:00:00Z",
    )
    write_json(run / "configuration/resolved-earth-preset.json", preset)
    manifest["resolvedPresetSha256"] = bundle.digest(
        run / "configuration/resolved-earth-preset.json"
    )
    write_json(run / "manifest.json", manifest)
    write_json(run / "results.json", results)
    write_json(run / "launch-status.json", launcher)
    pair = SimpleNamespace(
        root=root,
        preview=parent,
        run=run,
        source=source,
        columns=columns,
        metadata=source_metadata,
        manifest=manifest,
        results=results,
        launcher=launcher,
        settings=settings,
        code=code,
    )
    rewrite_run(pair)
    return pair


def rewrite_run(pair):
    write_gzip_json(pair.run / "data/source-samples.json.gz", pair.source)
    write_gzip_json(pair.run / "data/columns.json.gz", pair.columns)
    pair.metadata["sourceSamplesSha256"] = bundle.digest(
        pair.run / "data/source-samples.json.gz"
    )
    source_path = pair.run / "data/model-source-inventory.json"
    if not source_path.exists():
        write_json(source_path, source_inventory("diagnostic-source-reference"))
    pair.metadata["modelSourceInventory"] = dict(
        reference(pair.run, source_path), bytes=source_path.stat().st_size
    )
    write_json(pair.run / "data/investigation-inputs.json", pair.metadata)
    write_json(
        pair.run / "data/diagnostics.json",
        dict(
            extractionPolicyVersion=pair.columns["extractionPolicyVersion"],
            bounds=pair.columns["bounds"],
            columnsPath="data/columns.json.gz",
            **{
                name: pair.columns[name]
                for name in ("snapshotTick", "snapshotGameTime")
                if name in pair.columns
            },
        ),
    )
