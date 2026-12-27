"""Durable atomic JSON publication shared by preview and verification lifecycles."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from visualtest.runtime.files import (
    filesystem_path,
)


def atomic_json(path: Path, document: dict) -> None:
    payload = (json.dumps(document, indent=2, allow_nan=False) + "\n").encode("utf-8")
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with filesystem_path(temporary).open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        filesystem_path(temporary).replace(filesystem_path(path))
    finally:
        filesystem_path(temporary).unlink(missing_ok=True)
