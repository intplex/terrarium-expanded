"""Map-only orchestration/report integration with real compact retention fixtures."""

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import map_retention
import survey_plan
import survey_report
import survey_run
import test_map_retention as fixtures

write = fixtures.write


class MapSurveyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.owned_root = self.root / "build/visual-tests"
        self.owned_root.mkdir(parents=True)
        self.directory = self.root / "survey"
        bounds = {"minX": -16, "minZ": -16, "maxXExclusive": 0, "maxZExclusive": 0}
        scenario = {
            "id": "map-fixture",
            "seed": "7123456",
            "region": {"blockBounds": bounds},
            "captures": [],
            "expectations": [],
        }
        scenario_path = self.directory / "scenarios/tile-0.json"
        write(scenario_path, scenario)
        self.plan = {
            "schemaVersion": 1,
            "surveyId": "map-fixture",
            "zoom": 8,
            "mode": "full",
            "evidenceMode": "maps",
            "image": {"blocksPerPixel": 8},
            "tileBlocks": 16,
            "blockBounds": bounds,
            "tiles": [
                {
                    "id": "tile-0",
                    "scenarioPath": "scenarios/tile-0.json",
                    "scenarioSha256": survey_run._sha(scenario_path),
                    "bounds": bounds,
                    "scoredColumns": 256,
                    "gridX": 0,
                    "gridZ": 0,
                }
            ],
        }
        self.plan["planDigest"] = survey_plan.plan_document_digest(self.plan)
        write(self.directory / "plan.json", self.plan)
        self.calls, self.runs = [], []
        self.fail = False
        self.addCleanup(patch.stopall)
        patch.object(survey_run, "PROJECT_ROOT", self.root).start()
        patch.object(survey_run, "_command", side_effect=self.command).start()
        output = contextlib.redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def command(self, arguments, log, on_line=None, on_start=None):
        self.calls.append(arguments)
        if arguments[2] == "status":
            log.write_text('{"supported":true,"enabled":true}')
            return {"exitCode": 0}
        self.assertEqual("run", arguments[2])
        self.assertIn("--map-only", arguments)
        self.assertNotIn("--screenshots", arguments)
        identifier = f"run-{len(self.runs) + 1}"
        run = fixtures.MapRetentionTests.make_run(self, identifier=identifier)
        self.runs.append(run)
        manifest = json.loads((run / "manifest.json").read_text())
        manifest["region"]["zoom"] = 8
        manifest["runtime"] = {"core_only": True}
        finished = manifest.pop("finishedAt")
        launch = json.loads((run / "launch-status.json").read_text())
        (run / "launch-status.json").unlink()
        write(run / "manifest.json", manifest)
        if on_start:
            on_start(123)
        on_line(f"Visual GameTest run: {identifier}; evidence: {run}\n")
        manifest["finishedAt"] = finished
        write(run / "manifest.json", manifest)
        if self.fail:
            write(run / "results.json", {"runId": identifier, "status": "failed"})
            launch["status"] = "failed"
        write(run / "launch-status.json", launch)
        (run / "report.html").write_text("producer report")
        log.write_text("closed fixture world")
        return {"exitCode": 1 if self.fail else 0}

    def progress(self):
        return json.loads((self.directory / "progress.json").read_text())

    def test_compact_resume_discards_verified_scratch_and_reports_surface_coverage(
        self,
    ):
        self.assertEqual(0, survey_run.execute_survey(self.directory))
        record = self.progress()["tiles"]["tile-0"]
        self.assertEqual("discarded", record["scratchCleanup"]["status"])
        self.assertFalse(self.runs[0].exists())
        compact = self.directory / record["exportDirectory"]
        self.assertTrue((compact / "images/surface.png").exists())
        self.assertFalse((compact / "runtime").exists())
        summary = survey_report.build_survey_report(self.directory)
        self.assertEqual(256, summary["coverage"]["renderedColumns"])
        self.assertEqual(0, summary["coverage"]["measuredColumns"])
        self.assertEqual(
            (2, 2), (summary["overview"]["width"], summary["overview"]["height"])
        )
        text = (self.directory / "report.html").read_text(encoding="utf-8")
        self.assertIn("Rendered map coverage", text)
        self.assertIn("Compact map report", text)
        self.assertNotIn("Representative useful Minecraft views", text)
        self.assertEqual(0, survey_run.execute_survey(self.directory))
        self.assertEqual(
            1, len(self.runs), "Resume must use compact evidence after scratch removal"
        )

    def test_failed_producer_preserves_scratch_and_never_claims_rendered_coverage(self):
        self.fail = True
        self.assertEqual(1, survey_run.execute_survey(self.directory))
        self.assertTrue(self.runs[0].is_dir())
        self.assertNotIn("exportDirectory", self.progress()["tiles"]["tile-0"])
        self.assertEqual(
            0,
            survey_report.build_survey_report(self.directory)["coverage"][
                "renderedColumns"
            ],
        )

    def test_explicit_world_retention_and_diagnostic_flags_are_respected(self):
        survey_run.execute_survey(self.directory, keep_scratch=True)
        self.assertTrue(self.runs[0].is_dir())
        with self.assertRaisesRegex(ValueError, "diagnostic survey"):
            survey_run.execute_survey(self.directory, geography=True)
        with self.assertRaisesRegex(ValueError, "diagnostic survey"):
            survey_run.execute_survey(self.directory, source_provenance=True)

    def test_modified_compact_pixels_are_rejected_on_resume_and_report(self):
        survey_run.execute_survey(self.directory)
        record = self.progress()["tiles"]["tile-0"]
        image = self.directory / record["exportDirectory"] / "images/surface.png"
        image.write_bytes(image.read_bytes() + b"corrupt")
        with self.assertRaises(ValueError):
            survey_run.execute_survey(self.directory)
        summary = survey_report.build_survey_report(self.directory)
        self.assertEqual(1, summary["tileCounts"]["invalid"])
        self.assertEqual(0, summary["coverage"]["renderedColumns"])

    def test_cleanup_failure_keeps_export_success_separate(self):
        with patch.object(
            map_retention,
            "discard_map_scratch",
            side_effect=OSError("fixture locked world"),
        ):
            self.assertEqual(1, survey_run.execute_survey(self.directory))
        components = self.progress()["tiles"]["tile-0"]["components"]
        self.assertEqual("passed", components["export"]["status"])
        self.assertEqual("failed", components["scratch-cleanup"]["status"])
        self.assertTrue(self.runs[0].exists())
        summary = survey_report.build_survey_report(self.directory)
        self.assertEqual(1, summary["tileCounts"]["failed"])
        self.assertEqual(256, summary["coverage"]["renderedColumns"])
        self.assertEqual(256, summary["coverage"]["pipelinePassedRenderedColumns"])
        self.assertEqual(0, summary["coverage"]["measuredColumns"])
        self.assertEqual(1, summary["overview"]["sourceTiles"])

    def test_running_tile_is_incomplete_until_launcher_has_closed(self):
        self.fail = True
        survey_run.execute_survey(self.directory)
        record = self.progress()
        record["tiles"]["tile-0"]["state"] = "in_progress"
        write(self.directory / "progress.json", record)
        (self.runs[0] / "launch-status.json").unlink()
        summary = survey_report.build_survey_report(self.directory)
        self.assertEqual(1, summary["tileCounts"]["incomplete"])
        self.assertEqual(0, summary["tileCounts"]["invalid"])
        self.assertEqual(0, summary["coverage"]["renderedColumns"])

    def test_no_export_keeps_world_and_surface_report_still_works(self):
        self.assertEqual(0, survey_run.execute_survey(self.directory, export=False))
        self.assertTrue(self.runs[0].exists())
        self.assertNotIn("exportDirectory", self.progress()["tiles"]["tile-0"])
        summary = survey_report.build_survey_report(self.directory)
        self.assertEqual(256, summary["coverage"]["renderedColumns"])

    def test_recovered_success_can_export_but_never_claim_old_scratch_for_deletion(
        self,
    ):
        with patch.object(
            map_retention, "export_map_run", side_effect=OSError("fixture copy failed")
        ):
            self.assertEqual(1, survey_run.execute_survey(self.directory))
        self.assertEqual(
            0, survey_run.execute_survey(self.directory, retry_failed=True)
        )
        self.assertEqual(1, len(self.runs))
        self.assertTrue(self.runs[0].is_dir())
        self.assertIn("exportDirectory", self.progress()["tiles"]["tile-0"])
        self.assertEqual(
            "not_requested",
            self.progress()["tiles"]["tile-0"]["components"]["scratch-cleanup"][
                "status"
            ],
        )
