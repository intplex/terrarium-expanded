"""Hold a real lease in a child for concurrency and crash tests."""

import contextlib
import subprocess
import sys

_CHILD = """import sys
from pathlib import Path
from visualtest.runtime.leases import FileLease
with FileLease(Path(sys.argv[1])):
    print('locked', flush=True)
    sys.stdin.buffer.read(1)
"""


@contextlib.contextmanager
def child_lease(path):
    process = subprocess.Popen(
        [sys.executable, "-c", _CHILD, str(path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert process.stdout is not None
        if process.stdout.readline().strip() != b"locked":
            _, error = process.communicate(timeout=10)
            raise AssertionError(error.decode("utf-8", errors="replace"))
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
        process.communicate(timeout=10)
