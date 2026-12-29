"""Stream native owners into reusable tiled maps without a regional dense raster."""

import json
from pathlib import Path

import numpy as np

from visualtest.runtime.timing import Timings

from .coverage import biome_legend, layer_coverage
from .details import configure_details, publish_details
from .fields import numeric_fields
from .images import layer_assets, publish_images
from .inspection import publish_numeric, update_numeric
from .native import NativeSource
from .pyramid import class_counts, update_owner
from .render import render_native
from .store import TileStore
from .viewer import DIRECTORY, publish_viewer


def publish_tiled_region(
    output, plan, records, *, timing=None, tiles=None, evidence_root=None
):
    output = Path(output)
    evidence_root = Path(evidence_root or output)
    timing = timing or Timings()
    source = NativeSource(evidence_root, plan, records, tiles)
    store = TileStore(output / "tiled/cache.sqlite3", plan)
    sampled = plan.get("samplePercent", 100) < 100
    changed = 0
    try:
        for owner in source.owners.values():
            signature = source.signature(owner)
            previous = store.owner_signature(owner.id)
            if previous == signature:
                continue
            with timing.phase("map.nativeOwner"):
                with timing.phase("map.nativeDecode"):
                    arrays = source.arrays(owner)
                with timing.phase("map.nativeFields"):
                    metadata = {
                        name: plane.metadata
                        for name, plane in owner.tile.planes.items()
                    }
                    fields = numeric_fields(
                        arrays, owner.tile.effective_settings(), metadata
                    )
                if sampled:
                    unselected = arrays["columnValid"] == 0
                    for field in fields.fields.values():
                        field["validity"] = np.where(unselected, 0, field["validity"])
                        field["values"] = np.where(unselected, 0, field["values"])
                with timing.phase("map.nativeColors"):
                    rgba, legends, classes, coverage = render_native(
                        source, owner, arrays, fields, plan["layers"]
                    )
                if sampled:
                    for image in rgba.values():
                        image[arrays["columnValid"] == 0] = 0
                    for values in coverage.values():
                        values["unselectedSamples"] = int(
                            np.count_nonzero(arrays["columnValid"] == 0)
                        )
                if "biomes" in legends:
                    coverage["biomeSwatches"] = legends["biomes"].get("swatches", [])
                with store.db:
                    with timing.phase("map.pyramidUpdate"):
                        for name, pixels in rgba.items():
                            update_owner(
                                store,
                                name,
                                owner.window,
                                class_counts(classes[name])
                                if name in classes
                                else pixels,
                                source.width,
                                source.height,
                            )
                    if previous is None:
                        with timing.phase("viewer.numericEncoding"):
                            update_numeric(
                                store, owner, fields.fields, source.width, source.height
                            )
                    elif previous[0] != signature[0]:
                        raise ValueError(
                            "Immutable native owner changed; redraw into a new output"
                        )
                    store.mark_owner(owner.id, signature, coverage)
                    store.set_metadata("legends", json.dumps(legends))
                changed += 1
                del arrays, fields, rgba
        with timing.phase("map.pyramidPublication"):
            publish_images(store, output, source.width, source.height, sampled)
        with timing.phase("viewer.numericPublication"):
            publish_numeric(store, output, DIRECTORY)
        legends = json.loads(store.get_metadata("legends") or "{}")
        layers = {}
        owners = store.owner_coverages()
        with timing.phase("map.staticOverview"):
            for name in plan["layers"]:
                coverage = layer_coverage(owners, name, source.width * source.height)
                if name == "biomes":
                    legends[name] = biome_legend(
                        legends[name], owners, source.width * source.height
                    )
                layers[name] = layer_assets(
                    store, output, plan, name, legends[name], coverage
                )
                if "uncertaintyOverlay" in legends[name]:
                    overlay = layer_assets(
                        store,
                        output,
                        plan,
                        name + "-uncertainty",
                        {"title": "Source uncertainty"},
                        coverage,
                    )
                    layers[name]["uncertaintyLevels"] = overlay["levels"]
                    layers[name]["overviewOverlay"] = overlay["image"]
        with timing.phase("viewer"):
            mode = configure_details(plan, layers)
            viewer = publish_viewer(output, plan, source, store, layers, evidence_root)
            publish_details(output, plan, store, layers, viewer, mode)
        if (
            len(source.owners) == len(plan["tiles"])
            and store.get_metadata("sealed") != "true"
        ):
            with timing.phase("map.cacheSeal"):
                store.seal()
        store.db.commit()
        count, size = store.db.execute(
            "SELECT count(*),coalesce(sum(bytes),0) FROM assets"
        ).fetchone()
        statistics = dict(
            assetFiles=count,
            assetBytes=size,
            derivedCacheBytes=store.path.stat().st_size,
            changedOwners=changed,
            nativePlanePeakBytes=source.peak_native_bytes,
            nativeColumns=source.width * source.height,
            cachePolicy="Compressed derived sums; sealed after complete owner coverage",
        )
        return dict(layers=layers, viewer=viewer, assetStatistics=statistics)
    finally:
        store.close()
