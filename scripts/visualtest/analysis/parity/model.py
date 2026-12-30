"""Compare exact shared model values and independently retain placed-block observations."""

from __future__ import annotations

import gzip
import json
from collections import Counter

from visualtest.previews.bundle import (
    filesystem_path,
)

from .inputs import _reference
from .schema import COLUMN_POLICIES, FIELDS, HEIGHTS, _encoded


def _nullable_delta(actual, model):
    return actual - model if type(actual) is int and type(model) is int else None


class _JsonLines:
    def __init__(self, path):
        self.raw = filesystem_path(path).open("xb")
        self.stream = gzip.GzipFile(fileobj=self.raw, mode="wb", mtime=0, filename="")
        self.count = self.decoded = 0

    def write(self, value):
        payload = (_encoded(value) + "\n").encode("utf-8")
        if len(payload) > 1024**2 or self.decoded + len(payload) > 512 * 1024**2:
            raise ValueError(
                "Parity observations exceed the 512 MiB product or 1 MiB row budget; select a smaller diagnostic footprint"
            )
        self.stream.write(payload)
        self.count += 1
        self.decoded += len(payload)

    def close(self, root, path):
        self.stream.close()
        self.raw.close()
        return {
            **_reference(root, path),
            "format": "jsonl-gzip-v1",
            "recordCount": self.count,
            "decodedBytes": self.decoded,
        }


