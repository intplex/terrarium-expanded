"""Durable atomic JSON publication shared by preview and verification lifecycles."""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from visualtest.runtime.files import (
    filesystem_path,
)

_REPLACE_ATTEMPTS = 8 if os.name == "nt" else 1


def replace_file(temporary: Path, destination: Path) -> None:
    """Allow a Windows reader to close its brief file-sharing window."""
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            filesystem_path(temporary).replace(filesystem_path(destination))
            return
        except PermissionError:
            if attempt + 1 == _REPLACE_ATTEMPTS:
                raise
            time.sleep(0.005 * (attempt + 1))


def atomic_json(path: Path, document: dict) -> None:
    payload = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with filesystem_path(temporary).open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        replace_file(temporary, path)
    finally:
        filesystem_path(temporary).unlink(missing_ok=True)
