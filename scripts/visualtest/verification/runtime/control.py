"""Derive the single explicit aquifer toggle control."""

import json
from copy import deepcopy

PATCH_PATH = (
    "/dimensions/minecraft:overworld/generator/biome_source/generation/aquifers"
)


def derive_control(primary):
    """Invert exactly one effective preset field, preserving every other input."""
    control = deepcopy(primary)
    generation = control["preset"]["dimensions"]["minecraft:overworld"]["generator"][
        "biome_source"
    ]["generation"]
    if type(generation.get("aquifers")) is not bool:
        raise ValueError(
            "Aquifer experiment requires an explicit effective aquifer toggle"
        )
    before = generation["aquifers"]
    generation["aquifers"] = not before
    control["settings"]["generation"]["aquifers"] = not before
    control["presetBytes"] = (
        json.dumps(control["preset"], indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    patch = {"op": "replace", "path": PATCH_PATH, "before": before, "after": not before}
    control["changes"] = control["changes"] + [patch]
    return control, patch
