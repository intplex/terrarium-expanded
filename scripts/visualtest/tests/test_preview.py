"""Preview protocol checks use numeric fixtures without Minecraft."""

import contextlib
import gzip
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.commands.entrypoint as cli
import visualtest.maps.preview_layers as preview_layers
import visualtest.previews.bundle as bundle
import visualtest.previews.controller as preview
from visualtest.runtime import process

SCRIPT_ROOT = Path(__file__).parents[1]


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, allow_nan=False), encoding="utf-8")


def reference(root, path):
    return {"path": path.relative_to(root).as_posix(), "sha256": bundle.digest(path)}


def effective_fixture():
    return {
        "seed": "9007199254740993",
        "zoom": 10,
        "sea_level": 63,
        "ocean_floor_y": 0,
        "requested_max_mountain_y": 2031,
        "max_mountain_y": 319,
        "min_y": -64,
        "height": 384,
        "max_terrain_y": 319,
        "noise_settings": "terrarium_expanded:earth_overworld",
        "dimension_type": "minecraft:overworld",
        "requested_biome_integration": "vanilla",
        "biome_integration": "vanilla",
        "below_sea_height_mode": "even_scale",
        "above_sea_height_mode": "even_scale",
        "terrain_base_url": "https://example.test/terrain",
        "biomes_base_url": "https://example.test/biomes",
        "surface_water_base_url": "https://example.test/water",
        "coastline_base_url": "https://example.test/coastline",
        "terrain_fixes": "isolated_columns",
        "world_border": False,
        "spawn_latitude": 0,
        "spawn_longitude": 0,
        "generate_structures": True,
        "generation": {
            name: True
            for name in (
                "caves",
                "canyons",
                "extra_underground",
                "aquifers",
                "lava_aquifers",
                "villages",
            )
        },
        "inland_water": {
            "enabled": True,
            "min_water_months": 10,
            "water_suppression": True,
            "water_infill": True,
        },
    }


def quality_fixture(root, request, receipt):
    from visualtest.previews.source_quality import replay_sampling

    identifier = request["id"]
    references = {}
    for phase in ("preview-generation", "preview-replay"):
        if phase == "preview-replay" and not request.get("sourceProvenance"):
            continue
        inventory = {
            "schemaVersion": 1,
            "kind": "source-input-inventory",
            "id": phase,
            "phase": phase,
            "scope": "conservative-batch",
            "identityPolicy": "sha256-of-exact-decoder-input-bytes-v1",
            "reconstructsBytes": False,
            "perTileEqualitySupported": False,
            "records": [],
            "recordCount": 0,
            "changedKeys": 0,
            "missingKeys": 0,
            "stableBatchIdentity": False,
        }
        path = root / "inputs" / (phase + ".json")
        write_json(
            path,
            {
                "schemaVersion": 1,
                "kind": "preview-source-inventory",
                "id": identifier + "-" + phase,
                "phase": phase,
                "inventory": inventory,
                "wallTimeSeconds": 0.1,
            },
        )
        references["generation" if phase == "preview-generation" else "replay"] = (
            reference(root, path)
        )
    quality = {
        "schemaVersion": 1,
        "kind": "preview-source-quality",
        "id": identifier,
        "coveragePolicy": "snapshot-input-support-v1",
        "coverageFrom": "retained-base-planes",
        "scope": "conservative-batch",
        "generationStatus": "complete",
        "inventory": references,
        "timing": {
            "generationSeconds": 0.1,
            "replaySeconds": 0.1 if request.get("sourceProvenance") else 0,
        },
    }
    if request.get("sourceProvenance"):
        sampling = replay_sampling(
            receipt["blockBounds"], receipt["grid"]["blocksPerPixel"]
        )
        path = root / "inputs/source-provenance.json"
        write_json(
            path,
            {
                "schemaVersion": 1,
                "kind": "preview-source-provenance",
                "id": identifier,
                "phase": "preview-replay",
                "algorithmStage": "pre-snapshot-refinement",
                "status": "complete",
                "sampling": sampling,
                "wallTimeSeconds": 0.1,
                "plannedSamples": len(sampling["points"]),
                "completeSamples": len(sampling["points"]),
                "failedSamples": 0,
                "observations": [
                    {
                        **point,
                        "status": "complete",
                        "provenance": {
                            "x": point["x"],
                            "z": point["z"],
                            "phase": "preview-replay",
                            "targetZoom": 10,
                            "inBounds": True,
                            "rawMeters": 0,
                            "effectiveMeters": 0,
                            "configuredOverride": {"reason": "not-configured"},
                            "automaticRecovery": {"reason": "not-eligible"},
                        },
                    }
                    for point in sampling["points"]
                ],
            },
        )
        quality["provenance"] = reference(root, path)
    path = root / "inputs/source-quality.json"
    write_json(path, quality)
    return reference(root, path)


