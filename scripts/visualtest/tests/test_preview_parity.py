"""Frozen model parity, strict input support and independent placement observations."""

from copy import deepcopy
import contextlib
import gzip
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPT_ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(SCRIPT_ROOT / "lib"))
import preview  # noqa: E402
import preview_bundle as bundle  # noqa: E402
from test_preview import effective_fixture, make_fixture, reference, write_json  # noqa: E402


BOUNDS = dict(minX=-20, minZ=-20, maxXExclusive=13, maxZExclusive=-11)
SEED = "9007199254740993"
SEA_LEVEL = 71
SOURCE_POLICY = "production-source-reference-v11"
EXTRACTION_POLICY = "generated-columns-v2"
PRODUCTION_IDENTITY = dict(
    schemaVersion=1, kind="shared-production-identity", policy="common-loaded-class-bytes-v1",
    status="complete", sha256="c" * 64, classes=41,
)
MODEL_FIELDS = (
    "terrainY", "effectiveSolidTopY", "oceanMask", "waterBodyKind",
    "inlandWaterInterior", "inlandWaterY", "mappedWaterSurfaceY",
)


def frozen_column(x, z):
    """Hand-authored accepted references, including different refined/bed heights.

    This frozen output fixture tests the offline comparison contract; production
    refinement itself is exercised by the Java terrain tests and real pilot.
    """
    if x < -12:
        terrain, bed, ocean, kind, interior, inland = 60, 58, True, "NONE", False, None
    elif x < -4:
        # Accepted coastline correction: raw low elevation has become land.
        terrain, bed, ocean, kind, interior, inland = 72, 72, False, "NONE", False, None
    elif x < 4:
        terrain, bed, ocean, kind, interior, inland = 78, 76, False, "LAKE", True, 82
    elif x < 12:
        # Isolated-column refinement and mapped-bed adjustment remain separate.
        terrain, bed, ocean, kind, interior, inland = 88, 87, False, "NONE", False, None
    else:
        terrain, bed, ocean, kind, interior, inland = 73, 72, False, "RIVER", False, 75
    return dict(
        x=x, z=z, terrainY=terrain, effectiveSolidTopY=bed, oceanMask=ocean,
        waterBodyKind=kind, inlandWaterInterior=interior, inlandWaterY=inland,
        mappedWaterSurfaceY=SEA_LEVEL - 1 if ocean else inland,
        waterDataComplete=True,
    )


def observed_column(model):
    bed, water = model["effectiveSolidTopY"], model["mappedWaterSurfaceY"]
    return dict(
        x=model["x"], z=model["z"], groundY=bed, groundBlockId="minecraft:stone",
        unknownGround=False, visibleY=water if water is not None else bed,
        visibleBlockId="minecraft:water" if water is not None else "minecraft:stone",
        visibleHasFluid=water is not None, treeCover=False,
        waterTopY=water, waterSource=True if water is not None else None,
        waterAmount=8 if water is not None else None, iceY=None,
        waterRunBottomY=bed + 1 if water is not None else None,
        waterFloorY=bed if water is not None else None,
        waterDepthVoxels=water - bed if water is not None else None,
        surfaceWater="open-water" if water is not None else "dry-ground",
        floorAirGaps=0, floorOtherFluidVoxels=0, floorWaterloggedVoxels=0,
        biomeId="minecraft:ocean" if model["oceanMask"] else "minecraft:plains",
        sampleY=water if water is not None else bed + 1,
        oceanBiome=model["oceanMask"], oceanMonumentBiomeEligible=False,
        fluidIntervals=[],
    )


def source_inventory(phase="source-reference", *, changed=False):
    records = []
    for dataset, resource, payload in (
        ("terrarium", "10/511/511", b"frozen terrain decoder input"),
        ("surface-water", "10/511/511", b"frozen water decoder input"),
        ("osm-coastline-mask", "6/31/31", b"frozen coastline decoder input"),
        ("runtime-config", "terrarium-expanded.properties", b"shared-tile-threads=4\n"),
        ("recovery-rules", "bad_tile_registry/cache.bin", b"frozen no recovery rules"),
    ):
        records.append(dict(
            id="input-" + str(len(records)), dataset=dataset,
            provider="https://example.test/" + dataset,
            zoom=-1 if dataset in ("runtime-config", "recovery-rules") else 10,
            resource=resource, observations=1,
            versions=[dict(sha256=hashlib.sha256(payload).hexdigest(), bytes=len(payload))],
            changedBytes=False, outcomes=["decoded"], origins=["disk"],
        ))
    if changed:
        records[0]["versions"][0]["sha256"] = "f" * 64
    return dict(
        schemaVersion=1, kind="source-input-inventory", id=phase, phase=phase,
        scope="conservative-batch", identityPolicy="sha256-of-exact-decoder-input-bytes-v1",
        reconstructsBytes=False, perTileEqualitySupported=False,
        recordCount=len(records), stableBatchIdentity=True, changedKeys=0, missingKeys=0,
        records=records,
    )


