"""Opt-in measurements of retained terrain; no downloads or block changes.

Thresholds select investigation leads, not universally invalid terrain. Shoreline
classification requires a versioned land reference and explicit complete coverage."""

from visualtest.analysis.geographic.model import (
    LIMITS,
    MAX_COLUMNS,
    _known_ground,
    _number,
    _profile,
)
from visualtest.analysis.geographic.shoreline import _shore_classes
from visualtest.analysis.geographic.terrain import (
    _step_analysis,
    _structure_mask,
    _transect,
)


def analyze_geography(
    bundle, *, shoreline=None, shoreline_buffer_meters=1000.0, min_step=4, min_run=32
):
    """Return bounded measurements. Null metrics explicitly mean unavailable."""
    if (
        not isinstance(min_step, int)
        or isinstance(min_step, bool)
        or min_step < 1
        or not isinstance(min_run, int)
        or isinstance(min_run, bool)
        or min_run < 1
    ):
        raise ValueError("Geography min_step and min_run must be positive integers")
    if not _number(shoreline_buffer_meters) or shoreline_buffer_meters < 0:
        raise ValueError("Shoreline buffer must be finite and nonnegative")
    cols = bundle["columns"]
    if (
        not cols
        or len(cols) > MAX_COLUMNS
        or len(cols) != bundle["width"] * bundle["depth"]
        or not 1 <= bundle["width"] <= 512
        or not 1 <= bundle["depth"] <= 512
    ):
        raise ValueError(
            "Geography requires a complete bounded region of at most 512x512 columns"
        )
    if (
        bundle["bounds"]["maxXExclusive"] - bundle["bounds"]["minX"] != bundle["width"]
        or bundle["bounds"]["maxZExclusive"] - bundle["bounds"]["minZ"]
        != bundle["depth"]
    ):
        raise ValueError("Geography bounds do not match column dimensions")
    for i, column in enumerate(cols):
        if (column["x"], column["z"]) != (
            bundle["bounds"]["minX"] + i % bundle["width"],
            bundle["bounds"]["minZ"] + i // bundle["width"],
        ):
            raise ValueError(
                "Geography columns do not match the north-up coordinate sequence"
            )
    if bundle.get("sources") is not None and len(bundle["sources"]) != len(cols):
        raise ValueError("Geography source references must cover every scored column")
    mask, structure = _structure_mask(bundle)
    histogram, leads, measured, hits = _step_analysis(bundle, mask, min_step, min_run)
    sea, sources = _profile(bundle).get("seaLevel"), bundle.get("sources")
    plateaus = (
        None
        if not _number(sea) or sources is None
        else [
            i
            for i, c in enumerate(cols)
            if not mask[i]
            and _known_ground(c)
            and sources[i].get("effectiveSolidTopY") == sea - 1
        ]
    )
    classes, shore = (
        (
            None,
            {
                "status": "not-enabled",
                "explanation": "No shoreline supplied; offshore classification is not attempted.",
            },
        )
        if shoreline is None
        else _shore_classes(bundle, shoreline, shoreline_buffer_meters)
    )
    offshore = (
        None
        if classes is None
        else [
            i
            for i, kind in enumerate(classes)
            if kind == "offshore" and not mask[i] and _known_ground(cols[i])
        ]
    )
    dry = (
        None
        if offshore is None
        else [
            i
            for i in offshore
            if cols[i].get("waterTopY") is None
            and cols[i].get("iceY") is None
            and cols[i].get("surfaceWater") == "dry-ground"
        ]
    )
    metrics = {
        "scoredColumns": len(cols),
        "unknownGroundColumns": sum(not _known_ground(c) for c in cols),
        "structureMaskedColumns": sum(mask),
        "unmaskedGroundColumns": sum(
            not mask[i] and _known_ground(c) for i, c in enumerate(cols)
        ),
        "measuredGroundPairs": measured,
        "groundStepAtLeastThresholdPairs": hits,
        "maximumGroundStep": max(histogram) if histogram else None,
        "longDiscontinuityRuns": len(leads),
        "longestDiscontinuityBlocks": max(
            (a["lengthBlocks"] for a in leads), default=0
        ),
        "mappedSeaLevelPlateauColumns": len(plateaus) if plateaus is not None else None,
        "mappedSeaLevelPlateauDryColumns": sum(
            cols[i].get("surfaceWater") == "dry-ground"
            and cols[i].get("waterTopY") is None
            and cols[i].get("iceY") is None
            for i in plateaus
        )
        if plateaus is not None
        else None,
        "referenceOffshoreColumns": len(offshore) if offshore is not None else None,
        "dryOffshoreColumns": len(dry) if dry is not None else None,
        "dryOffshoreFraction": len(dry) / len(offshore)
        if offshore and dry is not None
        else None,
        "uncertainReferenceColumns": classes.count("uncertain")
        if classes is not None
        else None,
    }
    summary = f"Measured {measured:,} unmasked neighbouring ground pairs; {len(leads):,} straight runs meet the selected {min_step}-block step / {min_run}-block length thresholds."
    if dry is not None:
        assert offshore is not None
        summary += f" {len(dry):,} of {len(offshore):,} known, unmasked offshore columns are dry ground according to the supplied reference."
    return {
        "schemaVersion": 1,
        "status": "measured",
        "summary": summary,
        "parameters": {
            "minStep": min_step,
            "minRun": min_run,
            "shorelineBufferMeters": shoreline_buffer_meters,
        },
        "metrics": metrics,
        "groundStepHistogram": {str(k): v for k, v in sorted(histogram.items())},
        "discontinuities": leads[:32],
        "discontinuityListTruncated": len(leads) > 32,
        "structureExclusion": structure,
        "seaLevelPlateau": {
            "status": "measured" if plateaus is not None else "unavailable",
            "explanation": "Supporting effective-solid-top source references at seaLevel-1, excluding unknown ground and structure footprints. Not a raw-zero classification."
            if plateaus is not None
            else "Known sea level and supporting source references are required; raw zero is never inferred from final ground.",
        },
        "shoreline": shore,
        "shorelineClasses": classes,
        "dryOffshoreExamples": [
            {
                "x": cols[i]["x"],
                "z": cols[i]["z"],
                "groundY": cols[i]["groundY"],
                "biomeId": cols[i].get("biomeId"),
            }
            for i in (dry or [])[:8]
        ],
        "transect": _transect(bundle, leads),
        "limits": LIMITS,
    }
