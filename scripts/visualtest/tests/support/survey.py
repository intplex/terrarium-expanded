"""Disposable survey producers and deterministic controller command fixtures."""

import contextlib
import hashlib
import io
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import visualtest.surveys.runner as runner
from visualtest.runtime import paths
from visualtest.surveys.execution import files as execution_files
from visualtest.surveys.execution import ownership
from visualtest.surveys.execution import process as execution_process


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


class SurveyFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name)
        self.directory = self.repo / "survey"
        self.directory.mkdir()
        self.calls, self.runs = [], []
        self.unsupported, self.producer_failed = False, False
        self.interrupt, self.corrupt = False, None
        self.plan = {"schemaVersion": 1, "surveyId": "fixture", "tiles": []}
        for i in range(2):
            bounds = {
                "minX": -32 + i * 16,
                "minZ": -16,
                "maxXExclusive": -16 + i * 16,
                "maxZExclusive": 0,
            }
            scenario = {
                "id": f"tile-{i}",
                "seed": "7123456",
                "region": {"blockBounds": bounds},
            }
            path = self.directory / f"scenarios/tile-{i}.json"
            write(path, scenario)
            self.plan["tiles"].append(
                {
                    "id": f"tile-{i}",
                    "scenarioPath": f"scenarios/tile-{i}.json",
                    "scenarioSha256": execution_files._sha(path),
                    "bounds": bounds,
                }
            )
        self.plan["planDigest"] = hashlib.sha256(
            json.dumps(self.plan, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        write(self.directory / "plan.json", self.plan)
        self.addCleanup(patch.stopall)
        patch.object(paths, "PROJECT_ROOT", self.repo).start()
        patch.object(execution_process, "_command", side_effect=self.command).start()
        self.stdout = contextlib.redirect_stdout(io.StringIO())
        self.stdout.__enter__()
        self.addCleanup(self.stdout.__exit__, None, None, None)

    def progress(self):
        return json.loads((self.directory / "progress.json").read_text())

    def create_run(self, scenario_path):
        identifier = f"run-{len(self.runs) + 1}"
        run = self.repo / "build/visual-tests" / identifier
        self.runs.append(run)
        scenario = json.loads(Path(scenario_path).read_text())
        run.mkdir(parents=True)
        shutil.copyfile(scenario_path, run / "scenario.json")
        status = "failed" if self.producer_failed else "passed"
        manifest = {
            "runId": identifier,
            "scenarioId": scenario["id"],
            "scenarioSha256": execution_files._sha(scenario_path),
            "requestedSeed": scenario["seed"],
            "region": {
                "interior": scenario["region"]["blockBounds"],
                "completion": {"complete": True},
            },
            "runtime": {"core_only": True},
            "finishedAt": "2026-12-12T19:00:00Z",
            "serverClosedNormally": not self.producer_failed,
            "liveSaveCompleted": not self.producer_failed,
        }
        identity = {
            name: self.plan[name] for name in runner.BACKEND_FIELDS if name in self.plan
        }
        manifest.update(identity)
        if identity:
            write(run / "launch.json", {"run_id": identifier, **identity})
        if self.corrupt:
            self.corrupt(manifest)
        write(run / "manifest.json", manifest)
        write(run / "results.json", {"runId": identifier, "status": status, **identity})
        write(
            run / "launch-status.json",
            {
                "run_id": identifier,
                "finished_at": "2026-12-12T19:00:00Z",
                "status": "failed" if self.producer_failed else "success",
                **identity,
            },
        )
        for relative in (
            "images/surface.png",
            "data/columns.json.gz",
            "runtime/earth-world/level.dat",
            "report.html",
        ):
            path = run / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
        return run

    def command(self, arguments, log, on_line=None, on_start=None):
        self.calls.append(arguments)
        operation = arguments[2]
        if operation == "status":
            text = json.dumps(
                {
                    "supported": not self.unsupported,
                    "enabled": not self.unsupported,
                    "reason": "Unsupported test backend",
                }
            )
            log.write_text(text)
            return {"exitCode": 0, "tail": text, "processId": 123}
        if operation == "run":
            self.assertNotIn("--live", arguments)
            run = self.create_run(arguments[3])
            text = f"Visual GameTest run: {run.name}; evidence: {run}\n"
            log.write_text(text)
            if on_start:
                on_start(123)
            if on_line:
                on_line(text)
            if self.interrupt:
                (run / "launch-status.json").unlink()
                raise KeyboardInterrupt
            return {
                "exitCode": 1 if self.producer_failed else 0,
                "tail": text,
                "processId": 123,
            }
        if operation == "analyze":
            run = Path(arguments[arguments.index("--run") + 1])
            name = arguments[arguments.index("--finding-id") + 1]
            write(
                run / f"reviews/{name}.json",
                {
                    "runId": run.name,
                    "analysisCompleted": True,
                    "geography": {"status": "measured"},
                },
            )
            log.write_text("Analysis retained\n")
            return {"exitCode": 0, "tail": "", "processId": 123}
        if operation == "export":
            run = Path(arguments[arguments.index("--run") + 1])
            destination = (
                self.repo / "documentation/visualtest/evidence/runs" / run.name
            )
            shutil.copytree(run, destination)
            result = json.loads((run / "results.json").read_text())
            launch = json.loads((run / "launch-status.json").read_text())
            write(
                destination / "retention.json",
                {
                    "runId": run.name,
                    "status": "complete",
                    "runStatus": result["status"],
                    "launcherStatus": launch["status"],
                },
            )
            log.write_text("Export retained\n")
            return {"exitCode": 0, "tail": "", "processId": 123}
        raise AssertionError(f"Unexpected command {arguments}")

    def operations(self):
        return [command[2] for command in self.calls]

    def select_backend(self, requested="auto", resolved="server"):
        self.plan.update(
            requestedBackend=requested, resolvedBackend=resolved, screenshots=False
        )
        self.plan.pop("planDigest")
        self.plan["planDigest"] = hashlib.sha256(
            json.dumps(self.plan, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        write(self.directory / "plan.json", self.plan)

    def unclean_attempt(self, tile_id="tile-0"):
        self.interrupt = True
        with self.assertRaises(KeyboardInterrupt):
            runner.execute_survey(self.directory, tile_ids=[tile_id])
        self.interrupt = False
        progress = self.progress()
        progress["tiles"][tile_id]["startedAt"] = "2026-12-12T17:00:00Z"
        write(self.directory / "progress.json", progress)
        run = self.runs[-1]
        write(run / "manifest.json", {"runId": run.name, "status": "incomplete"})
        write(
            run / "results.json",
            {"runId": run.name, "status": "incomplete", "phase": "setup"},
        )
        self.calls.clear()
        return run

    def recovery_checks(self, alive=False):
        patch.object(ownership, "_pid_alive", return_value=alive).start()
        patch.object(
            ownership,
            "_booted_at",
            return_value=datetime(2026, 12, 12, 18, tzinfo=timezone.utc),
        ).start()