def write_gzip_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(document, allow_nan=False).encode(), mtime=0))


def _plane(root, receipt, name, values):
    field = receipt["fields"][name]
    size, packing = bundle.TYPES[field["type"]]
    path = root / "tiles/0000/attempt-1" / (name + ".bin.gz")
    payload = b"".join(struct.pack(packing, value) for value in values)
    path.write_bytes(gzip.compress(payload, mtime=0))
    field.update(reference(root, path), shape=[receipt["grid"]["height"], receipt["grid"]["width"]],
                 decodedLength=len(values) * size)


def parity_fixture(root, *, spacing=1, bounds=None):
    """Build a fully hash-verified preview and producer-shaped diagnostic pair."""
    root = Path(root)
    bounds = dict(bounds or BOUNDS)
    diagnostic_bounds = dict(bounds, width=bounds["maxXExclusive"] - bounds["minX"],
                             depth=bounds["maxZExclusive"] - bounds["minZ"])
    parent, run = root / "preview", root / "diagnostic"
    scenario = root / "scenario.json"
    write_json(scenario, dict(
        schemaVersion=1, id="frozen-parity", seed=SEED,
        settings=dict(base="bundled", worldPreset="terrarium_expanded:earth"),
        region=dict(blockBounds=bounds), additionalDatapacks=[], datapackOrder=[],
    ))
    code = dict(
        status="complete", sourceTreeSha256="a" * 64,
        commit="b" * 40, dirty=False, filesHashed=1,
        policy="fixture-exact-source-bytes-v1", scope="preview-production-v1",
    )
    settings = effective_fixture()
    settings["sea_level"] = SEA_LEVEL
    profile_names = (
        "zoom", "sea_level", "ocean_floor_y", "below_sea_height_mode", "above_sea_height_mode",
        "terrain_base_url", "biomes_base_url", "surface_water_base_url", "coastline_base_url",
        "terrain_fixes", "world_border", "spawn_latitude", "spawn_longitude", "generation", "inland_water",
    )
    profile = {name: deepcopy(settings[name]) for name in profile_names}
    profile.update(max_mountain_y=settings["requested_max_mountain_y"], biome_integration="vanilla")
    preset = dict(dimensions={"minecraft:overworld": dict(
        type="minecraft:overworld", generator=dict(
            type="minecraft:noise", settings="terrarium_expanded:earth_overworld",
            biome_source=dict(profile, type="terrarium_expanded:ecoregion_tiles"),
        ),
    )})
    models = [frozen_column(x, z)
              for z in range(bounds["minZ"], bounds["maxZExclusive"])
              for x in range(bounds["minX"], bounds["maxXExclusive"])]
    by_coordinate = {(row["x"], row["z"]): row for row in models}

    def worker(request_path):
        request = bundle.read_json(request_path)
        receipt, tile_ref = make_fixture(parent, request)
        width = (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        height = (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
        receipt.update(blockBounds=bounds, grid=dict(
            width=width, height=height, blocksPerPixel=spacing,
            anchorX=bounds["minX"], anchorZ=bounds["minZ"],
            sampleRule="clamped-cell-centre-v1", rowOrder="z-south-x-east",
        ))
        sampled = [by_coordinate[(x, z)]
                   for z in bundle.tile_axes(receipt)[1] for x in bundle.tile_axes(receipt)[0]]
        for name, metadata in receipt["fields"].items():
            if name == "waterBodyKind":
                values = [{"NONE": 0, "LAKE": 1, "RIVER": 2}[row[name]] for row in sampled]
            elif metadata.get("role") == "validity":
                field_name = name[:-5] if name.endswith("Valid") and name != "columnValid" else None
                values = [2 if field_name and row.get(field_name) is None else 1 for row in sampled]
            elif name in ("inlandWaterEnabled", "sourceWaterDataAvailable", "sourceWaterPixelKnown"):
                values = [1] * len(sampled)
            else:
                values = [int(row[name]) if row.get(name) is not None else -999 for row in sampled]
            _plane(parent, receipt, name, values)
        receipt["statistics"] = dict(
            plannedSamples=len(sampled), validSamples=len(sampled), missingSamples=0,
            degradedSamples=0, waterDataCompleteSamples=len(sampled), inlandWaterEnabledSamples=len(sampled),
            **{name: dict(min=min(row[name] for row in sampled), max=max(row[name] for row in sampled))
               for name in ("terrainY", "effectiveSolidTopY")},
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
            ("/data/minecraft/dimension_type/overworld.json", dict(min_y=-64, height=384, logical_height=384)),
            ("/data/terrarium_expanded/worldgen/noise_settings/earth_overworld.json",
             dict(noise=dict(min_y=-64, height=384), default_block=dict(Name="minecraft:stone"), default_fluid=dict(Name="minecraft:water"))),
        ):
            resource_path = parent / "inputs/resources" / name.lstrip("/")
            write_json(resource_path, contents)
            resources.append(dict(reference(parent, resource_path), resource=name))
        inventory.update(
            javaVersion="21.0.9", javaVendor="Fixture JVM", minecraftVersion="1.21.11",
            requestedIntegration="vanilla", effectiveIntegration="vanilla", packOrder=[],
            resources=resources, sourceQuality=receipt["sourceQuality"],
            productionIdentity=PRODUCTION_IDENTITY,
        )
        write_json(inventory_path, inventory)
        result["inputs"]["inventory"] = reference(parent, inventory_path)
        result["statistics"] = receipt["statistics"]
        write_json(result_path, result)
        return 0

    with patch.object(preview, "code_identity", return_value=code), contextlib.redirect_stdout(io.StringIO()):
        status = preview.execute_preview(
            parent, scenario=scenario, project=root, bounds=bounds,
            spacing=spacing, layers="none", runner=worker,
        )
    if status:
        raise AssertionError("Frozen preview fixture failed")
    run.mkdir(parents=True)
    source = dict(
        schemaVersion=1, policyVersion=SOURCE_POLICY, snapshotTick=143,
        bounds=deepcopy(diagnostic_bounds), inlandWaterPlacementEnabled=True, terrainFixesMode="isolated_columns",
        waterSuppressionEnabled=True, waterInfillEnabled=True,
        columns=deepcopy(models),
    )
    columns = dict(
        schemaVersion=1, extractionPolicyVersion=EXTRACTION_POLICY, bounds=deepcopy(diagnostic_bounds),
        order="z-major/x-minor; one record per column; null means unknown or inapplicable",
        snapshotTick=141, snapshotGameTime=721,
        columns=[observed_column(row) for row in models],
    )
    source_metadata = dict(
        schemaVersion=1, sourceReferencePolicyVersion=SOURCE_POLICY,
        snapshotTick=143, snapshotGameTime=723,
        sourceSamples="data/source-samples.json.gz", dimensionMinY=-64, dimensionMaxYExclusive=320,
        inlandWaterPlacementEnabled=True, terrainFixesMode="isolated_columns",
        waterSuppressionEnabled=True, waterInfillEnabled=True, productionIdentity=PRODUCTION_IDENTITY,
        dimension="minecraft:overworld",
    )
    result = bundle.read_json(parent / "worker-result.json")
    inventory = bundle.read_json(parent / result["inputs"]["inventory"]["path"])
    source_metadata["modelResources"] = [
        {name: record[name] for name in ("resource", "sha256")}
        for record in inventory["resources"]
    ]
    manifest = dict(
        schemaVersion=1, runId="frozen-run", status="passed", evidenceMode="diagnostics",
        scenarioId="frozen-parity", requestedSeed=SEED,
        resolvedPresetPath="configuration/resolved-earth-preset.json",
        settings=dict(worldPreset="terrarium_expanded:earth", base="bundled"),
        serverProperties={"generate-structures": True},
        configurationSource=dict(kind="bundled", packs=[]), code=dict(commit="b" * 40, dirty=False),
        runtime=dict(java_version="21.0.9", java_vendor="Fixture JVM", minecraft_version="1.21.11"),
        region=dict(interior=deepcopy(diagnostic_bounds), haloChunks=2, zoom=10, completion=dict(complete=True)),
        reviewSession=dict(state="closed"),
    )
    observed = dict(
        actual_seed=SEED, dimension="minecraft:overworld", dimension_min_y=-64, dimension_height=384,
        resolved_max_mountain_y=settings["max_mountain_y"], generate_structures=True,
        biome_integration="vanilla", resolved_biome_integration="vanilla", profile_options=profile,
        generator=preset["dimensions"]["minecraft:overworld"]["generator"],
        loaded_packs=[],
    )
    manifest["world"] = deepcopy(observed)
    manifest["runtime"]["mods"] = [dict(id="minecraft", version="1.21.11")]
    results = dict(
        schemaVersion=1, runId="frozen-run", status="passed",
        assertions=[dict(id="active-earth-profile", status="passed", observed=observed)],
    )
    launcher = dict(run_id="frozen-run", status="success", task_failed=False, finished_at="2026-12-26T00:00:00Z")
    write_json(run / "configuration/resolved-earth-preset.json", preset)
    manifest["resolvedPresetSha256"] = bundle.digest(run / "configuration/resolved-earth-preset.json")
    write_json(run / "manifest.json", manifest)
    write_json(run / "results.json", results)
    write_json(run / "launch-status.json", launcher)
    pair = SimpleNamespace(
        root=root, preview=parent, run=run, source=source, columns=columns,
        metadata=source_metadata, manifest=manifest, results=results, launcher=launcher,
        settings=settings, code=code,
    )
    rewrite_run(pair)
    return pair


def rewrite_run(pair):
    write_gzip_json(pair.run / "data/source-samples.json.gz", pair.source)
    write_gzip_json(pair.run / "data/columns.json.gz", pair.columns)
    pair.metadata["sourceSamplesSha256"] = bundle.digest(pair.run / "data/source-samples.json.gz")
    source_path = pair.run / "data/model-source-inventory.json"
    if not source_path.exists():
        write_json(source_path, source_inventory("diagnostic-source-reference"))
    pair.metadata["modelSourceInventory"] = dict(reference(pair.run, source_path), bytes=source_path.stat().st_size)
    write_json(pair.run / "data/investigation-inputs.json", pair.metadata)
    write_json(pair.run / "data/diagnostics.json", dict(
        extractionPolicyVersion=pair.columns["extractionPolicyVersion"], bounds=pair.columns["bounds"],
        columnsPath="data/columns.json.gz",
        **{name: pair.columns[name] for name in ("snapshotTick", "snapshotGameTime") if name in pair.columns},
    ))


class PreviewParityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="offline parity with spaces ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def compare(self, pair, name="parity"):
        from preview_parity import run_parity
        output = self.root / name
        with contextlib.redirect_stdout(io.StringIO()):
            code = run_parity(pair.preview, pair.run, output)
        return code, bundle.read_json(output / "parity.json"), output

    def assert_pass(self, result, expected):
        code, record, output = result
        self.assertEqual(0, code, json.dumps(record, indent=2))
        self.assertEqual("passed", record["status"])
        self.assertEqual(expected, record["model"]["matched"])
        self.assertEqual(0, record["model"]["mismatched"])
        self.assertEqual(set(MODEL_FIELDS), set(record["model"]["fields"]))
        self.assertTrue((output / "report.md").is_file())
        for field in MODEL_FIELDS:
            self.assertEqual(0, record["model"]["fields"][field]["mismatched"])
        return record

    def test_entire_grid_and_selected_spacing_eight_match_exactly(self):
        for spacing, expected in ((1, 297), (8, 10)):
            with self.subTest(spacing=spacing):
                pair = parity_fixture(self.root / ("case-" + str(spacing)), spacing=spacing)
                record = self.assert_pass(self.compare(pair, "parity-" + str(spacing)), expected)
                self.assertEqual(0, record["model"]["missing"])
                self.assertEqual(0, record["model"]["degraded"])

    def test_one_changed_bed_retains_location_and_both_values(self):
        pair = parity_fixture(self.root / "case")
        selected = next(row for row in pair.source["columns"] if (row["x"], row["z"]) == (-16, -16))
        selected["effectiveSolidTopY"] += 1
        rewrite_run(pair)
        code, record, output = self.compare(pair)
        self.assertEqual(3, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["mismatched"])
        self.assertEqual(1, record["model"]["fields"]["effectiveSolidTopY"]["mismatched"])
        with gzip.open(output / record["mismatches"]["path"], "rt", encoding="utf-8") as stream:
            mismatches = [json.loads(line) for line in stream]
        self.assertEqual(1, len(mismatches))
        self.assertEqual((-16, -16), (mismatches[0]["x"], mismatches[0]["z"]))
        values = mismatches[0]["fields"]["effectiveSolidTopY"]
        self.assertEqual(58, values["preview"]["value"])
        self.assertEqual(59, values["reference"]["value"])

    def test_dropped_source_row_is_incomplete(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"].pop(0)
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["missing"])
        self.assertNotEqual("passed", record["status"])

    def test_source_hash_change_is_uncontrolled_without_hiding_exact_values(self):
        pair = parity_fixture(self.root / "case")
        write_json(pair.run / "data/model-source-inventory.json", source_inventory("diagnostic-source-reference", changed=True))
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(297, record["model"]["matched"])
        self.assertEqual(0, record["model"]["mismatched"])
        self.assertNotEqual("passed", record["status"])

    def test_shared_code_and_relevant_resource_changes_prevent_strict_pass(self):
        for changed in ("production", "resource"):
            with self.subTest(changed=changed):
                pair = parity_fixture(self.root / changed)
                if changed == "production":
                    pair.metadata["productionIdentity"] = dict(PRODUCTION_IDENTITY, sha256="d" * 64)
                else:
                    pair.metadata["modelResources"][0]["sha256"] = "d" * 64
                rewrite_run(pair)
                code, record, _ = self.compare(pair, "parity-" + changed)
                self.assertEqual(2, code, json.dumps(record, indent=2))
                self.assertEqual(0, record["model"]["mismatched"])

    def test_tool_and_loader_difference_does_not_replace_shared_code_identity(self):
        pair = parity_fixture(self.root / "case")
        pair.manifest["code"] = dict(commit="d" * 40, dirty=True)
        pair.manifest["requestedBackend"] = "client"
        pair.manifest["resolvedBackend"] = "client"
        pair.manifest["runtime"]["backend"] = "client"
        pair.manifest["runtime"]["loader_environment"] = "client"
        write_json(pair.run / "manifest.json", pair.manifest)
        self.assert_pass(self.compare(pair), 297)

    def test_cover_only_change_keeps_model_parity(self):
        pair = parity_fixture(self.root / "case")
        selected = next(row for row in pair.columns["columns"] if row["x"] == 8)
        selected.update(visibleY=97, visibleBlockId="minecraft:oak_leaves", treeCover=True)
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 297)

    def test_no_source_rows_cannot_pass(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"] = []
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(0, record["model"]["matched"])

    def test_nullable_fields_omitted_by_gson_remain_inapplicable(self):
        pair = parity_fixture(self.root / "case")
        for row in pair.source["columns"]:
            for field in ("inlandWaterY", "mappedWaterSurfaceY"):
                if row[field] is None:
                    del row[field]
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 297)

    def test_row_order_does_not_replace_exact_coordinate_matching(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        pair.source["columns"].reverse()
        pair.columns["columns"] = pair.columns["columns"][::2] + pair.columns["columns"][1::2]
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 10)

    def test_applicable_and_inapplicable_water_are_different(self):
        pair = parity_fixture(self.root / "case")
        selected = next(row for row in pair.source["columns"] if row["waterBodyKind"] == "LAKE")
        selected["inlandWaterY"] = None
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(3, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["fields"]["inlandWaterY"]["mismatched"])

    def test_missing_nonnullable_field_is_unknown(self):
        pair = parity_fixture(self.root / "case")
        del pair.source["columns"][0]["terrainY"]
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertGreater(record["model"]["missing"], 0)

    def test_duplicate_source_coordinate_rejects(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"].append(deepcopy(pair.source["columns"][0]))
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_source_booleans_require_json_booleans(self):
        for field in ("oceanMask", "inlandWaterInterior", "waterDataComplete"):
            with self.subTest(field=field):
                pair = parity_fixture(self.root / field)
                pair.source["columns"][0][field] = 1
                rewrite_run(pair)
                code, record, _ = self.compare(pair, "parity-" + field)
                self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_placement_boolean_type_errors_are_invalid(self):
        for field in ("unknownGround", "treeCover"):
            with self.subTest(field=field):
                pair = parity_fixture(self.root / field)
                pair.columns["columns"][0][field] = 1
                rewrite_run(pair)
                code, record, _ = self.compare(pair, "parity-" + field)
                self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_diagnostic_subset_scores_only_retained_points_inside_overlap(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        subset = dict(minX=-16, minZ=-16, maxXExclusive=1, maxZExclusive=-11)
        for document in (pair.source, pair.columns):
            document["bounds"] = subset
            document["columns"] = [row for row in document["columns"]
                                   if subset["minX"] <= row["x"] < subset["maxXExclusive"]
                                   and subset["minZ"] <= row["z"] < subset["maxZExclusive"]]
        pair.manifest["region"]["interior"] = subset
        write_json(pair.run / "manifest.json", pair.manifest)
        rewrite_run(pair)
        record = self.assert_pass(self.compare(pair), 6)
        self.assertEqual(4, record["support"]["previewSamplesOutsideFootprint"])

    def test_empty_overlap_cannot_pass(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        distant = dict(minX=500, minZ=500, maxXExclusive=501, maxZExclusive=501)
        pair.source["bounds"] = distant
        pair.source["columns"] = [frozen_column(500, 500)]
        pair.columns["bounds"] = distant
        pair.columns["columns"] = [observed_column(pair.source["columns"][0])]
        pair.manifest["region"]["interior"] = distant
        write_json(pair.run / "manifest.json", pair.manifest)
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code)
        self.assertEqual(0, record["model"]["matched"])

    def test_recorded_diagnostic_width_and_depth_must_equal_half_open_extents(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        original = dict(source=deepcopy(pair.source["bounds"]), columns=deepcopy(pair.columns["bounds"]),
                        manifest=deepcopy(pair.manifest["region"]["interior"]))
        case = 0
        for location in ("source", "columns", "manifest"):
            for field in ("width", "depth"):
                for invalid in (True, 0, 999, "33", 33.0):
                    with self.subTest(location=location, field=field, invalid=invalid):
                        pair.source["bounds"] = deepcopy(original["source"])
                        pair.columns["bounds"] = deepcopy(original["columns"])
                        pair.manifest["region"]["interior"] = deepcopy(original["manifest"])
                        target = {"source": pair.source["bounds"], "columns": pair.columns["bounds"],
                                  "manifest": pair.manifest["region"]["interior"]}[location]
                        target[field] = invalid
                        rewrite_run(pair)
                        write_json(pair.run / "manifest.json", pair.manifest)
                        case += 1
                        code, record, _ = self.compare(pair, "bad-dimensions-" + str(case))
                        self.assertEqual(1, code, json.dumps(record, indent=2))
                        self.assertIn(field, record["error"])

    def test_degraded_source_support_does_not_pass_numeric_equality(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"][0]["waterDataComplete"] = False
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["degraded"])

    def test_mismatch_stays_visible_with_missing_support(self):
        pair = parity_fixture(self.root / "case")
        pair.source["columns"][0]["effectiveSolidTopY"] += 1
        pair.source["columns"].pop(1)
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["mismatched"])
        self.assertEqual(1, record["model"]["missing"])

    def test_unsupported_historical_policy_is_incomparable(self):
        pair = parity_fixture(self.root / "case")
        pair.source["policyVersion"] = "production-source-reference-v1"
        pair.metadata["sourceReferencePolicyVersion"] = pair.source["policyVersion"]
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))

    def test_policy_profile_header_and_active_dimension_require_agreement(self):
        for mutation in ("source-flags", "receipt-flags", "receipt-policy", "active-dimension"):
            with self.subTest(mutation=mutation):
                pair = parity_fixture(self.root / mutation, spacing=8)
                if mutation == "source-flags":
                    pair.source["waterSuppressionEnabled"] = False
                elif mutation == "receipt-flags":
                    pair.metadata["terrainFixesMode"] = "none"
                elif mutation == "receipt-policy":
                    pair.metadata["sourceReferencePolicyVersion"] = "production-source-reference-v1"
                else:
                    pair.manifest["world"]["dimension"] = "minecraft:the_nether"
                    write_json(pair.run / "manifest.json", pair.manifest)
                rewrite_run(pair)
                code, record, _ = self.compare(pair, "parity-" + mutation)
                self.assertEqual(2, code, json.dumps(record, indent=2))
                self.assertEqual(0, record["model"]["mismatched"])

    def test_repeated_offline_comparisons_preserve_lossless_observation_bytes(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        first = self.assert_pass(self.compare(pair, "parity-first"), 10)
        second = self.assert_pass(self.compare(pair, "parity-second"), 10)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["observations"]["sha256"], second["observations"]["sha256"])
        self.assertEqual(first["mismatches"]["sha256"], second["mismatches"]["sha256"])

    def test_clock_types_and_ranges_are_validated_in_every_producer_record(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        original = dict(source=deepcopy(pair.source), investigation=deepcopy(pair.metadata), columns=deepcopy(pair.columns))
        case = 0
        for location in ("source", "investigation", "columns", "diagnostics"):
            for field in ("snapshotTick", "snapshotGameTime"):
                for invalid in (True, -1, 1.5, "143", 1 << 63, None):
                    with self.subTest(location=location, field=field, invalid=invalid):
                        pair.source = deepcopy(original["source"])
                        pair.metadata = deepcopy(original["investigation"])
                        pair.columns = deepcopy(original["columns"])
                        target = {"source": pair.source, "investigation": pair.metadata, "columns": pair.columns}.get(location)
                        if target is not None:
                            target[field] = invalid
                        rewrite_run(pair)
                        if location == "diagnostics":
                            path = pair.run / "data/diagnostics.json"
                            diagnostic = bundle.read_json(path)
                            diagnostic[field] = invalid
                            write_json(path, diagnostic)
                        case += 1
                        code, record, _ = self.compare(pair, "invalid-clock-" + str(case))
                        self.assertEqual(1, code, json.dumps(record, indent=2))
                        self.assertIn(field, record["error"])

    def test_source_game_time_uses_recorded_investigation_fallback_and_preserves_unknown(self):
        from inspect_results import load_result_source
        pair = parity_fixture(self.root / "case", spacing=8)
        self.assertNotIn("snapshotGameTime", pair.source)
        for index, game_time in enumerate((723, 0, None)):
            with self.subTest(game_time=game_time):
                if game_time is None:
                    pair.metadata.pop("snapshotGameTime", None)
                else:
                    pair.metadata["snapshotGameTime"] = game_time
                rewrite_run(pair)
                result = self.compare(pair, "source-clock-" + str(index))
                record = self.assert_pass(result, 10)
                source = load_result_source(result[2])
                self.assertEqual(dict(tick=143, gameTime=game_time), source.cell(4, 4)["clock"])
                self.assertEqual(141, record["placement"]["clocks"]["blockSnapshotTick"])
                self.assertEqual(721, record["placement"]["clocks"]["blockSnapshotGameTime"])

    def test_block_receipt_clock_must_agree_with_column_stream(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        for field in ("snapshotTick", "snapshotGameTime"):
            with self.subTest(field=field):
                rewrite_run(pair)
                path = pair.run / "data/diagnostics.json"
                diagnostic = bundle.read_json(path)
                diagnostic[field] += 1
                write_json(path, diagnostic)
                code, record, _ = self.compare(pair, "block-clock-" + field)
                self.assertEqual(1, code, json.dumps(record, indent=2))
                self.assertIn("disagrees", record["error"])

    def test_nested_output_is_rejected_before_either_parent_is_written(self):
        from preview_parity import run_parity
        pair = parity_fixture(self.root / "case", spacing=8)
        pins = {path: bundle.digest(path) for path in (
            pair.preview / "preview.json", pair.run / "manifest.json",
            pair.run / "data/source-samples.json.gz", pair.run / "data/columns.json.gz",
        )}
        for parent in (pair.preview, pair.run):
            output = parent / "forbidden-output"
            with self.subTest(parent=parent), self.assertRaisesRegex(ValueError, "independent"):
                run_parity(pair.preview, pair.run, output)
            self.assertFalse(output.exists())
        self.assertEqual(pins, {path: bundle.digest(path) for path in pins})

    def test_historical_policy_keeps_raw_discrepancies_without_verified_equality(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        pair.source["policyVersion"] = "production-source-reference-v1"
        pair.metadata["sourceReferencePolicyVersion"] = pair.source["policyVersion"]
        selected = next(row for row in pair.source["columns"] if (row["x"], row["z"]) == (-16, -16))
        selected["effectiveSolidTopY"] += 1
        rewrite_run(pair)
        code, record, output = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["mismatched"])
        self.assertEqual(0, record["model"]["matched"])
        self.assertEqual(10, record["model"]["missing"])
        self.assertEqual(0, record["model"]["fields"]["effectiveSolidTopY"]["mismatched"])
        self.assertEqual(10, record["model"]["fields"]["effectiveSolidTopY"]["missing"])
        self.assertEqual(10, record["support"]["plannedSamples"])
        self.assertEqual(287, record["support"]["unsampledBlockPositions"])
        with gzip.open(output / record["mismatches"]["path"], "rt", encoding="utf-8") as stream:
            raw = [json.loads(line) for line in stream]
        self.assertEqual(1, len(raw))
        self.assertFalse(raw[0]["controlled"])
        self.assertFalse(raw[0]["policySupported"])
        self.assertEqual((-16, -16), (raw[0]["x"], raw[0]["z"]))
        self.assertEqual(58, raw[0]["fields"]["effectiveSolidTopY"]["preview"]["value"])
        self.assertEqual(59, raw[0]["fields"]["effectiveSolidTopY"]["reference"]["value"])

    def test_failed_or_unclosed_producers_cannot_pass(self):
        for mutation in ("producer", "launcher", "active", "identity"):
            with self.subTest(mutation=mutation):
                pair = parity_fixture(self.root / mutation)
                if mutation == "producer":
                    pair.results["status"] = "failed"
                    write_json(pair.run / "results.json", pair.results)
                elif mutation == "launcher":
                    pair.launcher["status"] = "failed"
                    write_json(pair.run / "launch-status.json", pair.launcher)
                else:
                    if mutation == "active":
                        pair.manifest["reviewSession"]["state"] = "active"
                    else:
                        pair.manifest["runId"] = "wrong-run"
                    write_json(pair.run / "manifest.json", pair.manifest)
                code, record, _ = self.compare(pair, "parity-" + mutation)
                self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_corrupt_compressed_input_cannot_pass(self):
        pair = parity_fixture(self.root / "case")
        source_path = pair.run / "data/source-samples.json.gz"
        source_path.write_bytes(source_path.read_bytes()[:-8])
        pair.metadata["sourceSamplesSha256"] = bundle.digest(source_path)
        write_json(pair.run / "data/investigation-inputs.json", pair.metadata)
        code, record, _ = self.compare(pair)
        self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_duplicate_placement_coordinate_rejects_independently(self):
        pair = parity_fixture(self.root / "case")
        pair.columns["columns"].append(deepcopy(pair.columns["columns"][0]))
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_missing_placement_column_does_not_change_exact_model_parity(self):
        pair = parity_fixture(self.root / "case")
        pair.columns["columns"].pop(0)
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 297)

    def test_unknown_placement_values_remain_unknown(self):
        pair = parity_fixture(self.root / "case")
        pair.columns["columns"][0].update(groundY=None, groundBlockId=None, unknownGround=True, waterTopY=None)
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 297)

    def test_partial_regional_parent_keeps_pending_samples_then_resumes(self):
        import regional_preview as regional
        from test_regional_preview import complete_task
        pair = parity_fixture(self.root / "case", spacing=8)
        for row in pair.source["columns"]:
            height = 100 + row["x"] // 4 + row["z"] // 8
            row.update(terrainY=height, effectiveSolidTopY=height, oceanMask=False,
                       waterBodyKind="NONE", inlandWaterInterior=False,
                       inlandWaterY=None, mappedWaterSurfaceY=None)
        pair.columns["columns"] = [observed_column(row) for row in pair.source["columns"]]
        rewrite_run(pair)
        output = self.root / "regional"

        def runner(path):
            request = bundle.read_json(path)
            for task in request["tasks"]:
                complete_task(Path(task["request"]), "a")
            return 0

        with patch.object(regional, "code_identity", return_value=pair.code), contextlib.redirect_stdout(io.StringIO()):
            regional.plan_regional_preview(
                output, scenario=pair.root / "scenario.json", project=SCRIPT_ROOT.parents[1],
                spacing=8, tile_blocks=16, layers="none",
            )
            self.assertEqual(0, regional.execute_regional_preview(output, project=SCRIPT_ROOT.parents[1], runner=runner))
            pair.preview = output
            code, record, _ = self.compare(pair, "partial-regional-parity")
            self.assertEqual(2, code)
            self.assertGreater(record["model"]["missing"], 0)
            self.assertEqual(10, record["model"]["matched"] + record["model"]["missing"])
            self.assertEqual(0, record["model"]["mismatched"])
            self.assertEqual(0, regional.execute_regional_preview(
                output, project=SCRIPT_ROOT.parents[1], runner=runner, max_tiles=20,
            ))
        code, record, _ = self.compare(pair, "complete-regional-parity")
        # The regional helper deliberately has no production/resource identity.
        self.assertEqual(2, code)
        self.assertEqual(10, record["model"]["matched"])
        self.assertEqual(0, record["model"]["missing"])
        self.assertEqual(0, record["model"]["mismatched"])

    def test_compact_map_bundle_rejects_missing_diagnostic_dependencies(self):
        pair = parity_fixture(self.root / "case")
        (pair.run / "data/source-samples.json.gz").unlink()
        (pair.run / "data/columns.json.gz").unlink()
        pair.manifest["evidenceMode"] = "maps"
        write_json(pair.run / "manifest.json", pair.manifest)
        code, record, _ = self.compare(pair)
        self.assertEqual(1, code, json.dumps(record, indent=2))
        self.assertRegex(json.dumps(record).lower(), "compact|source-samples|diagnostic")

    def test_report_queries_actual_generated_observations(self):
        from inspect_results import load_result_source
        pair = parity_fixture(self.root / "case", spacing=8)
        _, _, output = self.compare(pair)
        source = load_result_source(output)
        self.assertEqual("parity", source.phase)
        selected = source.cell(4, 4)  # Global block (-16,-16), retained at spacing 8.
        self.assertEqual({"x": -16, "z": -16}, selected["sampled"])
        self.assertEqual("model-parity", selected["recordType"])
        self.assertEqual(0, selected["fields"]["effectiveSolidTopY.delta"])
        self.assertIsNone(source.cell(3, 4)["sampled"])

    def test_cli_is_offline_and_handles_paths_with_spaces(self):
        pair = parity_fixture(self.root / "case with spaces", spacing=8)
        output = self.root / "parity CLI output"
        completed = subprocess.run(
            [sys.executable, str(SCRIPT_ROOT / "cli.py"), "parity", str(pair.preview),
             "--run", str(pair.run), "--output", str(output)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertEqual(0, bundle.read_json(output / "parity.json")["exitCode"])
        self.assertFalse((output / "runtime").exists())
        self.assertFalse((output / "world").exists())


class DiagnosticStreamTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "columns.json.gz"

    def parse(self, raw):
        from preview_parity import stream_columns
        self.path.write_bytes(gzip.compress(raw, mtime=0))
        metadata = {}
        return list(stream_columns(self.path, metadata)), metadata

    def test_metadata_after_array_and_unicode_across_read_boundary(self):
        columns = [dict(x=i, z=0, label="é" * 123) for i in range(500)]
        document = dict(columns=columns, schemaVersion=1, snapshotTick=14)
        rows, metadata = self.parse(json.dumps(document, ensure_ascii=False).encode())
        self.assertEqual(columns, rows)
        self.assertEqual(dict(schemaVersion=1, snapshotTick=14), metadata)

    def test_duplicate_keys_and_missing_columns_reject(self):
        for raw in (
            b'{"schemaVersion":1,"columns":[],"columns":[]}',
            b'{"schemaVersion":1,"columns":[{"x":1,"x":2}]}',
            b'{"schemaVersion":1}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.parse(raw)

    def test_trailing_json_malformed_array_and_nonfinite_reject(self):
        for raw in (
            b'{"schemaVersion":1,"columns":[]} {}',
            b'{"schemaVersion":1,"columns":[{},]}',
            b'{"schemaVersion":1,"columns":[{"x":NaN}]}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.parse(raw)

    def test_multiple_members_and_trailing_compressed_bytes_reject(self):
        from preview_parity import stream_columns
        payload = gzip.compress(b'{"schemaVersion":1,"columns":[]}', mtime=0)
        for suffix in (gzip.compress(b"{}", mtime=0), b"trailing"):
            self.path.write_bytes(payload + suffix)
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                list(stream_columns(self.path, {}))

    def test_truncated_stream_rejects(self):
        from preview_parity import stream_columns
        self.path.write_bytes(gzip.compress(b'{"schemaVersion":1,"columns":[]}', mtime=0)[:-3])
        with self.assertRaises(ValueError):
            list(stream_columns(self.path, {}))

    def test_per_record_memory_limit_rejects_oversized_value(self):
        raw = json.dumps(dict(schemaVersion=1, columns=[dict(label="a" * (5 * 1024 * 1024))])).encode()
        with self.assertRaisesRegex(ValueError, "4 MiB"):
            self.parse(raw)


if __name__ == "__main__":
    unittest.main()