def _compare(db, output, summary, evidence, source_meta, diagnostics, policy_supported):
    counts = dict(
        matched=0,
        missing=0,
        degraded=0,
        excluded=summary["support"]["previewSamplesOutsideFootprint"],
        mismatched=0,
    )
    fields = {
        name: dict(matched=0, mismatched=0, missing=0, inapplicable=0)
        for name in FIELDS
    }
    placement, ground, water = Counter(), Counter(), Counter()
    observations_path, mismatch_path = (
        output / "observations.jsonl.gz",
        output / "mismatches.jsonl.gz",
    )
    observations, mismatches = _JsonLines(observations_path), _JsonLines(mismatch_path)
    field_descriptions = {}
    placement_policy_supported = (
        diagnostics.get("extractionPolicyVersion") in COLUMN_POLICIES
    )
    try:
        for x, z, preview_json, source_json, placed_json in db.execute(
            "SELECT x,z,preview,source,placed FROM points ORDER BY z,x"
        ):
            preview = json.loads(preview_json)
            source = json.loads(source_json) if source_json else None
            placed = json.loads(placed_json) if placed_json else None
            details, values, differences, validity = {}, {}, {}, {}
            missing = source is None
            for name in FIELDS:
                left = preview[name]
                right = source[name] if source else {"state": "unknown", "value": None}
                unknown = (
                    "unknown" in (left["state"], right["state"]) or not policy_supported
                )
                equal = left == right
                outcome = "missing" if unknown else "matched" if equal else "mismatched"
                fields[name][outcome] += 1
                if equal and left["state"] == "inapplicable":
                    fields[name]["inapplicable"] += 1
                missing |= unknown
                if not equal and "unknown" not in (left["state"], right["state"]):
                    differences[name] = {"preview": left, "reference": right}
                for suffix, item in (("preview", left), ("reference", right)):
                    key = name + "." + suffix
                    values[key] = item["value"]
                    if item["state"] != "valid":
                        validity[key] = (
                            "unobserved"
                            if item["state"] == "unknown"
                            else item["state"]
                        )
                if name in HEIGHTS:
                    values[name + ".delta"] = _nullable_delta(
                        right["value"], left["value"]
                    )
                    if values[name + ".delta"] is None:
                        validity[name + ".delta"] = (
                            "unobserved"
                            if "unknown" in (left["state"], right["state"])
                            else "inapplicable"
                        )
            enabled, support = (
                preview["inlandWaterEnabled"],
                preview["waterDataComplete"],
            )
            degraded = enabled["value"] != 0 and (
                support["state"] != "valid"
                or support["value"] != 1
                or source is not None
                and source["waterDataComplete"] is not True
            )
            counts["missing"] += missing
            counts["degraded"] += bool(degraded)
            counts["mismatched"] += bool(differences)
            counts["matched"] += source is not None and not missing
            if differences:
                discrepancy = {
                    "x": x,
                    "z": z,
                    "fields": differences,
                    "controlled": summary["classification"] == "controlled",
                    "policySupported": policy_supported,
                }
                mismatches.write(discrepancy)
                examples = summary.setdefault("mismatchLocations", [])
                if len(examples) < 20:
                    examples.append(discrepancy)
            ground_delta = water_delta = cover = None
            if placed is None:
                placement["missing"] += 1
            else:
                placement["observed"] += 1
                actual_ground = (
                    None if placed["unknownGround"] is not False else placed["groundY"]
                )
                if policy_supported and placement_policy_supported:
                    bed = source["effectiveSolidTopY"]["value"] if source else None
                    mapped = source["mappedWaterSurfaceY"]["value"] if source else None
                    ground_delta = _nullable_delta(actual_ground, bed)
                    water_delta = _nullable_delta(placed["waterTopY"], mapped)
                if placement_policy_supported:
                    cover = _nullable_delta(placed["visibleY"], actual_ground)
                if ground_delta is None:
                    placement["unknownGroundPairs"] += 1
                else:
                    ground[ground_delta] += 1
                if water_delta is None:
                    placement["unknownOrInapplicableWaterPairs"] += 1
                    state = (
                        source["mappedWaterSurfaceY"]["state"] if source else "unknown"
                    )
                    reason = (
                        "unknownModelWaterPairs"
                        if state == "unknown"
                        else "inapplicableMappedWaterPairs"
                        if state == "inapplicable"
                        else "unknownWaterTopPairs"
                        if placed["surfaceWater"] in (None, "unresolved")
                        else "noObservedWaterTopPairs"
                    )
                    placement[reason] += 1
                else:
                    water[water_delta] += 1
                placement["treeCover"] += placed["treeCover"] is True
                placement["unknownTreeCover"] += placed["treeCover"] is None
                placement["unknownCoverPairs"] += cover is None
            values.update(
                {
                    "ground.delta": ground_delta,
                    "visibleCover.height": cover,
                    "waterTop.delta": water_delta,
                    "biomeId": placed["biomeId"] if placed else None,
                    "biomeSampleY": placed["sampleY"] if placed else None,
                }
            )
            details.update(
                missing=bool(missing),
                degraded=bool(degraded),
                mismatchedFields=list(differences),
            )
            if placed:
                details["visibleBlockId"] = placed["visibleBlockId"]
                details["surfaceWater"] = placed["surfaceWater"]
            for name in values:
                field_descriptions[name] = {
                    "units": "block-y"
                    if name.split(".")[0] in HEIGHTS
                    or name
                    in (
                        "ground.delta",
                        "visibleCover.height",
                        "waterTop.delta",
                        "biomeSampleY",
                    )
                    else "category"
                }
            observations.write(
                {
                    "x": x,
                    "z": z,
                    "worldId": summary["run"]["id"],
                    "phase": "post-generation-production-replay",
                    "clock": {
                        "tick": source_meta.get("snapshotTick"),
                        "gameTime": source_meta.get("snapshotGameTime"),
                    },
                    "recordType": "model-parity",
                    "values": values,
                    "validity": validity,
                    "details": details,
                    "evidence": [evidence],
                }
            )
    finally:
        summary["observations"] = observations.close(output, observations_path)
        summary["mismatches"] = mismatches.close(output, mismatch_path)
    summary["fields"] = field_descriptions
    summary["model"] = {**counts, "fields": fields}
    summary["placement"] = {
        "status": "partial"
        if placement["observed"] and placement["missing"]
        else "observed"
        if placement["observed"]
        else "incomplete",
        "policySupported": placement_policy_supported,
        **dict(placement),
        "groundDifferences": {str(key): value for key, value in sorted(ground.items())},
        "waterTopDifferences": {
            str(key): value for key, value in sorted(water.items())
        },
        "sign": "observed-block-minus-production-reference",
        "clocks": {
            "sourceReplayTick": source_meta.get("snapshotTick"),
            "blockSnapshotTick": diagnostics.get("snapshotTick"),
            "blockSnapshotGameTime": diagnostics.get("snapshotGameTime"),
        },
        "limitations": [
            "Cover, structures, caves and later fluid updates can change placed blocks. Placement does not affect model equality.",
            "Biome IDs are actual chunk observations at the recorded sample Y, not surface-source biome parity.",
            "Production reference replay cannot prove every original generation-time decision.",
        ],
    }
