"""Physical controller/runtime leases; JSON records contain audit details only."""

import os
import socket
import uuid

from visualtest.previews.bundle import filesystem_path
from visualtest.runtime.leases import FileLease, held
from visualtest.runtime.publication import atomic_json


def _claim(output, plan, retry_interrupted=False):
    """Retain abandoned metadata after acquiring the exclusive controller lease."""
    path = output / ".run.lock"
    lease = FileLease(output / ".controller.lock").acquire()
    owner = dict(
        schemaVersion=1,
        kind="preview-controller-owner",
        processId=os.getpid(),
        hostname=socket.gethostname(),
        token=uuid.uuid4().hex,
        planDigest=plan["planDigest"],
        lockPath=str(lease.path),
    )
    try:
        _check_workers(output)
        record = filesystem_path(path)
        if record.is_symlink():
            raise ValueError("Controller owner record must not be redirected")
        if record.exists():
            record.rename(
                filesystem_path(output / (".run.lock.stale-" + uuid.uuid4().hex))
            )
        atomic_json(path, owner)
        return path, owner, lease
    except BaseException:
        lease.close()
        raise


def _check_workers(output):
    if held(output / "runtime-data/worker.lock"):
        raise ValueError(
            "A Java batch still owns this regional preview; wait for its exit"
        )