def make_fixture(root, request=None):
    fixture = bundle.read_json(SCRIPT_ROOT / "tests/fixtures/preview-v1/fixture.json")
    receipt = fixture["receipt"]
    if (
        request is not None
        and request.get("generationMode") == "dense-block-columns-v1"
    ):
        bounds = request["blockBounds"]
        if (
            bounds["maxXExclusive"] - bounds["minX"],
            bounds["maxZExclusive"] - bounds["minZ"],
        ) != (3, 2):
            raise ValueError("Dense CLI fixture needs its six native block columns")
        receipt["blockBounds"] = bounds
        receipt["generationMode"] = request["generationMode"]
        receipt["grid"].update(
            blocksPerPixel=1,
            anchorX=bounds["minX"],
            anchorZ=bounds["minZ"],
            storagePolicy="tiled-block-columns-v1",
        )
    directory = root / "tiles/0000/attempt-1"
    directory.mkdir(parents=True)
    for name, values in fixture["planes"].items():
        field = receipt["fields"][name]
        size, format_string = bundle.TYPES[field["type"]]
        decoded = b"".join(struct.pack(format_string, value) for value in values)
        path = directory / (name + ".bin.gz")
        path.write_bytes(gzip.compress(decoded, mtime=0))
        field.update(reference(root, path))
        field.update(shape=[2, 3], decodedLength=6 * size)
    if request is not None and "sourceProvenance" in request:
        receipt["sourceQuality"] = quality_fixture(root, request, receipt)
    tile_path = directory / "tile.json"
    write_json(tile_path, receipt)
    if request is not None:
        inputs = root / "inputs"
        inputs.mkdir(exist_ok=True)
        preset = inputs / "resolved-preset.json"
        settings = inputs / "effective-settings.json"
        write_json(preset, {"profile": "fixture"})
        write_json(
            settings,
            {
                "schemaVersion": 1,
                "kind": "preview-effective-settings",
                "id": request["id"],
                "settings": effective_fixture(),
            },
        )
        inventory = inputs / "inventory.json"
        write_json(
            inventory,
            {
                "schemaVersion": 1,
                "kind": "preview-input-inventory",
                "id": request["id"],
                "codeIdentity": request["codeIdentity"],
                "resources": [],
                "retainedRuntimeInputs": [],
                **(
                    {"sourceQuality": receipt["sourceQuality"]}
                    if "sourceQuality" in receipt
                    else {}
                ),
            },
        )
        result = {
            "schemaVersion": 1,
            "kind": "preview-worker-result",
            "id": request["id"],
            "status": "complete",
            "tile": reference(root, tile_path),
            "inputs": {
                "scenario": reference(root, inputs / "scenario.json"),
                "preset": reference(root, preset),
                "effectiveSettings": reference(root, settings),
                "inventory": reference(root, inventory),
            },
            "wallTimeSeconds": 0.25,
            "components": {
                "sourceProvenance": "complete"
                if request.get("sourceProvenance")
                else "not-requested"
            },
        }
        write_json(root / "worker-result.json", result)
    return receipt, reference(root, tile_path)


class PreviewBundleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.receipt, self.reference = make_fixture(self.root)

    def rewrite(self):
        path = self.root / self.reference["path"]
        write_json(path, self.receipt)
        self.reference = reference(self.root, path)

    def test_asymmetric_little_endian_fixture_retains_negative_zero_and_dry(self):
        tile = bundle.verify_tile(self.root, self.reference)
        self.assertEqual(
            [-3, 0, 12, 40, -100, 999], list(tile.planes["terrainY"].iter_values())
        )
        self.assertEqual(
            [(-3, -1), (1, -1), (4, -1), (-3, 3), (1, 3), (4, 3)],
            list(tile.sample_coordinates()),
        )
        self.assertEqual(
            2, list(tile.planes["mappedWaterSurfaceYValid"].iter_values())[1]
        )

    def test_checked_in_cross_language_fixture(self):
        root = SCRIPT_ROOT / "tests/fixtures/preview-v1"
        fixture = bundle.read_json(root / "fixture.json")
        tile = bundle.verify_tile(
            root, reference(root, root / "tiles/0000/attempt-1/tile.json")
        )
        self.assertEqual("9007199254740993", fixture["seed"])
        for name, expected in fixture["planes"].items():
            self.assertEqual(expected, list(tile.planes[name].iter_values()))

    def test_wrong_hash_is_rejected(self):
        self.receipt["fields"]["terrainY"]["sha256"] = "0" * 64
        self.rewrite()
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            bundle.verify_tile(self.root, self.reference)

    def test_truncated_stream_is_rejected_even_with_matching_compressed_hash(self):
        field = self.receipt["fields"]["terrainY"]
        path = self.root / field["path"]
        path.write_bytes(path.read_bytes()[:-4])
        field["sha256"] = bundle.digest(path)
        self.rewrite()
        with self.assertRaisesRegex(ValueError, "Truncated"):
            bundle.verify_tile(self.root, self.reference)

    def test_oversized_decoding_and_concatenated_streams_are_rejected(self):
        field = self.receipt["fields"]["terrainY"]
        path = self.root / field["path"]
        for payload in (
            gzip.compress(bytes(25)),
            gzip.compress(bytes(24)) + gzip.compress(b""),
        ):
            with self.subTest(payload=payload):
                path.write_bytes(payload)
                field["sha256"] = bundle.digest(path)
                self.rewrite()
                with self.assertRaises(ValueError):
                    bundle.verify_tile(self.root, self.reference)

    def test_unsafe_receipt_path_and_incorrect_counts_are_rejected(self):
        for path in (
            "../outside",
            "/absolute",
            "C:/absolute",
            "tiles\\bad",
            "tiles//bad",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                bundle.bundle_path(self.root, path)
        self.receipt["statistics"]["validSamples"] = 6
        self.rewrite()
        with self.assertRaisesRegex(ValueError, "count"):
            bundle.verify_tile(self.root, self.reference)

    def test_invalid_observed_enum_is_rejected(self):
        field = self.receipt["fields"]["waterBodyKind"]
        path = self.root / field["path"]
        path.write_bytes(gzip.compress(bytes([7, 0, 1, 0, 0, 255])))
        field["sha256"] = bundle.digest(path)
        self.rewrite()
        with self.assertRaisesRegex(ValueError, "enum"):
            bundle.verify_tile(self.root, self.reference)

    def test_coordinate_metadata_and_source_statistics_are_checked(self):
        for key, value in (
            ("anchorX", 0),
            ("sampleRule", "corner"),
            ("rowOrder", "x-major"),
        ):
            previous = self.receipt["grid"][key]
            self.receipt["grid"][key] = value
            self.rewrite()
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(ValueError, "coordinate"),
            ):
                bundle.verify_tile(self.root, self.reference)
            self.receipt["grid"][key] = previous
        self.receipt["statistics"]["degradedSamples"] = 0
        self.rewrite()
        with self.assertRaisesRegex(ValueError, "completeness"):
            bundle.verify_tile(self.root, self.reference)

    def test_duplicate_keys_and_nonfinite_json_are_rejected(self):
        path = self.root / "invalid.json"
        for content in ('{"id":"a","id":"b"}', '{"number":1e999}'):
            path.write_text(content)
            with self.subTest(content=content), self.assertRaises(ValueError):
                bundle.read_json(path)

    def test_missing_effective_defaults_and_invalid_core_settings_are_rejected(self):
        for key in (
            "sea_level",
            "ocean_floor_y",
            "max_terrain_y",
            "noise_settings",
            "generation",
            "inland_water",
            "requested_biome_integration",
        ):
            settings = effective_fixture()
            del settings[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                bundle._verify_effective_settings(settings, {})
        for key, value in (
            ("zoom", 13),
            ("sea_level", 319),
            ("min_y", 0),
            ("height", 256),
            ("biome_integration", "auto"),
        ):
            settings = effective_fixture()
            settings[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                bundle._verify_effective_settings(settings, {})
        for key, value in (
            ("enabled", 1),
            ("min_water_months", 13),
            ("water_infill", None),
        ):
            settings = effective_fixture()
            settings["inland_water"][key] = value
            with self.subTest(water=key), self.assertRaises(ValueError):
                bundle._verify_effective_settings(settings, {})


class PreviewCliTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.scenario = self.root / "scenario with spaces.json"
        write_json(self.scenario, {"schemaVersion": 1, "seed": "9007199254740993"})
        self.output = self.root / "new preview"
        self.arguments = [
            "preview",
            "--scenario",
            str(self.scenario),
            "--block-bounds",
            "-1",
            "-1",
            "2",
            "1",
            "--blocks-per-pixel",
            "4",
            "--output",
            str(self.output),
        ]
        self.identity = patch.object(
            preview,
            "code_identity",
            return_value={"status": "unavailable", "reason": "fixture"},
        )
        self.identity.start()
        self.addCleanup(self.identity.stop)

    def complete_worker(self, args, tasks, properties):
        self.assertEqual([":common:javaPreview"], tasks)
        self.assertEqual({"previewRequest"}, set(properties))
        request = bundle.read_json(Path(properties["previewRequest"]))
        self.assertEqual(1, request["blocksPerPixel"])
        self.assertEqual("dense-block-columns-v1", request["generationMode"])
        make_fixture(self.output, request)
        return 0

    def test_success_publishes_completed_producer_metadata(self):
        with (
            patch.object(process, "gradle", side_effect=self.complete_worker),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(0, cli.main(self.arguments))
        index, tile = bundle.read_preview(self.output)
        self.assertEqual("9007199254740993", index["seed"])
        self.assertEqual(5, index["statistics"]["validSamples"])
        self.assertEqual("not-requested", index["components"]["captures"])
        self.assertEqual(
            ["topography"], bundle.read_json(self.output / "request.json")["layers"]
        )
        self.assertTrue((self.output / "images/topography.png").is_file())
        self.assertFalse(
            any(path.name == "level.dat" for path in self.output.rglob("*"))
        )

    def test_failed_child_propagates_exit_and_keeps_inspectable_request(self):
        with patch.object(process, "gradle", return_value=17) as child:
            self.assertEqual(17, cli.main(self.arguments))
            self.assertEqual(1, child.call_count)
        self.assertTrue((self.output / "request.json").is_file())
        self.assertFalse((self.output / "preview.json").exists())
        self.assertEqual(17, bundle.read_json(self.output / "status.json")["exitCode"])

    def test_worker_and_cache_controls_reach_the_worker_and_closed_worker_cleanup(self):
        with (
            patch.object(process, "gradle", side_effect=self.complete_worker),
            patch.object(
                preview, "cleanup_source_cache", return_value={"status": "retained"}
            ) as cleanup,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                0,
                cli.main(
                    [
                        *self.arguments,
                        "--workers",
                        "32",
                        "--source-cache-mb",
                        "64",
                        "--keep-source-cache",
                    ]
                ),
            )
        for name in ("request.json", "plan.json"):
            request = bundle.read_json(self.output / name)
            self.assertEqual(
                (32, 64, True),
                (
                    request["workers"],
                    request["sourceCacheMb"],
                    request["keepSourceCache"],
                ),
            )
        cleanup.assert_called_once_with(
            self.output, keep_source_cache=True, worker_finished=True
        )
        self.assertEqual(
            "retained",
            bundle.read_json(self.output / "status.json")["sourceCache"]["status"],
        )

    def test_invalid_io_and_cache_limits_reject_before_any_worker_or_output(self):
        for flag, value in (
            ("--workers", "0"),
            ("--workers", "33"),
            ("--source-cache-mb", "0"),
        ):
            with (
                self.subTest(flag=flag, value=value),
                patch.object(process, "gradle") as launch,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(1, cli.main([*self.arguments, flag, value]))
                launch.assert_not_called()
                self.assertFalse(self.output.exists())

    def test_zero_exit_without_receipts_is_failed_not_complete(self):
        with (
            patch.object(process, "gradle", return_value=0),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(1, cli.main(self.arguments))
        self.assertFalse((self.output / "preview.json").exists())
        self.assertEqual(
            "failed", bundle.read_json(self.output / "status.json")["status"]
        )

    def test_output_collision_and_oversized_bounds_reject_before_launch(self):
        self.output.mkdir()
        with (
            patch.object(process, "gradle") as child,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(1, cli.main(self.arguments))
            child.assert_not_called()
        self.output.rmdir()
        oversized = self.arguments.copy()
        oversized[oversized.index("--block-bounds") + 3] = "600"
        with (
            patch.object(process, "gradle") as child,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(1, cli.main(oversized))
            child.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_default_topography_and_explicit_numeric_layer_selection(self):
        self.assertEqual(("topography",), preview_layers.select_layers(None))
        self.assertEqual((), preview_layers.select_layers("none"))
        self.assertEqual(
            (
                "topography",
                "height",
                "hillshade",
                "slope",
                "water",
                "water-height",
                "coastline",
                "bathymetry",
                "biomes",
                "quality",
            ),
            preview_layers.select_layers("all"),
        )

    def test_unavailable_layers_explain_requirement_before_launch(self):
        for names in ("unknown", "all,height", "height,height"):
            with (
                self.subTest(names=names),
                patch.object(process, "gradle") as child,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(1, cli.main([*self.arguments, "--layers", names]))
                child.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_layer_protocol_accepts_verified_tile_and_returns_coverage(self):
        fixture = self.root / "fixture"
        fixture.mkdir()
        _, ref = make_fixture(fixture)
        tile = bundle.verify_tile(fixture, ref)

        class Layer:
            def render(self, verified, output, **options):
                self.asserted = verified is tile
                return preview_layers.LayerResult(
                    output / "height.png", {"units": "block-y"}, {"validSamples": 5}
                )

        layer = Layer()
        with patch.dict(preview_layers._RENDERERS, {"height": layer}, clear=True):
            names = preview_layers.select_layers("all")
            result = preview_layers.render_layers(tile, self.root, names)
        self.assertTrue(layer.asserted)
        self.assertEqual(5, result["height"].coverage["validSamples"])

    def test_published_index_cannot_change_seed_grid_or_statistics(self):
        with (
            patch.object(process, "gradle", side_effect=self.complete_worker),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(0, cli.main(self.arguments))
        path = self.output / "preview.json"
        original = path.read_bytes()
        for key, value in (
            ("seed", "9007199254740992"),
            ("grid", {}),
            ("statistics", {}),
        ):
            index = json.loads(original)
            index[key] = value
            write_json(path, index)
            with self.subTest(key=key), self.assertRaises(ValueError):
                bundle.read_preview(self.output)
        path.write_bytes(original)

    def test_production_trusts_completed_metadata_and_explicit_reader_checks_inputs(
        self,
    ):
        def mutated_worker(args, tasks, properties):
            self.complete_worker(args, tasks, properties)
            request_path = Path(properties["previewRequest"])
            request = bundle.read_json(request_path)
            request["blocksPerPixel"] = 8
            write_json(request_path, request)
            return 0

        with (
            patch.object(process, "gradle", side_effect=mutated_worker),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(0, cli.main(self.arguments))
        with self.assertRaises(ValueError):
            bundle.read_preview(self.output)

    def test_missing_effective_default_prevents_publication(self):
        def incomplete_worker(args, tasks, properties):
            self.complete_worker(args, tasks, properties)
            result_path = self.output / "worker-result.json"
            result = bundle.read_json(result_path)
            settings_path = self.output / result["inputs"]["effectiveSettings"]["path"]
            effective = bundle.read_json(settings_path)
            del effective["settings"]["sea_level"]
            write_json(settings_path, effective)
            result["inputs"]["effectiveSettings"] = reference(
                self.output, settings_path
            )
            write_json(result_path, result)
            return 0

        with (
            patch.object(process, "gradle", side_effect=incomplete_worker),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(1, cli.main(self.arguments))
        self.assertFalse((self.output / "preview.json").exists())

    def test_source_changes_during_the_worker_prevent_publication(self):
        before = {"status": "complete", "sourceTreeSha256": "a" * 64}
        after = {"status": "complete", "sourceTreeSha256": "b" * 64}
        with (
            patch.object(preview, "code_identity", side_effect=[before, after]),
            patch.object(process, "gradle", side_effect=self.complete_worker),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(1, cli.main(self.arguments))
        self.assertFalse((self.output / "preview.json").exists())
        status = bundle.read_json(self.output / "status.json")
        self.assertEqual("failed", status["status"])
        self.assertIn("Source checkout changed", status["error"])


if __name__ == "__main__":
    unittest.main()
