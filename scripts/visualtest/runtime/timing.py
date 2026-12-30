"""Elapsed and CPU measurements for overlapping preview orchestration phases."""

import html
import threading
import time
from contextlib import contextmanager
from typing import Any

from visualtest.runtime.files import read_json
from visualtest.runtime.publication import atomic_json

PHASES = (
    "planning",
    "resume",
    "staging",
    "launcher",
    "metadataIngestion",
    "cacheCleanup",
    "mapRendering",
    "viewer",
    "publication",
    "checkoutIdentity",
)
POLICY = (
    "Elapsed phases include nested work and may overlap; metadata ingestion runs alongside "
    "the launcher. Do not add phase durations. Phase CPU measures its calling thread; "
    "processCpuSeconds measures the entire Python process."
    " Total includes primary publication and cleanup; operational timing-file and report refresh I/O is excluded."
)


class Timings:
    def __init__(self, scope="python-preview"):
        self.scope = scope
        self.started, self.cpu_started = time.perf_counter(), time.process_time()
        self.phases: dict[str, dict[str, Any]] = {
            name: {"elapsedSeconds": 0.0, "threadCpuSeconds": 0.0, "count": 0}
            for name in PHASES
        }
        self.lock = threading.Lock()
        self.worker: dict[str, Any] | None = None
        self.ended: tuple[float, float] | None = None

    @contextmanager
    def phase(self, name, *, overlaps=None):
        wall, cpu = time.perf_counter(), time.thread_time()
        try:
            yield
        finally:
            elapsed, consumed = time.perf_counter() - wall, time.thread_time() - cpu
            with self.lock:
                phase = self.phases.setdefault(
                    name,
                    {
                        "elapsedSeconds": 0.0,
                        "threadCpuSeconds": 0.0,
                        "count": 0,
                    },
                )
                phase["elapsedSeconds"] += elapsed
                phase["threadCpuSeconds"] += consumed
                phase["count"] += 1
                if overlaps:
                    phase["overlaps"] = overlaps

    def snapshot(self):
        wall, cpu = self.ended or (time.perf_counter(), time.process_time())
        with self.lock:
            phases = {name: dict(value) for name, value in self.phases.items()}
        result: dict[str, Any] = {
            "scope": self.scope,
            "elapsedSeconds": wall - self.started,
            "processCpuSeconds": cpu - self.cpu_started,
            "phases": phases,
            "policy": POLICY,
        }
        if self.worker is not None:
            result["worker"] = self.worker
        return result

    def read_worker(self, output, result, filename="worker-timings.json"):
        """Read one operational aggregate after Java exits, never per task."""
        path = output / filename
        if path.exists():
            worker: dict[str, Any] = read_json(path)["timings"]
        else:
            worker = dict(result.get("timings", {"status": "unavailable"}))
            worker["publicationTiming"] = "unavailable: operational sidecar missing"
        for key in ("taskPhaseTotals", "sourceIoTimings"):
            if key in result:
                worker[key] = result[key]
        self.worker = worker

    def summary(self):
        snapshot = self.snapshot()
        return {
            "elapsedSeconds": round(snapshot["elapsedSeconds"], 3),
            "phases": {
                name: round(value["elapsedSeconds"], 3)
                for name, value in snapshot["phases"].items()
            },
            "policy": POLICY,
        }

    def write(self, output):
        self.ended = (time.perf_counter(), time.process_time())
        document = self.snapshot()
        atomic_json(output / "timings.json", document)
        return document


def timing_markup(timings):
    if not timings:
        return ""
    rows = "".join(
        f"<tr><td>{html.escape(name)}</td><td>{value['elapsedSeconds']:.3f}s</td>"
        f"<td>{value['threadCpuSeconds']:.3f}s</td></tr>"
        for name, value in timings["phases"].items()
    )
    worker = timings.get("worker", {})
    worker_tables = f"<p>Python process CPU: {timings['processCpuSeconds']:.3f}s.</p>"
    if "elapsedSeconds" in worker:
        worker_tables += f"<p>Java elapsed: {worker['elapsedSeconds']:.3f}s."
        if "processCpuSeconds" in worker:
            worker_tables += f" JVM process CPU: {worker['processCpuSeconds']:.3f}s."
        worker_tables += "</p>"
    if worker.get("publicationTiming"):
        worker_tables += f"<p>{html.escape(worker['publicationTiming'])}</p>"
    for label, phases in (
        ("Java phases", worker.get("phases", {})),
        ("Completed Java task phases", worker.get("taskPhaseTotals", {})),
    ):
        if not phases:
            continue
        worker_rows = "".join(
            f"<tr><td>{html.escape(name)}</td><td>{value['elapsedSeconds']:.3f}s</td>"
            + f"<td>{value['processCpuSeconds']:.3f}s</td></tr>"
            if "processCpuSeconds" in value
            else f"<tr><td>{html.escape(name)}</td><td>{value['elapsedSeconds']:.3f}s</td><td>unavailable</td></tr>"
            for name, value in phases.items()
        )
        worker_tables += f"<h3>{label}</h3><table><tr><th>Phase</th><th>Elapsed</th><th>JVM process CPU</th></tr>{worker_rows}</table>"
    source = worker.get("sourceIoTimings", {})
    if source.get("operations"):
        operation_rows = "".join(
            f"<tr><td>{html.escape(name)}</td><td>{value['totalSeconds']:.3f}s</td><td>{value['calls']}</td><td>{value['failures']}</td><td>{value['bytes']}</td></tr>"
            for name, value in source["operations"].items()
        )
        worker_tables += (
            "<h3>Java source operations</h3><table><tr><th>Operation</th><th>Accumulated duration</th><th>Calls</th><th>Failures</th><th>Bytes</th></tr>"
            + operation_rows
            + "</table>"
        )
        worker_tables += f"<p>{html.escape(source.get('policy', 'Concurrent operation durations overlap and are not wall time.'))}</p>"
    return (
        f"<details><summary>Phase timings: {timings['elapsedSeconds']:.3f}s elapsed</summary>"
        "<table><tr><th>Phase</th><th>Elapsed</th><th>Thread CPU</th></tr>"
        + rows
        + "</table>"
        f"<p>{html.escape(timings['policy'])}</p>"
        + worker_tables
        + f"<p>{html.escape(worker.get('policy', 'Worker phase timings unavailable.'))}</p>"
        '<p><a href="timings.json">Final Python and worker phase measurements</a></p></details>'
    )
