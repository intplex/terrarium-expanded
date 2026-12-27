"""Regional planning and resume contracts with offline synthetic payloads."""

import contextlib
import copy
import gzip
import io
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT_ROOT = Path(__file__).parents[1]
PROJECT_ROOT = SCRIPT_ROOT.parents[1]
sys.path.insert(0, str(SCRIPT_ROOT / "lib"))

import preview_bundle as bundle  # noqa: E402
import regional_preview as regional  # noqa: E402
from survey_plan import plan_document_digest  # noqa: E402
from test_preview import effective_fixture, quality_fixture, reference, write_json  # noqa: E402


def bounds(x0=-17, z0=-11, x1=31, z1=37):
    return dict(zip(bundle.BOUND_KEYS, (x0, z0, x1, z1)))


def coordinates(plan, window=None):
    """Independent contract implementation: clipped global cell centres."""
    grid = plan["globalGrid"]
    extent = grid["blockBounds"]
    spacing = grid["blocksPerPixel"]
    window = window or {
        "minColumn": 0,
        "minRow": 0,
        "maxColumnExclusive": grid["width"],
        "maxRowExclusive": grid["height"],
    }
    for row in range(window["minRow"], window["maxRowExclusive"]):
        for column in range(window["minColumn"], window["maxColumnExclusive"]):
            yield (
                min(
                    extent["maxXExclusive"] - 1,
                    extent["minX"] + column * spacing + spacing // 2,
                ),
                min(
                    extent["maxZExclusive"] - 1,
                    extent["minZ"] + row * spacing + spacing // 2,
                ),
            )


