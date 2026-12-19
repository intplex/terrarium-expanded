"""Planning coverage and cost contracts; no Minecraft worlds are launched."""

import copy
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

SPEC = importlib.util.spec_from_file_location(
    "visualtest_survey_plan", Path(__file__).resolve().parents[1] / "lib/survey_plan.py"
)
planner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(planner)


def template():
    return {
        "schemaVersion": 1,
        "id": "source-template",
        "seed": "7123456",
        "settings": {
            "worldPreset": "terrarium_expanded:earth",
            "base": "server-earth",
            "presetOverrides": {
                "zoom": 10,
                "biome_integration": "vanilla",
                "generation": {"caves": False},
            },
        },
        "region": {
            "haloChunks": 2,
            "requestOrder": "bounded-parallel",
            "concurrency": 4,
        },
        "additionalDatapacks": [],
        "serverProperties": {"generate-structures": True},
        "data": {"mode": "online-cache"},
        "expectations": [
            {"kind": "active-earth-profile"},
            {"kind": "all-requested-chunks-full"},
        ],
        "captures": [{"id": "old-context"}],
    }


def bounds(x0=-32, z0=-16, x1=80, z1=64):
    return dict(zip(planner.BOUND_KEYS, (x0, z0, x1, z1)))


class SurveyPlanTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.scenario = self.root / "template.json"
        self.scenario.write_text(json.dumps(template()), encoding="utf-8")

    def plan(self, name="survey", **options):
        options.setdefault("block_bounds", bounds())
        return planner.plan_survey(self.root / name, scenario=self.scenario, **options)

    def test_backend_is_recorded_and_ignores_unused_template_captures(self):
        plan = self.plan()
        self.assertEqual("auto", plan["requestedBackend"])
        self.assertEqual("server", plan["resolvedBackend"])
        self.assertEqual(plan["planDigest"], planner.plan_document_digest(plan))
        plan = self.plan("client", backend="client")
        self.assertEqual("client", plan["resolvedBackend"])
        plan = self.plan("screenshots", evidence_mode="diagnostics", captures=True)
        self.assertEqual("client", plan["resolvedBackend"])

    def test_server_with_screenshots_fails_without_creating_a_plan(self):
        with self.assertRaisesRegex(ValueError, "server backend"):
            self.plan(backend="server", evidence_mode="diagnostics", captures=True)
        self.assertFalse((self.root / "survey").exists())

    def test_full_grid_covers_negative_rectangle_exactly_once(self):
        plan = self.plan(tile_blocks=32)
        cells = set()
        for tile in plan["tiles"]:
            b = tile["bounds"]
            self.assertLessEqual(b["maxXExclusive"] - b["minX"], 32)
            self.assertLessEqual(b["maxZExclusive"] - b["minZ"], 32)
            for z in range(b["minZ"], b["maxZExclusive"]):
                for x in range(b["minX"], b["maxXExclusive"]):
                    self.assertNotIn((x, z), cells)
                    cells.add((x, z))
        self.assertEqual(112 * 80, len(cells))
        self.assertEqual(
            {(x, z) for z in range(-16, 64) for x in range(-32, 80)}, cells
        )
        self.assertTrue(plan["coverage"]["complete"])
        self.assertEqual(1, plan["coverage"]["fraction"])

    def test_non_chunk_bounds_align_outward_without_truncating_negatives(self):
        plan = self.plan(block_bounds=bounds(-17, -1, 17, 33), tile_blocks=32)
        self.assertEqual(bounds(-32, -16, 32, 48), plan["blockBounds"])
        self.assertEqual(bounds(-17, -1, 17, 33), plan["requestedBlockBounds"])
        self.assertEqual(4096, plan["coverage"]["requestedColumns"])

    def test_partial_edge_tiles_have_actual_chunk_cost(self):
        plan = self.plan(block_bounds=bounds(0, 0, 80, 48), tile_blocks=32)
        last = plan["tiles"][-1]
        self.assertEqual(bounds(64, 32, 80, 48), last["bounds"])
        self.assertEqual(256, last["scoredColumns"])
        self.assertEqual(25, last["requestedFullChunks"])
        self.assertEqual(
            sum(t["requestedFullChunks"] for t in plan["tiles"]),
            plan["cost"]["requestedFullChunksWithRepeatedHalos"],
        )

    def test_exact_inverse_projected_boundaries_do_not_add_a_chunk(self):
        for z0, z1 in ((-16, 16), (-27200, -26688), (0, 16)):
            west, north = planner.block_to_geo(-32, z0, 8)
            east, south = planner.block_to_geo(32, z1, 8)
            _, actual = planner._aligned_bounds([west, south, east, north], None, 8)
            self.assertEqual(bounds(-32, z0, 32, z1), actual)

    def test_sparse_grid_keeps_gaps_and_uses_distinct_spread_cells(self):
        plan = self.plan(
            block_bounds=bounds(0, 0, 512, 512), tile_blocks=64, sample_grid=[3, 2]
        )
        self.assertEqual(6, len(plan["tiles"]))
        self.assertEqual({0, 4, 7}, {t["gridX"] for t in plan["tiles"]})
        self.assertEqual({0, 7}, {t["gridZ"] for t in plan["tiles"]})
        self.assertEqual(6 / 64, plan["coverage"]["fraction"])
        self.assertFalse(plan["coverage"]["complete"])
        self.assertEqual(58 * 4096, plan["cost"]["unobservedColumns"])

    def test_single_sample_selects_middle_cell(self):
        plan = self.plan(
            block_bounds=bounds(0, 0, 512, 512), tile_blocks=64, sample_grid=[1, 1]
        )
        self.assertEqual((3, 3), (plan["tiles"][0]["gridX"], plan["tiles"][0]["gridZ"]))

    def test_huge_grid_is_bounded_before_enumeration_but_sparse_plan_is_possible(self):
        world = bounds(-524288, -524288, 524288, 524288)
        with self.assertRaisesRegex(ValueError, "Full coverage needs"):
            self.plan(zoom=12, tile_blocks=16, block_bounds=world)
        plan = self.plan(
            zoom=12,
            tile_blocks=16,
            block_bounds=world,
            sample_grid=[2, 2],
            evidence_mode="diagnostics",
        )
        self.assertEqual(4, len(plan["tiles"]))
        self.assertEqual(65536**2, plan["cost"]["fullCoverageTileCount"])
        self.assertEqual(1024, plan["coverage"]["plannedScoredColumns"])

    def test_canadian_arctic_plan_records_large_cost_without_generating_worlds(self):
        plan = planner.plan_survey(
            self.root / "arctic",
            scenario=self.scenario,
            bounds=[-141, 65, -60, 84],
            sample_grid=[4, 3],
        )
        self.assertEqual(12, len(plan["tiles"]))
        self.assertGreater(plan["cost"]["fullCoverageTileCount"], 500)
        self.assertGreater(plan["coverage"]["requestedColumns"], 100_000_000)
        self.assertLess(plan["coverage"]["fraction"], 0.05)
        self.assertEqual(8, plan["zoom"])

    def test_generated_scenario_preserves_recipe_and_moves_spawn_to_tile(self):
        old_bytes = self.scenario.read_bytes()
        plan = self.plan(tile_blocks=32)
        for tile in plan["tiles"]:
            path = self.root / "survey" / tile["scenarioPath"]
            scenario = json.loads(path.read_text())
            patch = scenario["settings"]["presetOverrides"]
            self.assertEqual("7123456", scenario["seed"])
            self.assertEqual({"caves": False}, patch["generation"])
            self.assertEqual(8, patch["zoom"])
            x, z = planner._project(
                patch["spawn_longitude"], patch["spawn_latitude"], 8
            )
            b = tile["bounds"]
            self.assertAlmostEqual((b["minX"] + b["maxXExclusive"]) / 2, x)
            self.assertAlmostEqual((b["minZ"] + b["maxZExclusive"]) / 2, z)
            self.assertEqual([], scenario["captures"])
            self.assertEqual([], scenario["expectations"])
            self.assertEqual(
                tile["scenarioSha256"], hashlib.sha256(path.read_bytes()).hexdigest()
            )
        self.assertEqual(old_bytes, self.scenario.read_bytes())

    def test_map_first_plan_records_image_scale_without_screenshots(self):
        plan = self.plan(blocks_per_pixel=4)
        self.assertEqual("maps", plan["evidenceMode"])
        self.assertEqual(0, plan["cost"]["initialCaptures"])
        self.assertEqual((28, 20), (plan["image"]["width"], plan["image"]["height"]))
        self.assertEqual(4, plan["image"]["blocksPerPixel"])

    def test_serial_request_orders_do_not_emit_parallel_concurrency(self):
        for order in ("sequential", "reversed", "bounded-parallel"):
            with self.subTest(order=order):
                source = template()
                source["region"]["requestOrder"] = order
                source["region"].pop("concurrency", None)
                self.scenario.write_text(json.dumps(source))
                plan = self.plan(order, tile_blocks=32)
                for tile in plan["tiles"]:
                    scenario = json.loads(
                        (self.root / order / tile["scenarioPath"]).read_text()
                    )
                    self.assertEqual(order, scenario["region"]["requestOrder"])
                    self.assertEqual(
                        order == "bounded-parallel",
                        "concurrency" in scenario["region"],
                    )

    def test_structure_override_is_recorded_in_immutable_plan_and_tiles(self):
        source = template()
        source["serverProperties"]["generate-structures"] = False
        self.scenario.write_text(json.dumps(source))
        original = self.scenario.read_bytes()
        plans = []
        for name, override, expected in (
            ("scenario", None, False),
            ("on", True, True),
            ("off", False, False),
        ):
            with self.subTest(override=override):
                plan = self.plan(name, structures=override)
                plans.append(plan)
                self.assertIs(expected, plan["structures"])
                for tile in plan["tiles"]:
                    path = self.root / name / tile["scenarioPath"]
                    scenario = json.loads(path.read_text())
                    self.assertIs(
                        expected, scenario["serverProperties"]["generate-structures"]
                    )
                    self.assertEqual(
                        tile["scenarioSha256"],
                        hashlib.sha256(path.read_bytes()).hexdigest(),
                    )
        self.assertEqual(original, self.scenario.read_bytes())
        self.assertNotEqual(plans[0]["planDigest"], plans[1]["planDigest"])

    def test_diagnostic_screenshots_are_explicit_and_keep_their_view_in_range(self):
        plan = self.plan(evidence_mode="diagnostics", captures=True)
        scenario = json.loads(
            (self.root / "survey" / plan["tiles"][0]["scenarioPath"]).read_text()
        )
        self.assertEqual(1, len(scenario["captures"]))
        self.assertEqual(90, scenario["captures"][0]["pitch"])
        self.assertLess(scenario["captures"][0]["surfaceOffset"] + 1.62, 4 * 16)
        self.assertEqual(template()["expectations"], scenario["expectations"])
        self.assertEqual(len(plan["tiles"]), plan["cost"]["initialCaptures"])

    def test_relative_datapacks_are_relocated_without_changing_input(self):
        source = template()
        (self.root / "pack").mkdir()
        source["additionalDatapacks"] = [{"id": "extra", "path": "pack"}]
        source["datapackOrder"] = ["server-earth", "extra"]
        self.scenario.write_text(json.dumps(source))
        plan = self.plan()
        generated = json.loads(
            (self.root / "survey" / plan["tiles"][0]["scenarioPath"]).read_text()
        )
        self.assertEqual(
            str((self.root / "pack").resolve()),
            generated["additionalDatapacks"][0]["path"],
        )
        self.assertEqual(source["datapackOrder"], generated["datapackOrder"])
        self.assertEqual(
            "pack",
            json.loads(self.scenario.read_text())["additionalDatapacks"][0]["path"],
        )

    def test_plan_identity_is_deterministic_and_detects_changed_recipe(self):
        first, second = self.plan("first"), self.plan("second")
        self.assertEqual(first["planDigest"], second["planDigest"])
        modified = copy.deepcopy(first)
        modified["tiles"][0]["bounds"]["minX"] -= 16
        self.assertNotEqual(first["planDigest"], planner.plan_document_digest(modified))
        source = template()
        source["seed"] = "99"
        self.scenario.write_text(json.dumps(source))
        third = self.plan("third")
        self.assertNotEqual(first["planDigest"], third["planDigest"])

    def test_existing_output_is_never_merged_or_overwritten(self):
        first = self.plan()
        path = self.root / "survey/plan.json"
        before = path.read_bytes()
        with self.assertRaises(FileExistsError):
            self.plan()
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(
            first["planDigest"], json.loads(path.read_text())["planDigest"]
        )

    def test_invalid_geometry_and_options_create_no_output(self):
        cases = [
            {"zoom": True},
            {"zoom": 7},
            {"zoom": 13},
            {"tile_blocks": 513},
            {"tile_blocks": 17},
            {"tile_blocks": 0},
            {"evidence_mode": "unknown"},
            {"captures": True},
            {"structures": "off"},
            {"structures": 0},
            {"blocks_per_pixel": True},
            {"blocks_per_pixel": 3},
            {"sample_grid": [0, 2]},
            {"sample_grid": [2, True]},
            {"sample_grid": [10, 10]},
            {"sample_grid": [100, 100]},
            {"survey_id": "../escape"},
            {"block_bounds": bounds(0, 0, 0, 16)},
            {"block_bounds": bounds(-40000, 0, 16, 16)},
            {"block_bounds": bounds(False, 0, 16, 16)},
        ]
        for index, options in enumerate(cases):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.plan(str(index), **options)
            self.assertFalse((self.root / str(index)).exists())

    def test_geographic_validation_rejects_wrap_poles_nonfinite_and_ambiguous_input(
        self,
    ):
        for value in (
            [170, 60, -170, 80],
            [-20, 80, 20, 90],
            [-20, 80, 20, 80],
            [0, 0, math.nan, 10],
            [False, 0, 1, 1],
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                planner.plan_survey(
                    self.root / "bad", scenario=self.scenario, bounds=value
                )
        with self.assertRaises(ValueError):
            planner.plan_survey(
                self.root / "bad",
                scenario=self.scenario,
                bounds=[0, 0, 1, 1],
                block_bounds=bounds(),
            )

    def test_unsupported_template_modes_are_rejected_before_writing(self):
        variants = []
        for base in ("bundled", None):
            source = template()
            source["settings"]["base"] = base
            variants.append(source)
        source = template()
        source["settings"]["presetFile"] = "some-preset.json"
        variants.append(source)
        source = template()
        source["settings"]["presetOverrides"]["biome_integration"] = "modded"
        variants.append(source)
        for key, value in (
            ("schemaVersion", True),
            ("seed", 2**60),
            ("seed", str(2**63)),
            ("rendererCalibration", True),
            ("expectedStartupFailure", {}),
        ):
            source = template()
            source[key] = value
            variants.append(source)
        for index, source in enumerate(variants):
            self.scenario.write_text(json.dumps(source))
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.plan(str(index))
            self.assertFalse((self.root / str(index)).exists())


if __name__ == "__main__":
    unittest.main()
