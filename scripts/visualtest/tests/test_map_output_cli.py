"""Public compact map controls keep full numeric planes and optional inspectors."""

import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.tests.support.regional as regional_fixtures
import visualtest.tests.test_preview as preview_fixtures
from visualtest.runtime import process

cli = preview_fixtures.cli
bundle = preview_fixtures.bundle


class MapOutputCliTests(unittest.TestCase):
    complete_worker = preview_fixtures.PreviewCliTests.complete_worker

    def setUp(self):
        preview_fixtures.PreviewCliTests.setUp(self)

    def command(self, arguments):
        with (
            patch.object(
                process, "gradle", side_effect=self.complete_worker
            ) as producer,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return cli.main(arguments), producer

    def preview(self, name, *, mode=None, overlay=None, layers="topography"):
        arguments = self.arguments.copy()
        self.output = self.root / name
        arguments[arguments.index("--output") + 1] = str(self.output)
        arguments += ["--layers", layers]
        if mode is not None:
            arguments += ["--map-details", mode]
        if overlay is not None:
            arguments += ["--uncertainty-overlay", overlay]
        code, _ = self.command(arguments)
        self.assertEqual(0, code)
        return bundle.read_preview(self.output)[0]

    def test_new_preview_defaults_to_compact_maps_and_keeps_verified_numeric_planes(
        self,
    ):
        index = self.preview("default")
        options = {
            "mapDetails": "none",
            "uncertaintyOverlay": True,
            "overviewMinimumSpacing": 4,
        }
        for name in ("request.json", "plan.json", "preview.json"):
            self.assertEqual(
                options, bundle.read_json(self.output / name)["renderOptions"]
            )
        metadata = bundle.read_json(self.output / "images/topography.json")
        self.assertFalse(
            {"values", "validity", "xCoordinates", "zCoordinates"} & metadata.keys()
        )
        self.assertFalse((self.output / "images/topography.html").exists())
        self.assertNotIn("report", index["layers"]["topography"]["legend"])
        self.assertIn("Map metadata", (self.output / "report.html").read_text())
        _, tile = bundle.read_preview(self.output)
        self.assertIn("terrainY", tile.planes)
        self.assertEqual(6, len(list(tile.planes["terrainY"].iter_values())))

    def test_public_modes_generate_only_requested_inspectors_with_identical_pngs(self):
        images = []
        for mode in ("none", "json", "html", "all"):
            with self.subTest(mode=mode):
                self.preview(mode, mode=mode)
                images.append((self.output / "images/topography.png").read_bytes())
                document = bundle.read_json(self.output / "images/topography.json")
                self.assertEqual(mode in ("json", "all"), "values" in document)
                self.assertEqual(
                    mode in ("html", "all"),
                    (self.output / "images/topography.html").exists(),
                )
        self.assertTrue(all(image == images[0] for image in images))

    def test_index_cannot_claim_different_map_settings_than_frozen_request(self):
        index = self.preview("changed-options")
        index["renderOptions"]["mapDetails"] = "all"
        preview_fixtures.write_json(self.output / "preview.json", index)
        with self.assertRaises(ValueError):
            bundle.read_preview(self.output)

    def test_uncertainty_overlay_off_omits_overlay_file_and_report_control_but_keeps_counts(
        self,
    ):
        index = self.preview("no-overlay", overlay="off", layers="water")
        layer = index["layers"]["water"]
        self.assertFalse((self.output / "images/water-uncertainty.png").exists())
        self.assertNotIn("uncertaintyOverlay", layer["legend"])
        page = (self.output / "report.html").read_text()
        self.assertNotIn("water-uncertainty.png", page)
        self.assertNotIn("Show source uncertainty", page)
        self.assertGreater(layer["coverage"]["uncertainSamples"], 0)
        self.assertIn("uncertain", page)

    def test_offline_render_defaults_compact_and_accepts_explicit_detail_modes(self):
        self.preview("parent", mode="all")
        source = self.output
        for mode in (None, "json", "html", "all"):
            with self.subTest(mode=mode):
                output = self.root / ("render-" + str(mode))
                arguments = ["render", str(source), "--output", str(output)]
                if mode is not None:
                    arguments += ["--map-details", mode]
                code, producer = self.command(arguments)
                self.assertEqual(0, code)
                producer.assert_not_called()
                result = bundle.read_json(output / "render.json")
                self.assertEqual(mode or "none", result["renderOptions"]["mapDetails"])
                metadata = bundle.read_json(output / "images/topography.json")
                self.assertEqual(mode in ("json", "all"), "values" in metadata)
                self.assertEqual(
                    mode in ("html", "all"),
                    (output / "images/topography.html").exists(),
                )


class RegionalMapOutputCliTests(unittest.TestCase):
    runner = regional_fixtures.RegionalCase.runner

    def setUp(self):
        regional_fixtures.RegionalCase.setUp(self)

    def gradle(self, args, tasks, properties):
        self.assertEqual([":common:javaPreview"], tasks)
        return self.runner(Path(properties["previewRequest"]))

    def command(self, *arguments):
        with (
            patch.object(process, "gradle", side_effect=self.gradle) as producer,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return cli.main(["preview", *arguments]), producer

    def plan(self, *options):
        code, producer = self.command(
            "--scenario",
            str(self.scenario),
            "--plan-only",
            "--layers",
            "topography,water",
            "--block-bounds",
            "-17",
            "-11",
            "31",
            "37",
            "--tile-blocks",
            "32",
            "--blocks-per-pixel",
            "8",
            "--output",
            str(self.output),
            *options,
        )
        self.assertEqual(0, code)
        producer.assert_not_called()
        return bundle.read_json(self.output / "plan.json")

    def test_plan_freezes_compact_default_or_explicit_map_options(self):
        for mode, overlay in (
            (None, None),
            ("json", "off"),
            ("html", "on"),
            ("all", "off"),
        ):
            with self.subTest(mode=mode, overlay=overlay):
                self.output = self.root / f"region-{mode}"
                options = []
                if mode is not None:
                    options += ["--map-details", mode, "--uncertainty-overlay", overlay]
                plan = self.plan(*options)
                self.assertEqual(
                    {
                        "mapDetails": mode or "none",
                        "uncertaintyOverlay": overlay != "off",
                    },
                    plan["renderOptions"],
                )

    def test_resume_rejects_map_option_edits_before_starting_java(self):
        self.plan()
        frozen = (self.output / "plan.json").read_bytes()
        for option in (
            ("--map-details", "all"),
            ("--map-details", "none"),
            ("--uncertainty-overlay", "off"),
        ):
            with self.subTest(option=option):
                code, producer = self.command("--resume", str(self.output), *option)
                self.assertNotEqual(0, code)
                producer.assert_not_called()
                self.assertEqual(frozen, (self.output / "plan.json").read_bytes())

    def test_regional_index_map_settings_must_match_frozen_plan(self):
        self.plan()
        index = bundle.read_json(self.output / "preview.json")
        index["renderOptions"]["uncertaintyOverlay"] = False
        preview_fixtures.write_json(self.output / "preview.json", index)
        with self.assertRaises(ValueError):
            bundle.read_regional_preview(self.output)

    def test_partial_report_fits_observed_samples_and_offers_planned_area_toggle(self):
        plan = self.plan("--uncertainty-overlay", "off")
        code, producer = self.command("--resume", str(self.output))
        self.assertEqual(0, code)
        self.assertEqual(1, producer.call_count)
        index, _ = bundle.read_regional_preview(self.output)
        window = plan["tiles"][0]["sampleWindow"]
        expected = [
            window["minColumn"],
            window["minRow"],
            window["maxColumnExclusive"] - window["minColumn"],
            window["maxRowExclusive"] - window["minRow"],
        ]
        self.assertEqual(expected, index["observedSampleWindow"])
        page = (self.output / "report.html").read_text()
        observed = " ".join(map(str, expected))
        grid = plan["globalGrid"]
        full = f"0 0 {grid['width']} {grid['height']}"
        self.assertIn(f'viewBox="{observed}"', page)
        self.assertIn(f'data-observed="{observed}"', page)
        self.assertIn(f'data-planned="{full}"', page)
        self.assertIn("Show entire planned area", page)
        self.assertIn("gaps inside that extent remain unobserved", page)
        self.assertNotIn("Show source uncertainty", page)
        self.assertNotIn("water-uncertainty.png", page)
        self.assertNotIn("Coordinate inspector", page)
        for layer in index["layers"].values():
            self.assertFalse(
                (self.output / Path(layer["image"]).with_suffix(".json")).exists()
            )
            self.assertNotIn("values", layer["legend"])
        from visualtest.tests.test_tiled_region import unpack

        manifest = bundle.read_json(self.output / index["viewer"]["path"])
        self.assertTrue(manifest["dataTiles"])
        for record in manifest["dataTiles"]:
            width, height = record["window"][2:]
            self.assertLessEqual(max(width, height), 128)
            payload = unpack(self.output / record["path"])
            self.assertIn("effectiveSolidTopY", payload["fields"])
            self.assertEqual(
                width * height, len(payload["fields"]["effectiveSolidTopY"]["validity"])
            )


if __name__ == "__main__":
    unittest.main()
