"""ParityLifecycleTests."""

import contextlib
import io
import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.previews.bundle as bundle
from visualtest.tests.support.parity_case import ParityCase
from visualtest.tests.support.parity_fixture import (
    parity_fixture,
    rewrite_run,
)
from visualtest.tests.support.parity_model import (
    SCRIPT_ROOT,
    observed_column,
)
from visualtest.tests.test_preview import (
    write_json,
)


class ParityLifecycleTests(ParityCase):
    def test_repeated_offline_comparisons_preserve_lossless_observation_bytes(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        first = self.assert_pass(self.compare(pair, "parity-first"), 10)
        second = self.assert_pass(self.compare(pair, "parity-second"), 10)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(
            first["observations"]["sha256"], second["observations"]["sha256"]
        )
        self.assertEqual(first["mismatches"]["sha256"], second["mismatches"]["sha256"])

    def test_nested_output_is_rejected_before_either_parent_is_written(self):
        from visualtest.analysis.parity import run_parity

        pair = parity_fixture(self.root / "case", spacing=8)
        pins = {
            path: bundle.digest(path)
            for path in (
                pair.preview / "preview.json",
                pair.run / "manifest.json",
                pair.run / "data/source-samples.json.gz",
                pair.run / "data/columns.json.gz",
            )
        }
        for parent in (pair.preview, pair.run):
            output = parent / "forbidden-output"
            with (
                self.subTest(parent=parent),
                self.assertRaisesRegex(ValueError, "independent"),
            ):
                run_parity(pair.preview, pair.run, output)
            self.assertFalse(output.exists())
        self.assertEqual(pins, {path: bundle.digest(path) for path in pins})

    def test_failed_or_unclosed_producers_cannot_pass(self):
        for mutation in ("producer", "launcher", "active", "identity"):
            with self.subTest(mutation=mutation):
                pair = parity_fixture(self.root / mutation)
                if mutation == "producer":
                    pair.results["status"] = "failed"
                    write_json(pair.run / "results.json", pair.results)
                elif mutation == "launcher":
                    pair.launcher["status"] = "failed"
                    write_json(pair.run / "launch-status.json", pair.launcher)
                else:
                    if mutation == "active":
                        pair.manifest["reviewSession"]["state"] = "active"
                    else:
                        pair.manifest["runId"] = "wrong-run"
                    write_json(pair.run / "manifest.json", pair.manifest)
                code, record, _ = self.compare(pair, "parity-" + mutation)
                self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_corrupt_compressed_input_cannot_pass(self):
        pair = parity_fixture(self.root / "case")
        source_path = pair.run / "data/source-samples.json.gz"
        source_path.write_bytes(source_path.read_bytes()[:-8])
        pair.metadata["sourceSamplesSha256"] = bundle.digest(source_path)
        write_json(pair.run / "data/investigation-inputs.json", pair.metadata)
        code, record, _ = self.compare(pair)
        self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_duplicate_placement_coordinate_rejects_independently(self):
        pair = parity_fixture(self.root / "case")
        pair.columns["columns"].append(deepcopy(pair.columns["columns"][0]))
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(1, code, json.dumps(record, indent=2))

    def test_missing_placement_column_does_not_change_exact_model_parity(self):
        pair = parity_fixture(self.root / "case")
        pair.columns["columns"].pop(0)
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 297)

    def test_unknown_placement_values_remain_unknown(self):
        pair = parity_fixture(self.root / "case")
        pair.columns["columns"][0].update(
            groundY=None, groundBlockId=None, unknownGround=True, waterTopY=None
        )
        rewrite_run(pair)
        self.assert_pass(self.compare(pair), 297)

    def test_partial_regional_parent_keeps_pending_samples_then_resumes(self):
        import visualtest.previews.regional as regional
        from visualtest.previews.regional import identity as regional_identity
        from visualtest.tests.support.regional import complete_task

        pair = parity_fixture(self.root / "case", spacing=8)
        for row in pair.source["columns"]:
            height = 100 + row["x"] // 4 + row["z"] // 8
            row.update(
                terrainY=height,
                effectiveSolidTopY=height,
                oceanMask=False,
                waterBodyKind="NONE",
                inlandWaterInterior=False,
                inlandWaterY=None,
                mappedWaterSurfaceY=None,
            )
        pair.columns["columns"] = [
            observed_column(row) for row in pair.source["columns"]
        ]
        rewrite_run(pair)
        output = self.root / "regional"

        def runner(path):
            request = bundle.read_json(path)
            for task in request["tasks"]:
                complete_task(Path(task["request"]), "a")
            return 0

        with (
            patch.object(regional_identity, "code_identity", return_value=pair.code),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            plan = regional.plan_regional_preview(
                output,
                scenario=pair.root / "scenario.json",
                project=SCRIPT_ROOT.parents[1],
                spacing=8,
                tile_blocks=16,
                layers="none",
            )
            native_columns = plan["grid"]["width"] * plan["grid"]["height"]
            self.assertEqual(len(pair.source["columns"]), native_columns)
            self.assertEqual(
                0,
                regional.execute_regional_preview(
                    output, project=SCRIPT_ROOT.parents[1], runner=runner
                ),
            )
            pair.preview = output
            code, record, _ = self.compare(pair, "partial-regional-parity")
            self.assertEqual(2, code)
            self.assertGreater(record["model"]["missing"], 0)
            self.assertEqual(
                native_columns, record["model"]["matched"] + record["model"]["missing"]
            )
            self.assertEqual(0, record["model"]["mismatched"])
            self.assertEqual(
                0,
                regional.execute_regional_preview(
                    output,
                    project=SCRIPT_ROOT.parents[1],
                    runner=runner,
                    max_tiles=20,
                ),
            )
        code, record, _ = self.compare(pair, "complete-regional-parity")
        # The regional helper deliberately has no production/resource identity.
        self.assertEqual(2, code)
        self.assertEqual(native_columns, record["model"]["matched"])
        self.assertEqual(0, record["model"]["missing"])
        self.assertEqual(0, record["model"]["mismatched"])

    def test_compact_map_bundle_rejects_missing_diagnostic_dependencies(self):
        pair = parity_fixture(self.root / "case")
        (pair.run / "data/source-samples.json.gz").unlink()
        (pair.run / "data/columns.json.gz").unlink()
        pair.manifest["evidenceMode"] = "maps"
        write_json(pair.run / "manifest.json", pair.manifest)
        code, record, _ = self.compare(pair)
        self.assertEqual(1, code, json.dumps(record, indent=2))
        self.assertRegex(
            json.dumps(record).lower(), "compact|source-samples|diagnostic"
        )

    def test_report_queries_actual_generated_observations(self):
        from visualtest.analysis.results import load_result_source

        pair = parity_fixture(self.root / "case", spacing=8)
        _, _, output = self.compare(pair)
        source = load_result_source(output)
        self.assertEqual("parity", source.phase)
        selected = source.cell(4, 4)  # Global block (-16,-16), retained at spacing 8.
        self.assertEqual({"x": -16, "z": -16}, selected["sampled"])
        self.assertEqual("model-parity", selected["recordType"])
        self.assertEqual(0, selected["fields"]["effectiveSolidTopY.delta"])
        self.assertIsNone(source.cell(3, 4)["sampled"])

    def test_cli_is_offline_and_handles_paths_with_spaces(self):
        pair = parity_fixture(self.root / "case with spaces", spacing=8)
        output = self.root / "parity CLI output"
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_ROOT / "cli.py"),
                "parity",
                str(pair.preview),
                "--run",
                str(pair.run),
                "--output",
                str(output),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertEqual(0, bundle.read_json(output / "parity.json")["exitCode"])
        self.assertFalse((output / "runtime").exists())
        self.assertFalse((output / "world").exists())


if __name__ == "__main__":
    unittest.main()
