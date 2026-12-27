"""Contained, hash-verified file access and strict bounded JSON decoding."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path, PurePosixPath
from typing import Any

SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def filesystem_path(path: Path | str) -> Path:
    """Use Windows extended paths for I/O without changing bundle references.

    Keep logical Paths in records and containment checks. Add this prefix only
    at filesystem calls so long Java-produced paths also work when Windows has
    not enabled legacy MAX_PATH opt-out for the Python process.
    """
    path = Path(path)
    if os.name != "nt":
        return path
    value = os.path.abspath(path)
    if value.startswith("\\\\?\\"):
        return Path(value)
    if value.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + value[2:])
    return Path("\\\\?\\" + value)


def _logical_path(path: Path) -> Path:
    value = str(path)
    if os.name == "nt":
        if value.startswith("\\\\?\\UNC\\"):
            value = "\\\\" + value[8:]
        elif value.startswith("\\\\?\\"):
            value = value[4:]
    return Path(value)


def _resolved_path(path: Path, *, strict=True) -> Path:
    return _logical_path(filesystem_path(path).resolve(strict=strict))


def _reject_constant(value):
    raise ValueError(f"Nonfinite JSON number: {value}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _finite_tree(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Preview JSON contains a nonfinite number")
    if isinstance(value, dict):
        for child in value.values():
            _finite_tree(child)
    elif isinstance(value, list):
        for child in value:
            _finite_tree(child)


def read_json(path: Path, max_bytes: int = 4 * 1024 * 1024) -> dict[str, Any]:
    file_path = filesystem_path(path)
    if file_path.stat().st_size > max_bytes:
        raise ValueError(f"Preview JSON exceeds {max_bytes} bytes: {path}")
    value = json.loads(
        file_path.read_text(encoding="utf-8-sig"),
        parse_constant=_reject_constant,
        object_pairs_hook=_unique_object,
    )
    if not isinstance(value, dict):
        raise ValueError(f"Preview entry point must be an object: {path}")
    _finite_tree(value)
    return value


def entry(document: dict[str, Any], kind: str) -> None:
    if (
        type(document.get("schemaVersion")) is not int
        or document["schemaVersion"] != 1
        or document.get("kind") != kind
        or not isinstance(document.get("id"), str)
        or not document["id"]
        or len(document["id"]) > 128
    ):
        raise ValueError(f"Expected version 1 {kind} with a stable id")


def integer(value, label: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{label} must be an integer in {minimum}..{maximum}")
    return value


def bundle_path(root: Path, relative: object) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("Bundle paths must be nonempty relative POSIX paths")
    pure = PurePosixPath(relative)
    if pure.is_absolute() or any(part in (".", "..") for part in relative.split("/")):
        raise ValueError(f"Unsafe bundle path: {relative}")
    if ":" in relative or "//" in relative:
        raise ValueError(f"Unsafe bundle path: {relative}")
    base = _resolved_path(root)
    path = root.joinpath(*pure.parts)
    # Reject redirected components, including links which still point inside.
    current = root
    for part in pure.parts:
        current = current / part
        if filesystem_path(current).is_symlink():
            raise ValueError(f"Redirected bundle path: {relative}")
    resolved = _resolved_path(path)
    if not resolved.is_relative_to(base) or not filesystem_path(resolved).is_file():
        raise ValueError(f"Bundle path is not a regular contained file: {relative}")
    return resolved


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with filesystem_path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            result.update(chunk)
    return result.hexdigest()


def verify_reference(root: Path, reference: object) -> Path:
    if not isinstance(reference, dict) or not SHA256.fullmatch(
        str(reference.get("sha256", ""))
    ):
        raise ValueError("File reference requires a lowercase SHA-256")
    path = bundle_path(root, reference.get("path"))
    if digest(path) != reference["sha256"]:
        raise ValueError(f"SHA-256 mismatch: {reference['path']}")
    return path
