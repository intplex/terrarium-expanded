"""Opt-in vegetation dispatch, durable publication and offline coordinate lookup."""

import contextlib
import io
import json
import shutil
import unittest
from copy import deepcopy
from unittest.mock import patch

import visualtest.commands.entrypoint as cli
import visualtest.previews.bundle as bundle
import visualtest.verification.runner as verification
import visualtest.verification.runtime.policy as verification_runtime_policy
from visualtest.analysis.results import load_result_source
from visualtest.tests.support.verification import VerificationFixture
from visualtest.tests.test_preview import write_json
from visualtest.tests.test_vegetation import encoded_fixture, fixture


class VegetationVerificationTests(VerificationFixture):
    def producer(
        self, *arguments, mutate_columns=None, mutate_evidence=None, mutate_receipt=None
    ):
        code, run = self.write_run(*arguments)
        request = bundle.read_json(arguments[1])
        document = fixture(
            self.bounds,
            self.settings["min_y"],
            self.settings["min_y"] + self.settings["height"],
        )
        if mutate_columns:
            mutate_columns(document)
        reference = encoded_fixture(
            run / "verification/vegetation/columns.json.gz", document
        )
        evidence = {
            key: value
            for key, value in document.items()
            if key not in ("kind", "columns")
        }
        evidence.update(kind="vegetation-evidence", columns=reference)
        if mutate_evidence:
            mutate_evidence(evidence)
        receipt_path = run / "verification-observations.json"
        receipt = bundle.read_json(receipt_path)
        receipt["probes"]["vegetation"]["evidence"] = evidence
        if mutate_receipt:
            mutate_receipt(receipt)
        write_json(receipt_path, receipt)
        self.assertEqual(request["vegetation"]["columnCount"], 70)
        return code, run

    def execute_vegetation(self, **options):
        return self.execute(
            probes=("vegetation",),
            registry=verification_runtime_policy.PROBES,
            launcher=options.pop("launcher", self.producer),
            **options,
        )

    def test_single_world_no_ticks_maps_counts_and_inspection_preserve_overlap(self):
        preset_bytes = self.prepared["presetBytes"]
        self.assertEqual(0, self.execute_vegetation())
        index = self.index()
        self.assertEqual("complete", index["status"])
        self.assertEqual(1, len(self.launched))
        self.assertEqual(0, index["cost"]["tickBudget"])
        self.assertEqual(
            preset_bytes, (self.output / "inputs/resolved-preset.json").read_bytes()
        )
        request = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertEqual(["vegetation"], request["probes"])
        self.assertEqual(0, request["fluidTicks"])
        self.assertNotIn("testOnly", request)
        result = bundle.read_json(
            self.output / index["probes"]["vegetation"]["result"]["path"]
        )
        self.assertEqual(1 / 69, result["counts"]["leafCover"])
        self.assertEqual(69, result["counts"]["leafCoverDenominator"])
        self.assertEqual(70, len(result["observations"]))
        self.assertEqual(
            "minecraft:snow", result["observations"][0]["details"]["visibleBlockId"]
        )
        for name in (
            "columns.json.gz",
            "result.json",
            "cover.png",
            "canopy-height.png",
            "map-legend.json",
            "report.html",
        ):
            self.assertTrue((self.output / "probes/vegetation" / name).is_file())
        original = self.launched[0] / "verification/vegetation/columns.json.gz"
        published = self.output / "probes/vegetation/columns.json.gz"
        self.assertEqual(original.read_bytes(), published.read_bytes())
        shutil.rmtree(self.launched[0])
        source = load_result_source(self.output, probe="vegetation")
        row = source.cell(0, 0)
        self.assertEqual("observed", row["status"])
        self.assertEqual(6, row["fields"]["canopyHeight"])
        self.assertEqual(
            {"leaves", "flowers", "woody"}, set(row["details"]["categories"])
        )
        unknown = source.cell(3, 0)
        self.assertTrue(unknown["details"]["unknownGround"])
        self.assertIsNone(unknown["fields"]["leavesVoxels"])
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(
                0,
                cli.main(
                    [
                        "inspect",
                        str(self.output),
                        "--probe",
                        "vegetation",
                        "--at",
                        "-5",
                        "-3",
                    ]
                ),
            )
        answer = json.loads(output.getvalue())
        self.assertEqual(
            "minecraft:oak_leaves", answer["fields"]["highestPlantBlockId"]
        )
        self.assertEqual(143, answer["clock"]["tick"])

    def test_without_flag_request_accumulator_output_and_probe_files_are_absent(self):
        self.assertEqual(0, self.execute())
        request = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertNotIn("vegetation", request)
        self.assertEqual(
            {"status": "not-requested"}, self.index()["probes"]["vegetation"]
        )
        self.assertFalse((self.output / "probes/vegetation").exists())
        self.assertFalse((self.launched[0] / "verification/vegetation").exists())

    def test_oversized_scan_rejects_before_world_or_output(self):
        prepared = deepcopy(self.prepared)
        prepared["blockBounds"] = dict(
            minX=0, minZ=0, maxXExclusive=128, maxZExclusive=128
        )
        prepared["cost"]["scoredColumns"] = 128 * 128
        with self.assertRaisesRegex(ValueError, "budget|smaller"):
            self.execute_vegetation(prepared=prepared)
        self.assertFalse(self.output.exists())
        self.assertEqual([], self.launched)

    def test_missing_full_chunk_fails_instead_of_publishing_measurement(self):
        self.assertEqual(
            1,
            self.execute_vegetation(
                launcher=lambda *args: self.producer(
                    *args,
                    mutate_receipt=lambda r: r["footprint"]["chunks"][0].update(
                        complete=False
                    ),
                )
            ),
        )
        self.assertEqual("failed", self.index()["status"])
        self.assertEqual("failed", self.index()["probes"]["vegetation"]["status"])
        failed = bundle.read_json(self.output / "probes/vegetation/result.json")
        self.assertEqual("failed", failed["status"])
        self.assertEqual([], failed["observations"])
        self.assertFalse((self.output / "probes/vegetation/columns.json.gz").exists())

    def test_corrupt_columns_fail_durably_with_original_evidence_retained(self):
        self.assertEqual(
            1,
            self.execute_vegetation(
                launcher=lambda *args: self.producer(
                    *args, mutate_columns=lambda d: d["columns"].pop()
                )
            ),
        )
        self.assertEqual("failed", self.index()["status"])
        self.assertTrue(
            any("missing scored columns" in error for error in self.index()["failures"])
        )
        self.assertTrue(
            (self.launched[0] / "verification/vegetation/columns.json.gz").is_file()
        )

    def test_capture_clock_and_policy_must_match_encoded_header(self):
        self.assertEqual(
            1,
            self.execute_vegetation(
                launcher=lambda *args: self.producer(
                    *args, mutate_evidence=lambda e: e.update(tick=144)
                )
            ),
        )
        self.assertTrue(
            any("common snapshot" in error for error in self.index()["failures"])
        )

    def test_cli_scopes_vegetation_to_verify_and_keeps_server_read_only(self):
        arguments = [
            "verify",
            str(self.source),
            "--block-bounds",
            "-5",
            "-3",
            "5",
            "4",
            "--output",
            str(self.output),
            "--vegetation",
        ]
        with patch.object(
            verification, "execute_verification", return_value=0
        ) as execute:
            self.assertEqual(0, cli.main(arguments))
        self.assertEqual(["vegetation"], execute.call_args.kwargs["probes"])
        self.assertEqual(0, execute.call_args.kwargs["fluid_ticks"])
        with (
            contextlib.redirect_stdout(io.StringIO()) as output,
            self.assertRaises(SystemExit),
        ):
            cli.main(["verify", "--help"])
        self.assertIn("placed plant categories", output.getvalue())
        self.assertNotIn("vegetation measurement (pending", output.getvalue())


if __name__ == "__main__":
    unittest.main()
