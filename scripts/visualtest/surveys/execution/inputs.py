"""Validate survey planning inputs and immutable attempt options."""

from __future__ import annotations

import hashlib
import json

from visualtest.runtime.backends import (
    BACKEND_FIELDS,
    backend_identity,
    resolve_backend,
)

from . import environment
from .files import _path, _read, _sha


def _load_plan(directory):
    plan = _read(directory / "plan.json")
    if type(plan.get("schemaVersion")) is not int or plan["schemaVersion"] != 1:
        raise ValueError("Survey plan requires schemaVersion 1")
    copy = {key: value for key, value in plan.items() if key != "planDigest"}
    digest = hashlib.sha256(
        json.dumps(copy, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if plan.get("planDigest") != digest:
        raise ValueError(
            "Survey plan digest differs; create a new plan rather than modifying a resumed survey"
        )
    identity = backend_identity(plan)
    if any(name in plan for name in BACKEND_FIELDS) and identity[
        "resolvedBackend"
    ] != resolve_backend(
        identity["requestedBackend"], screenshots=plan.get("screenshots", False)
    ):
        raise ValueError("Survey operations differ from the pinned backend")
    tiles = plan.get("tiles")
    if not isinstance(tiles, list) or not 1 <= len(tiles) <= 4096:
        raise ValueError("Survey plan needs 1..4096 bounded tiles")
    ids = set()
    for tile in tiles:
        identifier = tile.get("id")
        if (
            not isinstance(identifier, str)
            or not environment.ID.fullmatch(identifier)
            or identifier in ids
        ):
            raise ValueError("Survey tile IDs must be unique safe identifiers")
        ids.add(identifier)
        path = _path(directory, tile["scenarioPath"])
        if (
            not path.is_relative_to(directory)
            or path.is_symlink()
            or not path.is_file()
        ):
            raise ValueError(
                f"Scenario for {identifier} escaped the survey directory or is missing"
            )
        if _sha(path) != tile["scenarioSha256"]:
            raise ValueError(
                f"Scenario bytes changed for {identifier}; survey execution stopped"
            )
        if _read(path).get("region", {}).get("blockBounds") != tile["bounds"]:
            raise ValueError(f"Planned and scenario bounds differ for {identifier}")
    return plan


def _attempt_options(previous, geography, source_provenance, export):
    """A retry completes the original requested work, including postprocessing."""
    options = {
        "geography": bool(geography),
        "sourceProvenance": bool(source_provenance),
        "export": bool(export),
    }
    if previous is None:
        return options
    retained = previous.get("options", {})
    if not isinstance(retained, dict):
        raise ValueError("Recorded tile options must be an object")
    for name in options:
        if name in retained:
            if type(retained[name]) is not bool:
                raise ValueError(f"Recorded tile option {name} must be true or false")
            options[name] = retained[name]
    # Older progress records did not retain options. Preserve requests that can
    # still be recovered from their component outcomes rather than clearing a
    # failed analysis/export because the retry used the CLI's defaults.
    if not retained:
        components = previous.get("components", {})
        for name, component in (("geography", "analysis"), ("export", "export")):
            status = components.get(component, {}).get("status")
            if status in ("passed", "failed", "unavailable"):
                options[name] = True
            elif status == "not_requested":
                options[name] = False
    return options