def complete_task(request_path, source_version=None, *, result_name="worker-result.json"):
    """Write real compressed planes and receipt references for one fake JVM task."""
    request = bundle.read_json(request_path)
    root = Path(request["output"])
    directory = root / "tiles/0000/attempt-1"
    directory.mkdir(parents=True, exist_ok=True)
    fixture = bundle.read_json(SCRIPT_ROOT / "tests/fixtures/preview-v1/fixture.json")
    receipt = copy.deepcopy(fixture["receipt"])
    global_grid, window = request["globalGrid"], request["sampleWindow"]
    points = list(coordinates({"globalGrid": global_grid}, window))
    width = window["maxColumnExclusive"] - window["minColumn"]
    height = window["maxRowExclusive"] - window["minRow"]
    count = len(points)
    receipt.update(
        blockBounds=request["blockBounds"],
        globalGrid=global_grid,
        sampleWindow=window,
        grid={
            "width": width,
            "height": height,
            "blocksPerPixel": request["blocksPerPixel"],
            "anchorX": global_grid["blockBounds"]["minX"],
            "anchorZ": global_grid["blockBounds"]["minZ"],
            "sampleRule": "clamped-cell-centre-v1",
            "rowOrder": "z-south-x-east",
        },
    )
    terrain = [100 + x // 4 + z // 8 for x, z in points]
    values = {
        name: terrain
        if name in ("terrainY", "effectiveSolidTopY")
        else [2] * count
        if name in ("inlandWaterYValid", "mappedWaterSurfaceYValid")
        else [1] * count
        if name
        in (
            "columnValid",
            "waterDataComplete",
            "inlandWaterEnabled",
            "sourceWaterDataAvailable",
            "sourceWaterPixelKnown",
        )
        else [0] * count
        for name in receipt["fields"]
    }
    for name, field in receipt["fields"].items():
        size, packing = bundle.TYPES[field["type"]]
        payload = b"".join(struct.pack(packing, value) for value in values[name])
        path = directory / (name + ".bin.gz")
        path.write_bytes(gzip.compress(payload, mtime=0))
        field.update(
            reference(root, path), shape=[height, width], decodedLength=count * size
        )
    receipt["statistics"] = {
        "plannedSamples": count,
        "validSamples": count,
        "missingSamples": 0,
        "degradedSamples": 0,
        "waterDataCompleteSamples": count,
        "inlandWaterEnabledSamples": count,
        "snapshotsVisited": len({(x // 16, z // 16) for x, z in points}),
        "terrainY": {"min": min(terrain), "max": max(terrain)},
        "effectiveSolidTopY": {"min": min(terrain), "max": max(terrain)},
    }
    receipt["sourceQuality"] = quality_fixture(root, request, receipt)
    if source_version is not None:
        quality_path = root / receipt["sourceQuality"]["path"]
        quality = bundle.read_json(quality_path)
        source_path = root / quality["inventory"]["generation"]["path"]
        sources = bundle.read_json(source_path)
        sources["inventory"].update(
            records=[
                {
                    "id": "terrain-fixture",
                    "dataset": "terrain",
                    "provider": "https://example.test/terrain",
                    "zoom": 10,
                    "resource": "tile/0/0",
                    "observations": 1,
                    "versions": [{"sha256": source_version * 64, "bytes": 12}],
                    "changedBytes": False,
                    "outcomes": ["decoded"],
                    "origins": ["disk"],
                }
            ],
            recordCount=1,
            changedKeys=0,
            missingKeys=0,
            stableBatchIdentity=True,
        )
        write_json(source_path, sources)
        quality["inventory"]["generation"] = reference(root, source_path)
        write_json(quality_path, quality)
        receipt["sourceQuality"] = reference(root, quality_path)
    tile_path = directory / "tile.json"
    write_json(tile_path, receipt)
    inputs = root / "inputs"
    source = Path(request["scenario"])
    (inputs / "scenario.json").write_bytes(source.read_bytes())
    scenario = bundle.read_json(source)
    settings = effective_fixture()
    settings["seed"] = scenario["seed"]
    for name, value in scenario["settings"].get("presetOverrides", {}).items():
        if isinstance(value, dict) and isinstance(settings.get(name), dict):
            settings[name].update(value)
        else:
            settings[name] = value
    write_json(inputs / "resolved-preset.json", {"fixture": "constant-profile"})
    write_json(
        inputs / "effective-settings.json",
        {
            "schemaVersion": 1,
            "kind": "preview-effective-settings",
            "id": request["id"],
            "settings": settings,
        },
    )
    write_json(
        inputs / "inventory.json",
        {
            "schemaVersion": 1,
            "kind": "preview-input-inventory",
            "id": request["id"],
            "codeIdentity": request["codeIdentity"],
            "resources": [],
            "retainedRuntimeInputs": [],
            "sourceQuality": receipt["sourceQuality"],
        },
    )
    result = {
        "schemaVersion": 1,
        "kind": "preview-worker-result",
        "id": request["id"],
        "status": "complete",
        "tile": reference(root, tile_path),
        "inputs": {
            key: reference(root, inputs / filename)
            for key, filename in (
                ("scenario", "scenario.json"),
                ("preset", "resolved-preset.json"),
                ("effectiveSettings", "effective-settings.json"),
                ("inventory", "inventory.json"),
            )
        },
        "wallTimeSeconds": 0.25,
        "statistics": receipt["statistics"],
        "components": {
            "sampling": "complete",
            "sourceQuality": "complete",
            "sourceProvenance": "not-requested",
        },
    }
    write_json(root / result_name, result)
    return request


class RegionalPlanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.scenario = self.root / "scenario.json"
        self.document = bundle.read_json(
            PROJECT_ROOT
            / "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json"
        )
        self.document["region"] = {
            "blockBounds": bounds(),
            "haloChunks": 2,
            "requestOrder": "bounded-parallel",
            "concurrency": 4,
        }
        write_json(self.scenario, self.document)
        identity = patch.object(
            regional,
            "code_identity",
            return_value={"status": "complete", "sourceTreeSha256": "a" * 64},
        )
        identity.start()
        self.addCleanup(identity.stop)

    def plan(self, name="preview", **options):
        return regional.plan_regional_preview(
            self.root / name,
            scenario=self.scenario,
            project=PROJECT_ROOT,
            **options,
        )

    def test_inherits_scenario_zoom_and_region_without_changing_recipe_or_spawn(self):
        original = self.scenario.read_bytes()
        plan = self.plan()
        self.assertEqual("preview-regional-plan", plan["kind"])
        self.assertEqual(10, plan["zoom"])
        self.assertEqual(bounds(), plan["blockBounds"])
        self.assertEqual(bounds(-32, -16, 32, 48), plan["alignedBlockBounds"])
        self.assertEqual(plan["planDigest"], plan_document_digest(plan))
        self.assertEqual(original, self.scenario.read_bytes())
        archived = bundle.read_json(self.root / "preview/inputs/scenario.json")
        self.assertEqual(self.document["settings"], archived["settings"])

    def test_negative_unaligned_grid_assigns_every_sample_to_exactly_one_owner(self):
        for spacing in (1, 2, 4, 8, 16, 32, 64):
            with self.subTest(spacing=spacing):
                plan = self.plan(f"spacing-{spacing}", spacing=spacing, tile_blocks=16)
                expected = set(coordinates(plan))
                actual = set()
                for tile in plan["tiles"]:
                    points = list(coordinates(plan, tile["sampleWindow"]))
                    self.assertTrue(points, "No zero-sample execution tasks")
                    b = tile["bounds"]
                    for x, z in points:
                        self.assertTrue(b["minX"] <= x < b["maxXExclusive"])
                        self.assertTrue(b["minZ"] <= z < b["maxZExclusive"])
                        self.assertNotIn((x, z), actual)
                        actual.add((x, z))
                self.assertEqual(expected, actual)
                self.assertEqual(
                    plan["globalGrid"]["width"] * plan["globalGrid"]["height"],
                    len(actual),
                )

    def test_single_and_split_scene_have_identical_global_coordinates(self):
        single = self.plan("single", spacing=8, tile_blocks=64)
        split = self.plan("split", spacing=8, tile_blocks=32)
        self.assertEqual(single["globalGrid"], split["globalGrid"])
        self.assertEqual(
            set(coordinates(single)),
            {
                point
                for tile in reversed(split["tiles"])
                for point in coordinates(split, tile["sampleWindow"])
            },
        )

    def test_exactly_one_area_selector_and_invalid_workers_fail_before_output(self):
        cases = (
            {"bounds": [-5, 20, 5, 21], "block_bounds": bounds()},
            {"preset": "canadian-arctic", "block_bounds": bounds()},
            {"workers": 0},
            {"workers": 9},
            {"workers": True},
            {"spacing": 3},
            {"spacing": True},
            {"tile_blocks": 15},
            {"tile_blocks": 528},
            {"source_provenance": True},
        )
        for index, options in enumerate(cases):
            with self.subTest(options=options):
                name = f"invalid-{index}"
                with self.assertRaises(ValueError):
                    self.plan(name, **options)
                self.assertFalse((self.root / name).exists())

    def test_oversized_work_is_rejected_before_materializing_or_downloading(self):
        for name, options in (
            (
                "tiles",
                {
                    "block_bounds": bounds(-32768, -32768, 32768, 32768),
                    "tile_blocks": 16,
                    "spacing": 64,
                },
            ),
            (
                "pixels",
                {"block_bounds": bounds(-10000, -10000, 10000, 10000), "spacing": 1},
            ),
        ):
            with self.subTest(name=name):
                with self.assertRaisesRegex(
                    ValueError, "limit|4,096|4096|16,777,216|resolution|split|pixels"
                ):
                    self.plan(name, **options)
                self.assertFalse((self.root / name).exists())

    def test_arctic_requested_grid_differs_from_outward_chunk_alignment(self):
        plan = self.plan("arctic", preset="canadian-arctic", zoom=8, spacing=8)
        self.assertEqual(
            (1844, 1881), (plan["globalGrid"]["width"], plan["globalGrid"]["height"])
        )
        aligned = plan["alignedBlockBounds"]
        self.assertEqual(
            (1846, 1882),
            (
                (aligned["maxXExclusive"] - aligned["minX"] + 7) // 8,
                (aligned["maxZExclusive"] - aligned["minZ"] + 7) // 8,
            ),
        )
        self.assertLessEqual(len(plan["tiles"]), 4096)
        self.assertFalse((self.root / "arctic/runtime-data").exists())
        self.assertFalse(any((self.root / "arctic").rglob("*.bin.gz")))


class RegionalExecutionTests(unittest.TestCase):
    plan = RegionalPlanTests.plan

    def setUp(self):
        RegionalPlanTests.setUp(self)
        self.calls = []
        self.source_version = None
        self.output = self.root / "preview"

    def runner(self, path):
        request = bundle.read_json(path)
        self.calls.append(request)
        for task in request["tasks"]:
            complete_task(Path(task["request"]), self.source_version)
        return 0

    def execute(self, **options):
        with contextlib.redirect_stdout(io.StringIO()):
            return regional.execute_regional_preview(
                self.output, project=PROJECT_ROOT, runner=self.runner, **options
            )

    def test_default_budget_completes_one_then_resume_skips_verified_attempt(self):
        plan = self.plan(tile_blocks=32, spacing=8, layers="none")
        self.assertEqual(0, self.execute())
        self.assertEqual(1, len(self.calls[0]["tasks"]))
        index = bundle.read_json(self.output / "preview.json")
        self.assertEqual(1, len(index["tiles"]))
        immutable = self.output / index["tiles"][0]["workerResult"]["path"]
        original = immutable.read_bytes()
        self.assertEqual(0, self.execute(max_tiles=20, workers=4))
        self.assertEqual(
            len(plan["tiles"]),
            len(bundle.read_json(self.output / "preview.json")["tiles"]),
        )
        self.assertEqual(original, immutable.read_bytes())
        self.assertEqual(len(plan["tiles"]) - 1, len(self.calls[1]["tasks"]))
        self.assertEqual(0, self.execute(max_tiles=20))
        self.assertEqual(
            2, len(self.calls), "A complete plan must not start another JVM"
        )

    def test_strict_positive_budget_and_bounded_workers(self):
        self.plan(layers="none")
        for options in (
            {"max_tiles": 0},
            {"max_tiles": -1},
            {"max_tiles": True},
            {"workers": 0},
            {"workers": 9},
        ):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    self.execute(**options)
        self.assertFalse(self.calls)

    def test_corrupt_published_plane_is_rejected_without_new_attempt(self):
        self.plan(layers="none", tile_blocks=32, spacing=8)
        self.execute()
        index = bundle.read_json(self.output / "preview.json")
        worker = self.output / index["tiles"][0]["workerResult"]["path"]
        result = bundle.read_json(worker)
        attempt = worker.parent
        receipt = bundle.read_json(attempt / result["tile"]["path"])
        plane = attempt / receipt["fields"]["terrainY"]["path"]
        plane.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "SHA-256|hash"):
            self.execute(retry_failed=True, retry_interrupted=True)
        self.assertEqual(1, len(self.calls))

    def test_live_writer_lock_and_changed_code_refuse_before_jvm(self):
        import os
        import socket

        self.plan(layers="none")
        write_json(
            self.output / ".run.lock",
            {
                "processId": os.getpid(),
                "hostname": socket.gethostname(),
                "token": "test-owner",
            },
        )
        with self.assertRaises(ValueError):
            self.execute()
        (self.output / ".run.lock").unlink()
        with patch.object(
            regional,
            "code_identity",
            return_value={"status": "complete", "sourceTreeSha256": "b" * 64},
        ):
            with self.assertRaisesRegex(ValueError, "code|checkout|identity|Source"):
                self.execute()
        self.assertFalse(self.calls)

    def test_failed_batch_keeps_complete_tile_and_retries_in_fresh_attempts(self):
        self.plan(layers="none", tile_blocks=32, spacing=8)
        normal = self.runner

        def failed(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            complete_task(Path(request["tasks"][0]["request"]))
            incomplete = bundle.read_json(Path(request["tasks"][1]["request"]))
            write_json(
                Path(incomplete["output"]) / "task-started.json", {"status": "started"}
            )
            (Path(incomplete["output"]) / "unpublished-payload.bin").write_bytes(
                b"partial"
            )
            return 1

        self.runner = failed
        self.assertNotEqual(0, self.execute(max_tiles=4))
        index = bundle.read_json(self.output / "preview.json")
        self.assertEqual(1, len(index["tiles"]))
        old_attempts = list(self.output.glob("tiles/*/attempt-*/request.json"))
        originals = {path: path.read_bytes() for path in old_attempts}
        self.runner = normal
        try:
            code = self.execute(max_tiles=4)
        except ValueError:
            pass
        else:
            self.assertNotEqual(0, code)
        self.assertEqual(
            1, len(self.calls), "Closed failed tasks require explicit retry"
        )
        self.assertEqual(0, self.execute(max_tiles=4, retry_failed=True))
        self.assertEqual(
            4, len(bundle.read_json(self.output / "preview.json")["tiles"])
        )
        for path, original in originals.items():
            self.assertEqual(original, path.read_bytes())
        self.assertTrue(list(self.output.rglob("unpublished-payload.bin")))

    def test_stale_owner_requires_explicit_retry_and_retains_lock_record(self):
        import socket

        self.plan(layers="none")
        write_json(
            self.output / ".run.lock",
            {
                "processId": 999999999,
                "hostname": socket.gethostname(),
                "token": "dead-owner",
            },
        )
        with patch.object(regional, "_pid_alive", return_value=False):
            with self.assertRaises(ValueError):
                self.execute()
            self.assertFalse(self.calls)
            self.assertEqual(0, self.execute(retry_interrupted=True))
        self.assertTrue(list(self.output.glob(".run.lock.stale-*")))

    def test_receipt_survives_controller_termination_before_index_publication(self):
        self.plan(layers="none", tile_blocks=64, spacing=8)
        normal = self.runner

        def terminated(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            complete_task(Path(request["tasks"][0]["request"]))
            raise KeyboardInterrupt

        self.runner = terminated
        try:
            self.execute()
        except KeyboardInterrupt:
            pass
        self.runner = normal
        self.assertEqual(0, self.execute())
        self.assertEqual(
            1,
            len(self.calls),
            "A verified orphan receipt must be recovered without sampling again",
        )
        self.assertEqual(
            1, len(bundle.read_json(self.output / "preview.json")["tiles"])
        )

    def test_changed_effective_profile_does_not_publish_second_tile(self):
        self.plan(layers="none", tile_blocks=32, spacing=8)
        self.assertEqual(0, self.execute())
        normal = self.runner

        def changed(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            for task in request["tasks"]:
                task_path = Path(task["request"])
                complete_task(task_path)
                attempt = Path(bundle.read_json(task_path)["output"])
                worker_path = attempt / "worker-result.json"
                worker = bundle.read_json(worker_path)
                settings_path = attempt / worker["inputs"]["effectiveSettings"]["path"]
                settings = bundle.read_json(settings_path)
                settings["settings"]["sea_level"] += 1
                write_json(settings_path, settings)
                worker["inputs"]["effectiveSettings"] = reference(
                    attempt, settings_path
                )
                write_json(worker_path, worker)
            return 0

        self.runner = changed
        try:
            code = self.execute()
        except ValueError:
            pass
        else:
            self.assertNotEqual(0, code)
        self.runner = normal
        self.assertEqual(
            1, len(bundle.read_json(self.output / "preview.json")["tiles"])
        )

    def test_changed_source_bytes_under_one_key_do_not_mix_completed_tiles(self):
        self.plan(layers="none", tile_blocks=32, spacing=8)
        self.source_version = "c"
        self.assertEqual(0, self.execute())
        first = bundle.read_json(self.output / "preview.json")
        self.assertEqual("observed-compatible", first["sourceIdentity"]["status"])
        self.source_version = "d"
        with self.assertRaisesRegex(ValueError, "Mixed source|mixed consumed"):
            self.execute()
        self.assertEqual(
            first["tiles"], bundle.read_json(self.output / "preview.json")["tiles"]
        )

    def test_payload_without_receipt_requires_explicit_interrupted_retry(self):
        self.plan(layers="none", tile_blocks=64, spacing=8)
        normal = self.runner

        def terminated(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            task = bundle.read_json(Path(request["tasks"][0]["request"]))
            (Path(task["output"]) / "unpublished-payload.bin").write_bytes(b"partial")
            raise KeyboardInterrupt

        self.runner = terminated
        with self.assertRaises(KeyboardInterrupt):
            self.execute()
        self.runner = normal
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.execute()
        self.assertEqual(1, len(self.calls))
        self.assertEqual(0, self.execute(retry_interrupted=True))
        self.assertEqual(2, len(self.calls))
        self.assertEqual(
            2, len(list(self.output.glob("tiles/*/attempt-*/request.json")))
        )
        self.assertTrue(list(self.output.rglob("unpublished-payload.bin")))

    def test_tampered_plan_refuses_resume_before_launch(self):
        self.plan(layers="none")
        path = self.output / "plan.json"
        plan = bundle.read_json(path)
        plan["layers"] = ["water"]
        write_json(path, plan)
        with self.assertRaisesRegex(ValueError, "digest"):
            self.execute()
        self.assertFalse(self.calls)

    def test_code_drift_during_worker_does_not_publish_its_receipt(self):
        self.plan(layers="none", tile_blocks=64, spacing=8)
        original = (self.output / "preview.json").read_bytes()
        normal = self.runner

        def changed(path):
            code = normal(path)
            regional.code_identity.return_value = {
                "status": "complete",
                "sourceTreeSha256": "b" * 64,
            }
            return code

        self.runner = changed
        with self.assertRaisesRegex(ValueError, "changed|identity|checkout"):
            self.execute()
        self.assertEqual(original, (self.output / "preview.json").read_bytes())
        self.assertTrue(list(self.output.glob("tiles/*/attempt-*/worker-result.json")))

    def test_unstarted_selected_task_stays_pending_and_needs_no_retry(self):
        plan = self.plan(layers="none", tile_blocks=32, spacing=8)
        normal = self.runner

        def failed_first(path):
            request = bundle.read_json(path)
            self.calls.append(request)
            first = bundle.read_json(Path(request["tasks"][0]["request"]))
            write_json(
                Path(first["output"]) / "worker-result.json",
                {
                    "schemaVersion": 1,
                    "kind": "preview-worker-result",
                    "id": first["id"],
                    "status": "failed",
                    "error": "synthetic first-task failure",
                },
            )
            return 1

        self.runner = failed_first
        self.assertEqual(1, self.execute(max_tiles=2))
        index = bundle.read_json(self.output / "preview.json")
        self.assertEqual(1, index["coverage"]["failedTiles"])
        self.assertEqual("failed", index["tileOutcomes"][plan["tiles"][0]["id"]])
        self.assertEqual("pending", index["tileOutcomes"][plan["tiles"][1]["id"]])
        self.assertEqual(2, index["lastBatch"]["selectedTiles"])
        self.assertEqual(1, index["lastBatch"]["attemptedTiles"])
        failed_request = Path(self.calls[0]["tasks"][0]["request"])
        original = failed_request.with_name("worker-result.json").read_bytes()
        self.runner = normal
        self.assertEqual(0, self.execute(tile_ids=[plan["tiles"][1]["id"]]))
        self.assertEqual(
            original, failed_request.with_name("worker-result.json").read_bytes()
        )
        self.assertEqual(
            "failed",
            bundle.read_json(self.output / "preview.json")["tileOutcomes"][
                plan["tiles"][0]["id"]
            ],
        )

    def test_complete_noop_resume_preserves_index_and_render_generation(self):
        self.plan(layers="topography", tile_blocks=64, spacing=8)
        self.assertEqual(0, self.execute())
        original = (self.output / "preview.json").read_bytes()
        renders = {
            path: bundle.digest(path)
            for path in (self.output / "renders").rglob("*")
            if path.is_file()
        }
        self.assertTrue(renders)
        self.assertEqual(0, self.execute())
        self.assertEqual(1, len(self.calls))
        self.assertEqual(original, (self.output / "preview.json").read_bytes())
        self.assertEqual(
            renders,
            {
                path: bundle.digest(path)
                for path in (self.output / "renders").rglob("*")
                if path.is_file()
            },
        )

    def test_resumed_render_replaces_only_published_owned_overview(self):
        self.plan(layers="topography", tile_blocks=32, spacing=8)
        self.assertEqual(0, self.execute())
        first = bundle.read_json(self.output / "preview.json")
        old_root = self.output / Path(first["layers"]["topography"]["image"]).parents[1]
        numeric_path = self.output / first["tiles"][0]["workerResult"]["path"]
        immutable = numeric_path.read_bytes()
        self.assertEqual(0, self.execute())
        current = bundle.read_json(self.output / "preview.json")
        current_root = (
            self.output / Path(current["layers"]["topography"]["image"]).parents[1]
        )
        self.assertFalse(old_root.exists())
        self.assertTrue(current_root.exists())
        self.assertEqual(
            [current_root], list((self.output / "renders").glob("render-*"))
        )
        self.assertEqual(immutable, numeric_path.read_bytes())
        self.assertEqual(2, current["coverage"]["completeTiles"])

    def test_failed_render_preserves_previous_overview_and_numeric_receipts(self):
        import preview_layers

        self.plan(layers="topography", tile_blocks=32, spacing=8)
        self.assertEqual(0, self.execute())
        first = bundle.read_json(self.output / "preview.json")
        old_root = self.output / Path(first["layers"]["topography"]["image"]).parents[1]
        files = {
            path: bundle.digest(path) for path in old_root.rglob("*") if path.is_file()
        }
        numeric_path = self.output / first["tiles"][0]["workerResult"]["path"]
        immutable = numeric_path.read_bytes()
        with patch.object(
            preview_layers,
            "render_regional_layers",
            side_effect=ValueError("synthetic renderer failure"),
        ):
            with self.assertRaisesRegex(ValueError, "renderer failure"):
                self.execute()
        self.assertEqual(
            files,
            {
                path: bundle.digest(path)
                for path in old_root.rglob("*")
                if path.is_file()
            },
        )
        self.assertEqual(immutable, numeric_path.read_bytes())


if __name__ == "__main__":
    unittest.main()
