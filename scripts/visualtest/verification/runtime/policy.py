"""Probe registry, runtime profile checks and existing EULA validation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from visualtest.previews.bundle import filesystem_path, integer

from .paths import _safe_path

MINECRAFT_VERSION = "1.21.1"

PROBE_IDS = (
    "water-placement",
    "caves",
    "aquifers",
    "vegetation",
    "structures",
    "fluid-updates",
)


PHASE = "server-post-tick-after-full-v1"


IDENTIFIER = re.compile(r"[a-z][a-z0-9-]{0,63}\Z")


ROOT_FILES = {
    "manifest.json",
    "results.json",
    "launch-status.json",
    "launch.json",
    "scenario.json",
    "shutdown.json",
    "saved-settings.json",
    "squaremap-tool.json",
    "verification-request.json",
    "verification-observations.json",
    "data/structures.json",
}


MAX_RETAINED_BYTES = 256 * 1024 * 1024


MAX_RETAINED_FILES = 4096


@dataclass(frozen=True)
class ProbeSpec:
    id: str
    max_columns: int = 262144
    max_ticks: int = 0
    worlds: int = 1
    test_only: bool = False


PROBES: dict[str, ProbeSpec] = {
    "water-placement": ProbeSpec("water-placement", max_columns=16384),
    "caves": ProbeSpec("caves"),
    "aquifers": ProbeSpec("aquifers", max_columns=16384, worlds=2),
    "vegetation": ProbeSpec("vegetation", max_columns=16384),
    "structures": ProbeSpec("structures"),
    "fluid-updates": ProbeSpec("fluid-updates", max_columns=16384, max_ticks=1200),
}


def check_profile(project):
    properties = {}
    for line in (
        (Path(project) / "gradle.properties").read_text(encoding="utf-8").splitlines()
    ):
        key, separator, value = line.partition("=")
        if separator and not line.lstrip().startswith(("#", "!")):
            properties[key.strip()] = value.strip()
    expected = {
        "minecraft_version": MINECRAFT_VERSION,
        "fabric_loader_version": "0.18.5",
        "fabric_api_version": "0.116.9+1.21.1",
        "architectury_api_version": "13.0.8",
    }
    if properties.get("visualTests", "auto") not in ("auto", "true"):
        raise ValueError("Minecraft verification framework is disabled")
    if any(properties.get(key) != value for key, value in expected.items()):
        raise ValueError(
            "Unsupported Minecraft verification profile; run visualtest status"
        )


def select_probes(probes, *, registry=None, fluid_ticks=0):
    registry = PROBES if registry is None else registry
    if not isinstance(probes, (list, tuple)) or not probes:
        raise ValueError("verify requires at least one implemented measurement flag")
    if len(set(probes)) != len(probes):
        raise ValueError("Verification probe selection must be unique")
    selected = []
    for name in probes:
        if not isinstance(name, str) or not IDENTIFIER.fullmatch(name):
            raise ValueError("Invalid verification probe ID")
        spec = registry.get(name)
        if spec is None:
            raise ValueError(
                f"Verification probe {name!r} is not implemented; no world started"
            )
        if not isinstance(spec, ProbeSpec) or spec.id != name:
            raise ValueError("Invalid verification probe registration")
        if spec.worlds != 1 and not (name == "aquifers" and spec.worlds == 2):
            raise ValueError("Unsupported verification world count")
        selected.append(spec)
    integer(fluid_ticks, "fluid ticks", 0, 1200)
    if bool(fluid_ticks) != ("fluid-updates" in probes):
        raise ValueError(
            "Positive --fluid-ticks requires the implemented fluid-updates probe"
        )
    if fluid_ticks and fluid_ticks > registry["fluid-updates"].max_ticks:
        raise ValueError("Requested ticks exceed the probe tick budget")
    return selected


def accepted_eula(path):
    path = filesystem_path(_safe_path(path))
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("verify requires an existing accepted EULA file")
    properties = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.strip() and not line.lstrip().startswith(("#", "!")):
            key, separator, value = line.partition("=")
            if separator:
                properties[key.strip()] = value.strip()
    if properties.get("eula", "").lower() != "true":
        raise ValueError(
            "Existing EULA file must contain eula=true; acceptance is never automatic"
        )
    return path
