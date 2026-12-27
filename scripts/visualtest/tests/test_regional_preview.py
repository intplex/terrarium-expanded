"""Regional planning, resumption and overview contracts."""

import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.previews.bundle as bundle
from visualtest.previews.regional import identity as regional_identity
from visualtest.previews.regional import ownership as regional_ownership
from visualtest.surveys.plan import plan_document_digest
from visualtest.tests.support.regional import (
    RegionalCase,
    bounds,
    complete_task,
    coordinates,
)
from visualtest.tests.test_preview import (
    reference,
    write_json,
)


class RegionalPlanTests(RegionalCase):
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


class RegionalExecutionTests(RegionalCase):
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
            regional_identity,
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
        with patch.object(regional_ownership, "_pid_alive", return_value=False):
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
            regional_identity.code_identity.return_value = {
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
        import visualtest.maps.preview_layers as preview_layers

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
