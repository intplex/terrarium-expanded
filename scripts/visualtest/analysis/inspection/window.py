"""Pin a rectangular selection of a retained block preview for offline maps."""

from visualtest.analysis.query import _intersection
from visualtest.previews.bundle import (
    BOUND_KEYS,
    digest,
    integer,
    read_json,
    regional_bounds,
    verify_reference,
)
from visualtest.previews.sampling import sample_percent
from visualtest.surveys.plan import _aligned_bounds

from .loader import load_source


def load_window(root, block_bounds, geographic_bounds, *, relief, max_columns):
    """Project before verifying payloads so geographic crops read only local tiles."""
    path = root / "preview.json"
    pinned = digest(path)
    index = read_json(path, max_bytes=64 * 1024 * 1024)
    if index.get("kind") not in ("preview", "preview-regional"):
        raise ValueError("Image export requires a single-scene or regional preview")
    plan = read_json(verify_reference(root, index.get("plan")))
    if plan.get("blocksPerPixel") != 1:
        raise ValueError(
            "Image export needs native block columns. Use render for historical coarse previews."
        )
    percent = sample_percent(plan.get("samplePercent", 100))
    seed = plan.get("seed")
    if index.get("samplePercent", 100) != percent or index.get(
        "samplingSeed", seed
    ) != plan.get("samplingSeed", seed):
        raise ValueError("Preview block selection differs from its frozen plan")
    if index["kind"] == "preview-regional":
        zoom = plan.get("zoom")
    else:
        inputs = index.get("inputs")
        if not isinstance(inputs, dict):
            raise ValueError("Missing preview inputs")
        effective = read_json(verify_reference(root, inputs.get("effectiveSettings")))
        settings = effective.get("settings")
        if not isinstance(settings, dict):
            raise ValueError("Missing effective preview settings")
        zoom = settings.get("zoom")
    integer(zoom, "Earth zoom", 8, 12)
    parent = regional_bounds(index.get("blockBounds"))
    if geographic_bounds is not None:
        requested, _ = _aligned_bounds(geographic_bounds, None, zoom)
    elif block_bounds is not None:
        requested = regional_bounds(dict(zip(BOUND_KEYS, block_bounds, strict=True)))
    else:
        requested = parent
    clipped = _intersection(parent, requested)
    if not clipped:
        raise ValueError("Requested rectangle does not overlap the preview")
    columns = (clipped["maxXExclusive"] - clipped["minX"]) * (
        clipped["maxZExclusive"] - clipped["minZ"]
    )
    if max_columns is not None and columns > max_columns:
        raise ValueError(
            "Magnification exceeds the image pixel budget. Reduce --scale or select a smaller area."
        )
    selection = dict(clipped)
    if relief:
        for key in BOUND_KEYS:
            selection[key] += -1 if key.startswith("min") else 1
    source = load_source(path, selection)
    if source.index_sha256 != pinned:
        raise ValueError("Parent index changed during image selection")
    if source.grid["blocksPerPixel"] != 1:
        raise ValueError("Preview has no native block grid")
    if any(
        owner["tile"].effective_settings()["zoom"] != zoom
        for owner in source.verified_owners()
    ):
        raise ValueError("Preview zoom differs from the effective terrain settings")
    return source, zoom, percent, requested, clipped
