"""Classify retained source support and observed recovery decisions."""

from __future__ import annotations

COVERAGE_STOPS = [
    {
        "category": "valid",
        "label": "Valid model and recorded source support",
        "color": "#368c63",
    },
    {
        "category": "degraded",
        "label": "Valid model; incomplete or unobserved source support",
        "color": "#e0a83b",
    },
    {
        "category": "unavailable",
        "label": "Attempted; required model value unavailable",
        "color": "#c95263",
    },
    {
        "category": "outside-coverage",
        "label": "Observed outside production coverage",
        "color": "#697888",
    },
    {
        "category": "pending",
        "label": "Unattempted region / absent tile",
        "color": "#c9d0d5",
    },
]
RECOVERY_STOPS = [
    {
        "category": "actual-replacement",
        "label": "Replay observed changed metres and applied recovery",
        "color": "#ec694b",
    },
    {
        "category": "osm-shallow",
        "label": "Replay observed OSM shallow-channel decision",
        "color": "#19b9c1",
    },
    {
        "category": "osm-decision",
        "label": "Replay observed OSM classification with preserved metres",
        "color": "#a17bdf",
    },
    {
        "category": "configured-preserved",
        "label": "Replay observed configured recovery preserve input",
        "color": "#c8ae63",
    },
    {
        "category": "applied-preserved",
        "label": "Replay observed applied recovery with unchanged metres",
        "color": "#e4cb40",
    },
    {
        "category": "observed-no-replacement",
        "label": "Replay examined a decision; no replacement observed",
        "color": "#7b9592",
    },
    {
        "category": "unclassified",
        "label": "Unexamined, failed or insufficient decision evidence",
        "color": None,
    },
]
CONVENTIONS = {
    "version": "source-quality-v1",
    "coordinates": "north up; X east; Z south; one PNG pixel per retained sample",
    "coverage": "Original base validity and water support only; valid model values can have degraded support. Missing support never supplies a recovery reason.",
    "disabled": "Disabled inland water requires no water input; default support flags do not establish that a water tile was read.",
    "inventoryScope": "Consumed inputs form a conservative batch inventory including shared snapshots, halo samples and lake lookups; never per-column attribution or proof of equal terrain.",
    "recovery": "Optional preview-replay production sampling before snapshot-level refinement in the algorithm; execution occurs after original sampling. These are replay decisions, not original generation-time decisions.",
    "unclassified": "Unretained replay points, failed replay points and decisions without evidence remain unclassified and transparent on the recovery overlay.",
    "identity": "Code and consumed-source hashes are separate. A source hash verifies a later copy but cannot reconstruct source bytes.",
}


def recovery_category(observation: dict) -> str:
    """Classify explicit successful decisions, keeping OSM shallow visible."""
    trace = observation.get("provenance")
    if observation.get("status") != "complete" or not isinstance(trace, dict):
        return "unclassified"
    if trace.get("inBounds") is not True or trace.get("phase") != "preview-replay":
        return "unclassified"
    configured, automatic = (
        trace.get("configuredOverride") or {},
        trace.get("automaticRecovery") or {},
    )
    reasons = (configured.get("reason"), automatic.get("reason"))
    raw, effective = trace.get("rawMeters"), trace.get("effectiveMeters")
    measured = all(type(value) in (int, float) for value in (raw, effective))
    osm = any(
        isinstance(reason, str) and reason.startswith("osm-") for reason in reasons
    )
    applied = "applied" in reasons
    if "osm-shallow" in reasons:
        return "osm-shallow"
    if measured and raw != effective and (applied or osm):
        return "actual-replacement"
    if not measured:
        return "unclassified"
    if applied:
        return "applied-preserved" if raw == effective else "unclassified"
    if any(
        reason
        in ("positive-input-preserved", "negative-input-preserved", "osm-primary-depth")
        for reason in reasons
    ):
        return "configured-preserved"
    if osm and raw == effective:
        return "osm-decision"
    examined = {
        "nonzero-input",
        "zoom-below-recovery-range",
        "ecoregion-unavailable",
        "ecoregion-has-data",
        "surface-water-gate-failed",
        "no-negative-recovery-sample",
    }
    if raw == effective and any(reason in examined for reason in reasons):
        return "observed-no-replacement"
    return "unclassified"


def _pixels(categories, stops, alpha=255):
    colors = {stop["category"]: stop["color"] for stop in stops}
    return b"".join(
        bytes.fromhex(colors[value][1:]) + bytes([alpha]) if colors[value] else bytes(4)
        for value in categories
    )


def _coverage_category(raster, index, column_code):
    if column_code == 2:
        return "outside-coverage", ["production snapshot reported out-of-bounds"]
    if (
        column_code != 1
        or raster.heights[index] is None
        or raster.terrain_heights[index] is None
    ):
        return "unavailable", ["required terrain or effective-bed value unobserved"]
    enabled = raster.inland_water_enabled[index]
    reasons = []
    if enabled is None:
        reasons.append("inland-water enablement unobserved")
    elif enabled:
        for value, missing, incomplete in (
            (
                raster.water_data_complete[index],
                "snapshot water completeness unobserved",
                "snapshot water inputs incomplete, including halo/lake lookups",
            ),
            (
                raster.source_water_data_available[index],
                "source-water availability unobserved",
                "source-water input unavailable",
            ),
            (
                raster.source_water_pixel_known[index],
                "source-water pixel support unobserved",
                "source-water pixel unknown",
            ),
        ):
            if value is None:
                reasons.append(missing)
            elif not value:
                reasons.append(incomplete)
    return ("degraded" if reasons else "valid"), reasons
