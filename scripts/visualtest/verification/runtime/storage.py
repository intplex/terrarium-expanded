"""Verified storage operations for verification."""

from __future__ import annotations

import shutil

from visualtest.maps.map_retention import _no_links
from visualtest.previews.bundle import digest, filesystem_path
from visualtest.runtime.publication import atomic_json

from .paths import _files, _reference, _safe_path
from .policy import MAX_RETAINED_BYTES, MAX_RETAINED_FILES, ROOT_FILES


def _stage_inputs(inputs, prepared, request):
    filesystem_path(inputs).mkdir()
    atomic_json(inputs / "scenario.json", prepared["scenario"])
    filesystem_path(inputs / "resolved-preset.json").write_bytes(
        prepared["presetBytes"]
    )
    # The dedicated runner has its own source cache policy. Retain original
    # configuration without duplicating mutable later cache copies.
    retained = prepared.get("retainedInputs", []) + [
        item
        for item in prepared.get("runtimeInputs", [])
        if item["path"].startswith("config/")
    ]
    total = 0
    for item in retained:
        target = inputs / item["path"]
        if not target.resolve().is_relative_to(inputs.resolve()):
            raise ValueError("Staged verification input escapes its output")
        source = _safe_path(item["source"])
        total += filesystem_path(source).stat().st_size
        if total > 64 * 1024 * 1024 or len(retained) > MAX_RETAINED_FILES:
            raise ValueError(
                "Retained verification inputs exceed their byte/file budget"
            )
        filesystem_path(target.parent).mkdir(parents=True, exist_ok=True)
        if filesystem_path(target).exists():
            raise ValueError("Duplicate staged verification input destination")
        shutil.copyfile(filesystem_path(source), filesystem_path(target))
        if digest(target) != item["sha256"]:
            raise ValueError("Required input bytes changed while staging")
    atomic_json(inputs / "verification-request.json", request)
    atomic_json(
        inputs / "derivation.json",
        {
            key: value
            for key, value in prepared.items()
            if key
            in ("parent", "changes", "inputHashes", "sourceIdentity", "previewCoverage")
        },
    )
    return [_reference(inputs.parent, path) for path in _files(inputs)]


def _retain(run, destination, output):
    """Copy only bounded durable evidence; keep original producer bytes intact."""
    run = _no_links(run)
    inventory = []
    total = 0
    candidates = [run / name for name in sorted(ROOT_FILES) if (run / name).is_file()]
    for name in ("configuration", "images", "logs", "verification"):
        if (run / name).exists():
            candidates.extend(_files(run / name))
    for path in candidates:
        _safe_path(path)
        relative = path.relative_to(run)
        if relative.as_posix() not in ROOT_FILES and relative.parts[0] not in (
            "configuration",
            "images",
            "logs",
            "verification",
        ):
            continue
        total += filesystem_path(path).stat().st_size
        if total > MAX_RETAINED_BYTES or len(inventory) >= MAX_RETAINED_FILES:
            raise ValueError(
                "Verification evidence exceeds the declared retention budget"
            )
        target = destination / relative
        filesystem_path(target.parent).mkdir(parents=True, exist_ok=True)
        before = digest(path)
        shutil.copyfile(filesystem_path(path), filesystem_path(target))
        if digest(path) != before or digest(target) != before:
            raise ValueError(f"Producer evidence changed during retention: {relative}")
        inventory.append(_reference(output, target))
    return inventory
