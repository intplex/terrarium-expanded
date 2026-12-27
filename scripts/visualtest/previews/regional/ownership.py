"""Exclusive controller locks and live Java batch ownership checks."""

from __future__ import annotations

import json
import os
import socket
import uuid

from visualtest.previews.bundle import filesystem_path, read_json
from visualtest.surveys.execution.ownership import _pid_alive


def _claim(output, plan, retry_interrupted):
    path = output / ".run.lock"
    owner = {
        "processId": os.getpid(),
        "hostname": socket.gethostname(),
        "token": uuid.uuid4().hex,
        "planDigest": plan["planDigest"],
    }
    for _ in range(3):
        try:
            with filesystem_path(path).open("x", encoding="utf-8") as stream:
                json.dump(owner, stream)
                stream.flush()
                os.fsync(stream.fileno())
            return path, owner
        except FileExistsError:
            old = read_json(path)
            if old.get(
                "hostname", socket.gethostname()
            ) != socket.gethostname() or _pid_alive(old.get("processId")):
                raise ValueError("Another regional preview executor owns .run.lock")
            if not retry_interrupted:
                raise ValueError(
                    "Stale regional owner; inspect it and use --retry-interrupted to retain and replace its lock"
                )
            try:
                path.rename(output / (".run.lock.stale-" + uuid.uuid4().hex))
            except FileNotFoundError:
                continue
    raise ValueError("Regional preview lock changed repeatedly")


def _check_workers(output):
    for path in output.glob("batches/*/owner.json"):
        owner = read_json(path)
        if _pid_alive(owner.get("processId")):
            raise ValueError(
                "A Java batch still owns this regional preview; wait for its exit"
            )
