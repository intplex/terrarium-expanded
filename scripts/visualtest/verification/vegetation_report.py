"""Bounded placed-vegetation evidence, derived maps and exact coordinate records."""

from __future__ import annotations

import json
import shutil
from copy import deepcopy

from visualtest.previews.bundle import digest, filesystem_path
from visualtest.verification.vegetation.metrics import summarize
from visualtest.verification.vegetation.policy import (
    CATEGORIES,
    MAX_RESULT_BYTES,
    PHASE,
    POLICY_VERSION,
)
from visualtest.verification.vegetation.presentation import _reference, write_maps
from visualtest.verification.vegetation.reader import load_evidence


def write_analysis(output, retained, probe_dir, evidence, request, receipt, result):
    """Pin raw rows, recompute counts, derive maps and publish inspect records."""
    document, source = load_evidence(retained, evidence, request, receipt)
    target = probe_dir / "columns.json.gz"
    with (
        filesystem_path(target).open("xb") as stream,
        filesystem_path(source).open("rb") as original,
    ):
        shutil.copyfileobj(original, stream)
    if digest(target) != evidence["columns"]["sha256"]:
        raise ValueError("Vegetation columns changed during publication")
    columns_link = _reference(output, target)
    summary = summarize(document)
    links = write_maps(output, probe_dir, document, summary, target)
    fields = dict(
        groundY=dict(units="block-Y"),
        visibleY=dict(units="block-Y"),
        biomeId=dict(units="registry-ID"),
        highestPlantCategory=dict(units="classification"),
        highestPlantY=dict(units="block-Y"),
        highestPlantBlockId=dict(units="registry-ID"),
        canopyHeight=dict(units="blocks"),
        waterloggedPlantVoxels=dict(units="block-cells"),
        **{
            name.replace("-", "") + "Voxels": dict(units="block-cells")
            for name in CATEGORIES
        },
    )
    observations = []
    for row in document["columns"]:
        values = {
            name: row[name]
            for name in (
                "groundY",
                "visibleY",
                "biomeId",
                "highestPlantCategory",
                "highestPlantY",
                "highestPlantBlockId",
                "canopyHeight",
            )
        }
        values["waterloggedPlantVoxels"] = row["waterloggedVoxels"]
        values.update(
            {
                name.replace("-", "") + "Voxels": (
                    None
                    if row["categories"] is None
                    else row["categories"][name]["voxelCount"]
                )
                for name in CATEGORIES
            }
        )
        observations.append(
            dict(
                x=row["x"],
                z=row["z"],
                recordType="vegetation-observation",
                worldId=result["worldId"],
                phase=PHASE,
                clock=deepcopy(result["clock"]),
                values=values,
                evidence=[columns_link],
                details=dict(
                    groundBlockId=row["groundBlockId"],
                    visibleBlockId=row["visibleBlockId"],
                    sampleY=row["sampleY"],
                    unknownGround=row["unknownGround"],
                    unmatchedCover=row["unmatchedCover"],
                    categories=(
                        None
                        if row["categories"] is None
                        else {
                            name: value
                            for name, value in row["categories"].items()
                            if value["voxelCount"]
                        }
                    ),
                ),
            )
        )
    result.update(
        status="complete",
        policyVersion=POLICY_VERSION,
        classificationPolicy=deepcopy(document["policy"]),
        **summary,
        fields=fields,
        observations=observations,
        columns=columns_link,
        maps=[
            _reference(output, probe_dir / name)
            for name in (
                "cover.png",
                "canopy-height.png",
                "map-legend.json",
                "report.html",
            )
        ],
        evidence=result["evidence"] + links,
        interpretation="Above-ground placed cover only. Categories may overlap; category voxel totals must not be summed as unique plants. Individual trees and log origin are not inferred.",
    )
    # The common offline result reader caps probe JSON at 32 MiB. Check the
    # exact pretty-printed representation used by atomic_json before publishing
    # a complete result, without materializing another potentially large copy.
    size = 1
    for part in json.JSONEncoder(indent=2, allow_nan=False).iterencode(result):
        size += len(part.encode("utf-8"))
        if size > MAX_RESULT_BYTES:
            raise ValueError(
                "Vegetation derived result exceeds the 32 MiB coordinate-reader budget; select smaller --block-bounds"
            )
