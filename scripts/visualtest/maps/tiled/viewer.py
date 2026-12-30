"""A compact manifest joins tiled images, numeric chunks and owner provenance."""

from visualtest.maps.map_presentation import observed_window
from visualtest.maps.map_viewer import ASSETS, _evidence, script_json
from visualtest.previews.bundle import digest

from .files import write_bytes
from .images import record_asset
from .inspection import numeric_records

DIRECTORY = "tiled/viewer"


def publish_viewer(output, plan, source, store, layers, evidence_root):
    tiles = [owner.tile for owner in source.owners.values()]
    width, height = source.width, source.height
    owner_tiles = []
    for owner in source.owners.values():
        inventory = (
            (owner.tile.quality or {})
            .get("generationInventory", {})
            .get("inventory", {})
        )
        summary = {
            key: inventory.get(key)
            for key in (
                "scope",
                "recordCount",
                "missingKeys",
                "changedKeys",
                "stableBatchIdentity",
            )
        }
        summary["provenanceStatus"] = (
            (owner.tile.quality or {})
            .get("provenance", {})
            .get("status", "not-requested")
        )
        owner_tiles.append(
            dict(
                id=owner.id,
                window=list(owner.window),
                evidence=_evidence(owner.tile, output, evidence_root),
                sourceSummary=summary,
            )
        )
    manifest = dict(
        schemaVersion=1,
        kind="preview-map-viewer",
        id=plan["id"],
        title=plan["id"],
        blockBounds=plan["blockBounds"],
        grid=plan["grid"],
        observedSampleWindow=observed_window(tiles),
        zoom=tiles[0].effective_settings().get("zoom"),
        samplePercent=plan.get("samplePercent", 100),
        samplingSeed=plan.get("samplingSeed", plan["seed"]),
        coverage=dict(
            plannedSamples=width * height,
            completedSamples=sum(
                owner.window[2] * owner.window[3] for owner in source.owners.values()
            ),
            validSamples=sum(
                tile.receipt["statistics"]["validSamples"] for tile in tiles
            ),
        ),
        layers=[
            dict(id=name, title=item["legend"].get("title", name), **item)
            for name, item in layers.items()
        ],
        dataTiles=numeric_records(store, DIRECTORY),
        ownerTiles=owner_tiles,
        limits=dict(
            dataCacheEntries=8,
            imageCacheEntries=64,
            maxZoom=64,
            minZoom=1 / max(width, height),
        ),
        conventions=dict(
            samples="Native block columns on one frozen grid; unselected sampled columns remain unobserved.",
            water="Production model decisions; no placed Minecraft blocks.",
            sources="Batch inventory is not exact per-coordinate attribution.",
            overview="Topography averages native colors; water requires a strict majority of block columns. Sampled maps estimate from observed columns.",
        ),
        inspectBundle=dict(path=str(evidence_root)),
    )
    for asset in ("map-viewer-raster.js", "map-viewer.js", "map-viewer.css"):
        content = (ASSETS / asset).read_bytes()
        path = f"{DIRECTORY}/{asset}"
        write_bytes(output / path, content)
        record_asset(store, path, len(content))
    path = f"{DIRECTORY}/manifest.json"
    content = (script_json(manifest) + "\n").encode("utf-8")
    write_bytes(output / path, content)
    record_asset(store, path, len(content))
    return dict(path=path, sha256=digest(output / path))
