"""Public regional preview planning and bounded resume without Java."""

import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.tests.support.regional as fixtures
from visualtest.runtime import process
from visualtest.tests.test_preview import cli


class RegionalCliTests(fixtures.RegionalCase):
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
        timing = fixtures.bundle.read_json(self.output / "timings.json")
        self.assertEqual(1, timing["phases"]["planning"]["count"])
        self.assertGreaterEqual(timing["phases"]["planning"]["elapsedSeconds"], 0)
        self.assertNotIn("worker", timing)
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
            ("--workers", "33"),
            ("--source-cache-mb", "0"),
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

    def test_resume_can_override_execution_limits_without_editing_the_frozen_plan(self):
        self.plan(workers=2, source_cache_mb=256, keep_source_cache=True)
        original = (self.output / "plan.json").read_bytes()
        code, _ = self.command(
            "--resume",
            str(self.output),
            "--workers",
            "32",
            "--source-cache-mb",
            "64",
            "--no-keep-source-cache",
        )
        self.assertEqual(0, code)
        self.assertEqual(original, (self.output / "plan.json").read_bytes())
        batch = self.calls[0]
        self.assertEqual(32, batch["workers"])
        for request in [
            batch,
            fixtures.bundle.read_json(Path(batch["tasks"][0]["request"])),
        ]:
            self.assertEqual(32, request["workers"])
            self.assertNotIn("ioWorkers", request)
            self.assertEqual(64, request["sourceCacheMb"])
            self.assertFalse(request["keepSourceCache"])

    def test_single_scenario_worker_controls_do_not_select_a_regional_bundle(self):
        with (
            patch(
                "visualtest.previews.controller.execute_preview", return_value=0
            ) as single,
            patch("visualtest.previews.regional.execute_regional_preview") as regional,
        ):
            code, launch = self.command(
                "--scenario",
                str(self.scenario),
                "--workers",
                "32",
                "--source-cache-mb",
                "64",
                "--keep-source-cache",
                "--output",
                str(self.output),
            )
        self.assertEqual(0, code)
        launch.assert_not_called()
        regional.assert_not_called()
        self.assertEqual(
            (32, 64, True),
            tuple(
                single.call_args.kwargs[name]
                for name in (
                    "workers",
                    "source_cache_mb",
                    "keep_source_cache",
                )
            ),
        )

    def test_removed_io_flag_is_not_a_hidden_second_worker_control(self):
        with (
            patch.object(process, "gradle") as launch,
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            cli.main(["preview", "--io-workers", "4"])
        launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
