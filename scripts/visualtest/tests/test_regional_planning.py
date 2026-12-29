"""Frozen regional planning contracts."""

import unittest

import visualtest.previews.bundle as bundle
from visualtest.surveys.plan import plan_document_digest
from visualtest.tests.support.regional import (
    RegionalCase,
    bounds,
    coordinates,
)
from visualtest.tests.test_preview import (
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
            {"workers": 33},
            {"workers": True},
            {"source_cache_mb": 0},
            {"source_cache_mb": 1 << 31},
            {"keep_source_cache": 1},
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
                "native-columns",
                {"block_bounds": bounds(-20000, -20000, 20000, 20000), "spacing": 1},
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
            (14747, 15045), (plan["globalGrid"]["width"], plan["globalGrid"]["height"])
        )
        self.assertEqual(
            (922, 941, 16),
            tuple(
                plan["overviewGrid"][key]
                for key in ("width", "height", "blocksPerPixel")
            ),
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

    def test_execution_defaults_and_legacy_plans_keep_the_same_numeric_grid(self):
        from visualtest.previews.regional.planning import load_regional_plan

        plan = self.plan()
        self.assertEqual(
            (1, 256, False),
            (plan["workers"], plan["sourceCacheMb"], plan["keepSourceCache"]),
        )
        parallel = self.plan(
            "parallel",
            workers=32,
            source_cache_mb=1,
            keep_source_cache=True,
        )
        self.assertEqual(plan["globalGrid"], parallel["globalGrid"])
        for name in ("workers", "sourceCacheMb", "keepSourceCache"):
            del plan[name]
        plan["ioWorkers"] = 4
        plan["planDigest"] = plan_document_digest(plan)
        write_json(self.output / "plan.json", plan)
        loaded = load_regional_plan(self.output)
        self.assertEqual(plan, loaded)


class StoredWorkerSettingsTests(unittest.TestCase):
    def test_legacy_io_is_a_fallback_and_never_overrides_workers(self):
        from visualtest.previews.options import stored_workers

        self.assertEqual(1, stored_workers({}))
        self.assertEqual(4, stored_workers({"ioWorkers": 4}))
        self.assertEqual(8, stored_workers({"workers": 8, "ioWorkers": 16}))
