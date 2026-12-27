"""Public regional preview planning and bounded resume without Java."""

import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.tests.support.regional as fixtures
from visualtest.runtime import process
from visualtest.tests.test_preview import cli


class RegionalCliTests(unittest.TestCase):
    runner = fixtures.RegionalCase.runner

    def setUp(self):
        fixtures.RegionalCase.setUp(self)

    def command(self, *arguments):
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
            patch.object(process, "gradle", side_effect=self.gradle) as launch,
        ):
            code = cli.main(["preview", *arguments])
        return code, launch

    def gradle(self, args, tasks, properties):
        self.assertEqual([":common:javaPreview"], tasks)
        return self.runner(Path(properties["previewRequest"]))

    def test_plan_only_is_offline_and_resume_defaults_to_one_tile(self):
        code, launch = self.command(
            "--scenario",
            str(self.scenario),
            "--plan-only",
            "--block-bounds",
            "-17",
            "-11",
            "31",
            "37",
            "--blocks-per-pixel",
            "8",
            "--tile-blocks",
            "32",
            "--layers",
            "none",
            "--output",
            str(self.output),
        )
        self.assertEqual(0, code)
        launch.assert_not_called()
        self.assertFalse(self.calls)
        code, _ = self.command("--resume", str(self.output))
        self.assertEqual(0, code)
        self.assertEqual(1, len(self.calls))
        self.assertEqual(1, len(self.calls[0]["tasks"]))

    def test_large_explicit_bounds_execute_only_one_tile_without_budget(self):
        code, _ = self.command(
            "--scenario",
            str(self.scenario),
            "--block-bounds",
            "-17",
            "-11",
            "1151",
            "37",
            "--blocks-per-pixel",
            "8",
            "--layers",
            "none",
            "--output",
            str(self.output),
        )
        self.assertEqual(0, code)
        self.assertEqual(1, len(self.calls[0]["tasks"]))
        index = fixtures.bundle.read_json(self.output / "preview.json")
        self.assertEqual("partial", index["status"])
        self.assertGreater(index["coverage"]["plannedTiles"], 1)

    def test_resume_rejects_mutating_flags_and_invalid_budgets_before_launch(self):
        fixtures.regional.plan_regional_preview(
            self.output,
            scenario=self.scenario,
            project=fixtures.PROJECT_ROOT,
            layers="none",
        )
        for flags in (
            ("--max-tiles", "0"),
            ("--workers", "0"),
            ("--workers", "9"),
            ("--layers", "height"),
            ("--zoom", "10"),
            ("--plan-only",),
        ):
            with self.subTest(flags=flags):
                code, launch = self.command("--resume", str(self.output), *flags)
                self.assertNotEqual(0, code)
                launch.assert_not_called()

    def test_zero_tile_size_fails_without_creating_output_or_launching(self):
        code, launch = self.command(
            "--scenario",
            str(self.scenario),
            "--tile-blocks",
            "0",
            "--layers",
            "none",
            "--output",
            str(self.output),
        )
        self.assertNotEqual(0, code)
        launch.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_area_only_uses_vanilla_server_earth_template_and_inherits_zoom(self):
        code, launch = self.command(
            "--block-bounds",
            "-17",
            "-11",
            "31",
            "37",
            "--plan-only",
            "--layers",
            "none",
            "--output",
            str(self.output),
        )
        self.assertEqual(0, code)
        launch.assert_not_called()
        plan = fixtures.bundle.read_json(self.output / "plan.json")
        scenario = fixtures.bundle.read_json(self.output / plan["scenario"]["path"])
        self.assertEqual(10, plan["zoom"])
        self.assertEqual("server-earth", scenario["settings"]["base"])
        self.assertEqual(
            "vanilla", scenario["settings"]["presetOverrides"]["biome_integration"]
        )


if __name__ == "__main__":
    unittest.main()
