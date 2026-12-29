"""Bounded receipt polling and throttled progress, separate from map publication."""

import sys
import threading
import time
from collections import deque

from visualtest.runtime.files import read_json
from visualtest.runtime.publication import atomic_json


class ReceiptCollector:
    def __init__(self, tasks, accept, output, plan, state, verified, window=32):
        self.pending = deque(tasks)
        self.accept, self.output, self.plan = accept, output, plan
        self.state, self.verified, self.window = state, verified, window
        self.errors, self.failed = [], set()
        self.stop, self.thread = threading.Event(), None
        self.last_progress, self.receipt_checks = 0.0, 0
        self.progress_write_failures = self.metadata_read_retries = 0
        self.last_progress_error = self.last_metadata_error = None
        self._warnings = {}

    def _warning(self, kind, error):
        message = str(error)[:512]
        now = time.monotonic()
        previous = self._warnings.get(kind)
        if previous is None or message != previous[0] or now - previous[1] >= 30:
            print(f"visualtest: {kind}: {message}", file=sys.stderr, flush=True)
            self._warnings[kind] = (message, now)
        return message

    def statistics(self):
        return dict(
            progressWriteFailures=self.progress_write_failures,
            lastProgressWriteError=self.last_progress_error,
            metadataReadRetries=self.metadata_read_retries,
            lastMetadataReadError=self.last_metadata_error,
        )

    def progress(self, force=False, *, status="running", closed=False):
        now = time.monotonic()
        if not force and now - self.last_progress < 1:
            return
        self.last_progress = now
        try:
            atomic_json(
                self.output / "progress.json",
                dict(
                    schemaVersion=1,
                    kind="regional-preview-progress",
                    id=self.plan["id"],
                    status=status,
                    plannedTiles=len(self.plan["tiles"]),
                    completeTiles=len(self.verified),
                    completedSamples=self.state.completed_samples,
                    validSamples=self.state.valid_samples,
                    pendingBatchTiles=0 if closed else len(self.pending),
                    operational=self.statistics(),
                ),
            )
        except OSError as error:
            self.progress_write_failures = min(
                self.progress_write_failures + 1, (1 << 63) - 1
            )
            self.last_progress_error = self._warning(
                "progress publication failed; receipt collection continues", error
            )

    def poll(self, final=False, *, drain=False):
        # Bound live probes to the producer's ordered work frontier. At exit,
        # visit all still-pending paths exactly once to recover completed work.
        count = (
            len(self.pending) if final or drain else min(len(self.pending), self.window)
        )
        waiting = []
        for _ in range(count):
            tile_id, path = self.pending.popleft()
            receipt = path.parent / "worker-result.json"
            self.receipt_checks += 1
            try:
                if not receipt.exists():
                    waiting.append((tile_id, path))
                    continue
                result = read_json(receipt)
                status = result.get("status")
                if status == "complete":
                    self.accept(tile_id, path, result)
                elif status == "failed":
                    self.failed.add(tile_id)
                else:
                    waiting.append((tile_id, path))
            except OSError as error:
                self.last_metadata_error = self._warning(
                    "receipt metadata temporarily unreadable", error
                )
                if final:
                    self.errors.append(error)
                    self.failed.add(tile_id)
                else:
                    self.metadata_read_retries = min(
                        self.metadata_read_retries + 1, (1 << 63) - 1
                    )
                    waiting.append((tile_id, path))
            except Exception as error:
                self.errors.append(error)
                self.failed.add(tile_id)
                self._warning("receipt metadata error", error)
        self.pending.extendleft(reversed(waiting))
        self.progress(force=final)

    def start(self):
        def watch():
            while not self.stop.wait(0.25):
                try:
                    self.poll()
                except Exception as error:
                    self.errors.append(error)
                    self._warning("receipt collection stopped unexpectedly", error)
                    return

        self.thread = threading.Thread(
            target=watch, name="preview-receipt-collector", daemon=True
        )
        self.thread.start()

    def finish(self, *, worker_finished=True):
        self.stop.set()
        if self.thread is not None:
            self.thread.join()
        self.poll(final=worker_finished, drain=True)
