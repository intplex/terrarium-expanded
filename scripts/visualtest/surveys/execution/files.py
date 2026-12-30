"""Read and atomically update survey controller records."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _now():
    return datetime.now(timezone.utc).isoformat()


def _read(path):
    with Path(path).open(encoding="utf-8-sig") as stream:
        document = json.load(stream)
    if not isinstance(document, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return document


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _atomic(path, document):
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with temporary.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(document, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    for attempt in range(20):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def _path(directory, value):
    candidate = Path(value)
    return (
        (directory / candidate).resolve()
        if not candidate.is_absolute()
        else candidate.resolve()
    )


def _relative(directory, path):
    return os.path.relpath(path, directory).replace("\\", "/")


def _component(record, name, status, explanation, **fields):
    record.setdefault("components", {})[name] = {
        "status": status,
        "explanation": explanation,
        **fields,
    }


def _unlinked_path(path):
    """Check original spelling before resolve can conceal a Windows junction."""
    path = Path(path).absolute()
    for candidate in (path, *path.parents):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(
                "Interrupted producer recovery refuses linked/reparse paths"
            )
    return path
