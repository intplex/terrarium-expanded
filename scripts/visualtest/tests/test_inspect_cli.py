"""Subprocess acceptance for bounded offline agent queries over saved evidence."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.previews.bundle as bundle
import visualtest.tests.support.regional as regional_fixtures
import visualtest.tests.test_preview as preview_fixtures
import visualtest.tests.test_preview_compare as comparison_fixtures
from visualtest.runtime import process

SCRIPT_ROOT = Path(__file__).parents[1]
PROJECT_ROOT = SCRIPT_ROOT.parents[1]


def retained_preview(directory):
    """Retain a historical coarse archive through its explicit backend contract."""
    scenario = directory / "scenario with spaces.json"
    preview_fixtures.write_json(
        scenario, {"schemaVersion": 1, "seed": "9007199254740993"}
    )
    output = directory / "coarse preview"

    def retained_worker(request_path):
        request = bundle.read_json(request_path)
        if "generationMode" in request:
            raise AssertionError(
                "Historical archive must preserve its coarse sample grid"
            )
        preview_fixtures.make_fixture(output, request)
        return 0

    with (
        patch.object(
            preview_fixtures.preview,
            "code_identity",
            return_value={
                "status": "unavailable",
                "reason": "offline acceptance fixture",
            },
        ),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        code = preview_fixtures.preview.execute_preview(
            output,
            scenario=scenario,
            project=PROJECT_ROOT,
            bounds=dict(minX=-5, minZ=-3, maxXExclusive=5, maxZExclusive=4),
            spacing=4,
            layers="none",
            runner=retained_worker,
        )
        if code:
            raise AssertionError("Historical coarse fixture could not be retained")
    bundle.read_preview(output)
    return output


class InspectCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="agent inspect acceptance ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = retained_preview(self.root)

    def command(self, *arguments, source=None, expected=0):
        process = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_ROOT / "cli.py"),
                "inspect",
                str(source or self.source),
                *arguments,
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(expected, process.returncode, process.stderr + process.stdout)
        finding = json.loads(process.stdout)
        self.assertIsInstance(finding, dict)
        self.assertEqual(1, finding["schemaVersion"])
        return finding

    def test_subprocess_stdout_is_one_json_object_at_both_logging_levels(self):
        for level in ("normal", "debug"):
            with self.subTest(level=level):
                finding = self.command("--output-level", level)
                self.assertEqual("summary", finding["kind"])
                self.assertEqual("observed", finding["status"])
                self.assertEqual(
                    bundle.digest(self.source / "preview.json"),
                    finding["parent"]["indexSha256"],
                )

    def test_coarse_negative_off_grid_point_reports_actual_sample_and_units(self):
        finding = self.command(
            "--at", "-4", "-3", "--fields", "terrainY,effectiveSolidTopY"
        )
        self.assertEqual("point", finding["kind"])
        self.assertEqual({"x": -4, "z": -3}, finding["requested"])
        self.assertEqual({"x": -3, "z": -1}, finding["sampled"])
        self.assertFalse(finding["exact"])
        self.assertEqual(-3, finding["fields"]["terrainY"])
        self.assertEqual(-5, finding["fields"]["effectiveSolidTopY"])
        self.assertEqual("block-y", finding["units"]["terrainY"])
        exact = self.command("--at", "-3", "-1")
        self.assertTrue(exact["exact"])

    def test_rectangle_clips_to_footprint_and_pages_deterministically(self):
        args = ("--block-bounds", "-100", "-100", "100", "100", "--limit", "2")
        page = self.command(*args)
        self.assertEqual(
            {"minX": -5, "minZ": -3, "maxXExclusive": 5, "maxZExclusive": 4},
            page["clippedBlockBounds"],
        )
        observed = []
        while True:
            self.assertLessEqual(len(page["records"]), 2)
            observed.extend(
                (r["sampled"]["x"], r["sampled"]["z"]) for r in page["records"]
            )
            token = page["continuation"]
            if token is None:
                break
            self.assertIsInstance(token, str)
            page = self.command(*args, "--continuation", token)
        self.assertEqual(
            [(-3, -1), (1, -1), (4, -1), (-3, 3), (1, 3), (4, 3)], observed
        )
        empty = self.command("--block-bounds", "100", "100", "101", "101")
        self.assertEqual([], empty["records"])

    def test_continuation_refuses_changed_parent_or_query(self):
        args = ("--block-bounds", "-5", "-3", "5", "4", "--limit", "2")
        page = self.command(*args)
        self.assertIsInstance(page["continuation"], str)
        self.command(
            "--at", "-3", "-1", "--continuation", page["continuation"], expected=1
        )
        path = self.source / "preview.json"
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        self.command(*args, "--continuation", page["continuation"], expected=1)

    def test_invalid_manifest_fields_and_limits_have_json_errors(self):
        for arguments in (
            ("--limit", "0"),
            ("--limit", "1001"),
            ("--fields", "inventedField"),
        ):
            with self.subTest(arguments=arguments):
                self.command(*arguments, expected=1)
        path = self.source / "preview.json"
        index = bundle.read_json(path)
        index["schemaVersion"] = 100
        preview_fixtures.write_json(path, index)
        self.command(expected=1)

    def test_queries_never_call_network_gradle_or_a_producer(self):
        with (
            patch.object(process, "gradle") as gradle,
            patch.object(preview_fixtures.preview, "execute_preview") as producer,
            patch(
                "socket.socket",
                side_effect=AssertionError("offline query opened network"),
            ),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(
                0,
                preview_fixtures.cli.main(
                    ["inspect", str(self.source), "--at", "-3", "-1"]
                ),
            )
        self.assertEqual("point", json.loads(output.getvalue())["kind"])
        gradle.assert_not_called()
        producer.assert_not_called()

    def test_required_checks_pass_fail_and_remain_unresolved_on_same_fixture(self):
        expectation = self.root / "expectations.json"
        for maximum, minimum_samples, expected in ((6, 1, 0), (0, 1, 3), (6, 100, 2)):
            preview_fixtures.write_json(
                expectation,
                {
                    "schemaVersion": 1,
                    "description": "Check support in the selected retained sample population.",
                    "checks": [
                        {
                            "id": "valid-count",
                            "metric": "query.validSamples",
                            "units": "samples",
                            "max": maximum,
                            "minSamples": minimum_samples,
                            "explanation": "The selected retained population must satisfy this declared count.",
                        }
                    ],
                },
            )
            self.command(
                "--block-bounds",
                "-5",
                "-3",
                "5",
                "4",
                "--expectations",
                str(expectation),
                "--require-conclusion",
                expected=expected,
            )
        self.command("--require-conclusion", expected=2)

    def test_transect_preserves_missing_tile_gaps_once_in_order(self):
        fixture = regional_fixtures.RegionalCase()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.plan(tile_blocks=32, spacing=8, layers="none")
        self.assertEqual(0, fixture.execute())
        finding = self.command(
            "--transect", "-17", "-7", "30", "-7", source=fixture.output
        )
        rows = finding["records"]
        cells = [(r["cell"]["column"], r["cell"]["row"]) for r in rows]
        self.assertEqual(len(cells), len(set(cells)))
        self.assertEqual(sorted(cells), cells)
        self.assertTrue(any(r["status"] == "observed" for r in rows))
        self.assertTrue(any(r["status"] == "missing" for r in rows))

    def test_hand_computed_water_loss_region(self):
        fixture = comparison_fixtures.PreviewCompareTests()
        fixture.root = self.root / "comparison fixture"
        fixture.root.mkdir()
        fixture.scenario = fixture.root / "scenario.json"
        preview_fixtures.write_json(
            fixture.scenario, {"schemaVersion": 1, "seed": "9007199254740993"}
        )
        before = fixture.produce("before", comparison_fixtures.BEFORE)
        after = fixture.produce("after", comparison_fixtures.AFTER)
        code, comparison, error = fixture.compare(before, after)
        self.assertEqual(0, code, error)
        finding = self.command("--rank", "water-loss", source=comparison)
        self.assertEqual(1, len(finding["records"]))
        loss = finding["records"][0]
        self.assertEqual({"x": -1, "z": -1}, loss["sampled"])
        self.assertEqual(1, loss["sampleCount"])

    def test_probe_fixtures_retain_types_outcomes_and_unrequested_status(self):
        source = SCRIPT_ROOT / "tests/fixtures/inspection-results-v1/verification"
        observed = self.command(
            "--probe", "fluid-updates", "--at", "-1", "0", source=source
        )
        self.assertEqual("fluid-interval", observed["recordType"])
        self.assertEqual(110, observed["clock"]["endTick"])
        self.assertEqual("failed", observed["parentOutcomes"]["status"])
        self.assertEqual("synthetic-world-1", observed["worldId"])
        missing = self.command("--probe", "aquifers", "--at", "-1", "0", source=source)
        self.assertEqual("not-requested", missing["probe"]["status"])
        self.assertIsNone(missing["sampled"])
        self.assertFalse(missing["exact"])
        preview = self.command("--probe", "water-placement", "--at", "-3", "-1")
        self.assertEqual("not-requested", preview["probe"]["status"])
        self.assertIsNone(preview["sampled"])

    def test_optional_evidence_retains_exact_arguments_and_refuses_overwrite(self):
        output = self.root / "new inspection finding"
        arguments = ("--at", "-4", "-3", "--output", str(output))
        finding = self.command(*arguments)
        self.assertEqual(finding, bundle.read_json(output / "finding.json"))
        self.assertEqual(
            list(arguments), finding["query"]["arguments"][-len(arguments) :]
        )
        self.assertTrue((output / "finding.md").is_file())
        self.assertTrue((output / "coordinates.svg").is_file())
        before = (output / "finding.json").read_bytes()
        self.command(*arguments, expected=1)
        self.assertEqual(before, (output / "finding.json").read_bytes())

    def test_empty_rank_keeps_metric_support_and_missing_probe_can_be_retained(self):
        finding = self.command(
            "--rank", "height-step", "--block-bounds", "100", "100", "101", "101"
        )
        self.assertEqual([], finding["records"])
        self.assertIsNone(finding["availableMetrics"]["rank.maximumScore"]["value"])
        self.assertEqual(
            0, finding["availableMetrics"]["rank.maximumScore"]["supportSamples"]
        )
        output = self.root / "missing probe observation"
        missing = self.command(
            "--probe", "water-placement", "--at", "-3", "-1", "--output", str(output)
        )
        self.assertIsNone(missing["sampled"])
        self.assertIn(
            "| ? | ? | missing |", (output / "finding.md").read_text(encoding="utf-8")
        )

    def test_parser_errors_are_json_and_direct_result_files_are_supported(self):
        self.command("--unknown-argument", expected=1)
        source = SCRIPT_ROOT / "tests/fixtures/inspection-results-v1/parity/parity.json"
        result = self.command("--at", "-1", "0", source=source)
        self.assertEqual("model-parity", result["recordType"])
        self.assertEqual("post-generation-production-replay", result["phase"])

    def test_equal_rank_regions_have_stable_coordinate_order_across_pages(self):
        fixture = comparison_fixtures.PreviewCompareTests()
        fixture.root = self.root / "rank ties"
        fixture.root.mkdir()
        fixture.scenario = fixture.root / "scenario.json"
        preview_fixtures.write_json(
            fixture.scenario, {"schemaVersion": 1, "seed": "9007199254740993"}
        )
        wet = deepcopy(comparison_fixtures.BEFORE)
        wet.update(
            oceanMask=[0] * 5,
            waterBodyKind=[1, 0, 1, 0, 1],
            inlandWaterInterior=[1, 0, 1, 0, 1],
            inlandWaterY=[62, 0, 62, 0, 62],
            inlandWaterYValid=[1, 2, 1, 2, 1],
            mappedWaterSurfaceY=[62, 0, 62, 0, 62],
            mappedWaterSurfaceYValid=[1, 2, 1, 2, 1],
        )
        dry = deepcopy(wet)
        dry.update(
            waterBodyKind=[0] * 5,
            inlandWaterInterior=[0] * 5,
            inlandWaterY=[0] * 5,
            inlandWaterYValid=[2] * 5,
            mappedWaterSurfaceY=[0] * 5,
            mappedWaterSurfaceYValid=[2] * 5,
        )
        before = fixture.produce("wet", wet)
        after = fixture.produce("dry", dry)
        code, comparison, error = fixture.compare(before, after)
        self.assertEqual(0, code, error)
        arguments = ("--rank", "water-loss", "--limit", "1")
        page = self.command(*arguments, source=comparison)
        records = list(page["records"])
        while page["continuation"]:
            page = self.command(
                *arguments, "--continuation", page["continuation"], source=comparison
            )
            records.extend(page["records"])
        self.assertEqual([-2, 0, 2], [r["sampled"]["x"] for r in records])
        self.assertEqual([1, 1, 1], [r["score"] for r in records])


if __name__ == "__main__":
    unittest.main()
