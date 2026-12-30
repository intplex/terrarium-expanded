"""Water placement dispatch, budgets and durable lifecycle without Minecraft."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.commands.entrypoint as cli
import visualtest.previews.bundle as bundle
import visualtest.verification.runner as verification
import visualtest.verification.runtime.policy as verification_policy
import visualtest.verification.water.identity as water_identity
from visualtest.runtime import process
from visualtest.tests.support.verification import VerificationFixture
from visualtest.tests.support.water_placement import AIR, WATER, document, install
from visualtest.tests.test_preview import write_json


class WaterCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="water verification cli ")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.arguments = [
            "verify",
            str(root / "parent preview"),
            "--block-bounds",
            "-5",
            "-3",
            "5",
            "4",
            "--output",
            str(root / "evidence"),
        ]

    def test_water_alone_selects_one_initial_observer_without_interval(self):
        with (
            patch.object(
                verification, "execute_verification", return_value=0
            ) as execute,
            patch.object(process, "gradle") as gradle,
        ):
            self.assertEqual(0, cli.main([*self.arguments, "--water-placement"]))
        self.assertEqual(["water-placement"], execute.call_args.kwargs["probes"])
        self.assertEqual(0, execute.call_args.kwargs["fluid_ticks"])
        gradle.assert_not_called()
        self.assertEqual(1, verification_policy.PROBES["water-placement"].worlds)
        self.assertEqual(0, verification_policy.PROBES["water-placement"].max_ticks)

    def test_water_combines_with_independently_requested_observers(self):
        with patch.object(
            verification, "execute_verification", return_value=0
        ) as execute:
            self.assertEqual(
                0,
                cli.main(
                    [
                        *self.arguments,
                        "--water-placement",
                        "--caves",
                        "--aquifers",
                        "--vegetation",
                        "--structures",
                        "--fluid-ticks",
                        "1",
                    ]
                ),
            )
        self.assertEqual(
            [
                "water-placement",
                "caves",
                "aquifers",
                "vegetation",
                "structures",
                "fluid-updates",
            ],
            execute.call_args.kwargs["probes"],
        )
        self.assertEqual(1, execute.call_args.kwargs["fluid_ticks"])

    def test_help_describes_installed_measurement(self):
        with (
            contextlib.redirect_stdout(io.StringIO()) as output,
            self.assertRaises(SystemExit),
        ):
            cli.main(["verify", "--help"])
        help_text = output.getvalue()
        self.assertIn("Compare mapped water bands", help_text)
        self.assertNotIn("pending", help_text)


class WaterVerificationTests(VerificationFixture):
    def test_preflight_and_analysis_dispatch_retain_one_primary_world(self):
        import visualtest.verification.water_placement as water_placement

        requests = []

        def launch(*arguments):
            requests.append(bundle.read_json(arguments[1]))
            return self.write_run(*arguments)

        def analyze(
            output,
            retained,
            probe_dir,
            evidence,
            request,
            receipt,
            result,
            *,
            prepared,
            source,
        ):
            self.assertEqual(self.prepared, prepared)
            self.assertEqual(self.source, source)
            self.assertEqual({"synthetic": True}, evidence)
            self.assertEqual(143, receipt["tick"])
            self.assertTrue((retained / "verification-observations.json").is_file())
            self.assertEqual(output / "probes/water-placement", probe_dir)
            result.update(counts={"valid": 70, "excluded": 0, "denominator": "columns"})

        with patch.object(
            water_placement, "write_analysis", side_effect=analyze
        ) as analyze_call:
            self.assertEqual(
                0,
                self.execute(
                    probes=("water-placement",),
                    registry=verification_policy.PROBES,
                    launcher=launch,
                ),
            )
        analyze_call.assert_called_once()
        self.assertEqual(1, len(requests))
        request = requests[0]
        self.assertEqual(["water-placement"], request["probes"])
        self.assertEqual(0, request["fluidTicks"])
        self.assertNotIn("fluidUpdates", request)
        self.assertNotIn("aquifers", request)
        budget = request["waterPlacement"]
        self.assertEqual(70, budget["columnCount"])
        self.assertEqual(70 * self.settings["height"], budget["voxelCount"])
        self.assertEqual(1, budget["snapshotCount"])
        self.assertEqual(16384, budget["limits"]["maxColumns"])
        self.assertEqual(1048576, budget["limits"]["maxVoxels"])
        self.assertEqual(
            budget["voxelCount"] * 192 + 70 * 2048, budget["estimatedRetainedBytes"]
        )
        index = self.index()
        self.assertEqual("complete", index["status"])
        self.assertEqual(1, index["cost"]["expectedWorldCount"])
        self.assertEqual(0, index["cost"]["tickBudget"])
        self.assertEqual(budget, index["cost"]["waterPlacement"])
        self.assertEqual(1, len(self.launched))
        self.assertEqual(1, len(index["worlds"]))
        self.assertEqual("primary", index["worlds"][0]["role"])
        for name in ("aquifers", "fluid-updates", "caves"):
            self.assertEqual({"status": "not-requested"}, index["probes"][name])
        result = bundle.read_json(self.output / "probes/water-placement/result.json")
        self.assertEqual(70, result["counts"]["valid"])

    def test_oversized_volume_rejects_before_output_or_launch(self):
        prepared = deepcopy(self.prepared)
        prepared["settings"]["height"] = 4096
        prepared["blockBounds"] = dict(
            minX=0, minZ=0, maxXExclusive=32, maxZExclusive=32
        )
        prepared["cost"]["scoredColumns"] = 1024
        with self.assertRaisesRegex(ValueError, "budget"):
            self.execute(
                probes=("water-placement",),
                registry=verification_policy.PROBES,
                prepared=prepared,
            )
        self.assertFalse(self.output.exists())
        self.assertEqual([], self.launched)

    def test_failed_capture_preserves_outcome_without_analyzer(self):
        import visualtest.verification.water_placement as water_placement

        def fail(documents):
            receipt = documents["verification-observations"]
            receipt["status"] = "failed"
            record = receipt["probes"]["water-placement"]
            record.update(status="failed", error="Missing FULL column")
            record.pop("evidence")

        with patch.object(water_placement, "write_analysis") as analyzer:
            self.assertNotEqual(
                0,
                self.execute(
                    probes=("water-placement",),
                    registry=verification_policy.PROBES,
                    mutate=fail,
                ),
            )
        analyzer.assert_not_called()
        index = self.index()
        self.assertEqual("failed", index["probes"]["water-placement"]["status"])
        result = bundle.read_json(self.output / "probes/water-placement/result.json")
        self.assertEqual("Missing FULL column", result["error"])
        self.assertEqual([], result["observations"])

    def test_real_analysis_maps_and_offline_inspection_survive_removed_runtime(self):
        def launch(*arguments):
            code, run = self.write_run(*arguments)
            captured = document(
                {(-5, 63, -3): WATER, (-5, 64, -3): WATER, (-4, 62, -3): AIR},
                bounds=self.bounds,
                min_y=self.settings["min_y"],
                max_y=self.settings["min_y"] + self.settings["height"],
            )
            evidence, _, _ = install(run, captured)
            receipt_path = run / "verification-observations.json"
            receipt = bundle.read_json(receipt_path)
            receipt["probes"]["water-placement"]["evidence"] = evidence
            write_json(receipt_path, receipt)
            return code, run

        from visualtest.maps.survey_png import _decode

        with patch.object(water_identity, "_preview_samples", return_value={}):
            self.assertEqual(
                0,
                self.execute(
                    probes=("water-placement",),
                    registry=verification_policy.PROBES,
                    launcher=launch,
                ),
            )
        result_path = self.output / "probes/water-placement/result.json"
        result = bundle.read_json(result_path)
        self.assertEqual(70, result["counts"]["measuredColumns"])
        self.assertEqual(210, result["counts"]["expectedWetCells"])
        self.assertEqual(209, result["counts"]["plainWaterCells"])
        self.assertEqual(1, result["counts"]["absentCells"])
        self.assertEqual("unresolved", result["attribution"]["status"])
        probe_dir = result_path.parent
        for name in ("agreement", "water-top-delta"):
            width, height, pixels = _decode((probe_dir / (name + ".png")).read_bytes())
            self.assertEqual((10, 7), (width, height))
            self.assertTrue(all(alpha == 255 for alpha in pixels[3::4]))
        delta = bundle.read_json(probe_dir / "water-top-delta.json")
        self.assertEqual([2, -1], delta["values"][:2])
        self.assertEqual([-2, 2], delta["symmetricRange"])
        self.assertEqual("actual minus mapped block-Y", delta["units"])
        self.assertTrue((probe_dir / "joined-columns.json.gz").is_file())
        self.assertTrue((probe_dir / "transects.json").is_file())
        self.assertEqual(
            (
                self.launched[0] / "verification/water-placement/columns.json.gz"
            ).read_bytes(),
            (probe_dir / "columns.json.gz").read_bytes(),
        )
        shutil.rmtree(self.launched[0])
        with (
            patch(
                "socket.socket",
                side_effect=AssertionError("offline query opened network"),
            ),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(
                0,
                cli.main(
                    [
                        "inspect",
                        str(self.output),
                        "--probe",
                        "water-placement",
                        "--at",
                        "-5",
                        "-3",
                    ]
                ),
            )
        answer = json.loads(output.getvalue())
        self.assertEqual("observed", answer["status"])
        self.assertEqual(2, answer["fields"]["waterTopDelta"])
        self.assertEqual(3, answer["fields"]["expectedWetCells"])
        self.assertEqual(143, answer["clock"]["tick"])
        self.assertEqual(70, len(result["observations"]))


if __name__ == "__main__":
    unittest.main()
