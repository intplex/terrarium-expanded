"""Offline global-grid planning and exclusively owned, resumable Java batches."""

from __future__ import annotations

from bisect import bisect_left
import copy
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import socket
import threading
import time
import uuid

from preview import (
    _layer_records,
    _reference,
    atomic_json,
    code_identity as _code_identity,
)
from preview_bundle import (
    BOUND_KEYS,
    SPACINGS,
    digest,
    filesystem_path,
    entry,
    integer,
    read_json,
    verify_reference,
    verify_worker_result,
)
from preview_layers import select_layers
from survey_plan import (
    _aligned_bounds,
    _template,
    plan_document_digest,
    MAX_PLANNED_TILES,
)
from survey_run import _pid_alive
from map_presentation import (
    STYLE,
    map_cards,
    observed_window,
    planned_area_control,
    render_options,
)
from map_viewer import viewer_markup, write_viewer

MAX_PIXELS = 16_777_216
SAMPLING = "clamped-cell-centre-v1"


def code_identity(project, output):
    return _code_identity(project, output, production_only=True)


def _encoded(value):
    return (json.dumps(value, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _preset_path(document, scenario, project):
    settings = document.get("settings", {})
    resource = "data/terrarium_expanded/worldgen/world_preset/earth.json"
    if "presetFile" in settings:
        return (scenario.parent / settings["presetFile"]).resolve(strict=True)
    base = settings.get("base")
    if base not in ("server-earth", "bundled"):
        raise ValueError(
            "Preview requires bundled, server-earth or presetFile settings"
        )
    return (
        project
        / (
            "common/src/main/resources"
            if base == "bundled"
            else "datapacks/server-earth"
        )
        / resource
    )


def _coordinates(bounds, axis, spacing):
    start, stop = bounds["min" + axis], bounds["max" + axis + "Exclusive"]
    return [
        min(stop - 1, value + spacing // 2) for value in range(start, stop, spacing)
    ]


def _tiles(bounds, aligned, spacing, tile_blocks):
    xs, zs = (_coordinates(bounds, axis, spacing) for axis in ("X", "Z"))
    tiles = []
    for iz, z0 in enumerate(
        range(aligned["minZ"], aligned["maxZExclusive"], tile_blocks)
    ):
        z1, lo_z = min(z0 + tile_blocks, bounds["maxZExclusive"]), max(
            z0, bounds["minZ"]
        )
        v0, v1 = bisect_left(zs, lo_z), bisect_left(zs, z1)
        if v0 == v1:
            continue
        for ix, x0 in enumerate(
            range(aligned["minX"], aligned["maxXExclusive"], tile_blocks)
        ):
            x1, lo_x = min(x0 + tile_blocks, bounds["maxXExclusive"]), max(
                x0, bounds["minX"]
            )
            u0, u1 = bisect_left(xs, lo_x), bisect_left(xs, x1)
            if u0 == u1:
                continue
            tiles.append(
                {
                    "id": f"tile-x{ix:04d}-z{iz:04d}",
                    "gridX": ix,
                    "gridZ": iz,
                    "bounds": dict(zip(BOUND_KEYS, (lo_x, lo_z, x1, z1))),
                    "sampleWindow": {
                        "minColumn": u0,
                        "maxColumnExclusive": u1,
                        "minRow": v0,
                        "maxRowExclusive": v1,
                    },
                    "retainedSamples": (u1 - u0) * (v1 - v0),
                    "touchedSnapshots": len({x // 16 for x in xs[u0:u1]})
                    * len({z // 16 for z in zs[v0:v1]}),
                }
            )
            if len(tiles) > MAX_PLANNED_TILES:
                raise ValueError(
                    "Preview exceeds 4,096 nonempty tiles; split the region or increase spacing/tile size"
                )
    return tiles


def plan_regional_preview(
    output,
    *,
    scenario,
    project,
    bounds=None,
    block_bounds=None,
    preset=None,
    zoom=None,
    spacing=1,
    tile_blocks=512,
    layers=None,
    workers=1,
    source_provenance=False,
    map_details="none",
    uncertainty_overlay=True,
):
    """Freeze an offline plan; no Java process or geographic I/O is involved."""
    output, scenario, project = map(
        lambda p: Path(p).resolve(), (output, scenario, project)
    )
    if output.exists():
        raise FileExistsError(f"Preview output must be a new directory: {output}")
    if spacing not in SPACINGS or type(spacing) is not int:
        raise ValueError("Preview spacing must be one of 1,2,4,8,16,32,64")
    integer(workers, "workers", 1, 8)
    integer(tile_blocks, "tile_blocks", 16, 512)
    if tile_blocks % 16:
        raise ValueError("tile_blocks must be a multiple of 16")
    if source_provenance:
        raise ValueError(
            "Regional source provenance replay is unsupported; use a bounded single-scene preview"
        )
    names = select_layers(layers)
    render_options(map_details, uncertainty_overlay)
    if sum(value is not None for value in (bounds, block_bounds, preset)) > 1:
        raise ValueError(
            "Choose exactly one area selector: bounds, block_bounds or preset"
        )
    if preset is not None:
        if preset != "canadian-arctic":
            raise ValueError("Unknown regional area preset")
        bounds = [-141, 65, -60, 84]
    original = filesystem_path(scenario).read_bytes()
    document = read_json(scenario)
    if filesystem_path(scenario).read_bytes() != original:
        raise ValueError("Scenario changed during planning")
    if document.get("settings", {}).get("base") == "server-earth":
        document, _, _, _, _ = _template(scenario)
    if (
        document.get("additionalDatapacks") != []
        or "expectedStartupFailure" in document
    ):
        raise ValueError(
            "Preview does not support extra datapacks or expected startup failures"
        )
    seed = document.get("seed")
    if (
        not isinstance(seed, str)
        or not re.fullmatch(r"-?\d+", seed)
        or not -(1 << 63) <= int(seed) < (1 << 63)
    ):
        raise ValueError("Scenario seed must be a signed decimal 64-bit integer string")
    preset_path = _preset_path(document, scenario, project)
    preset_bytes = filesystem_path(preset_path).read_bytes()
    profile = read_json(preset_path)["dimensions"]["minecraft:overworld"]["generator"][
        "biome_source"
    ]
    inherited_zoom = (
        document["settings"]
        .get("presetOverrides", {})
        .get("zoom", profile.get("zoom", 8))
    )
    overrides = []
    if zoom is not None:
        integer(zoom, "zoom", 8, 12)
        if document["settings"].get("base") != "server-earth":
            raise ValueError("Zoom edits require an editable server-earth template")
        document["settings"].setdefault("presetOverrides", {})["zoom"] = zoom
        overrides.append(
            {"field": "zoom", "inherited": inherited_zoom, "effective": zoom}
        )
    else:
        zoom = inherited_zoom
    integer(zoom, "zoom", 8, 12)
    if bounds is None and block_bounds is None:
        from source_quality import scenario_bounds

        block_bounds = scenario_bounds(document, scenario, project)
    requested, aligned = _aligned_bounds(bounds, block_bounds, zoom)
    width = (requested["maxXExclusive"] - requested["minX"] + spacing - 1) // spacing
    height = (requested["maxZExclusive"] - requested["minZ"] + spacing - 1) // spacing
    samples = width * height
    if samples > MAX_PIXELS:
        raise ValueError(
            "Preview overview exceeds 16,777,216 pixels; increase blocks-per-pixel or split the region"
        )
    tiles = _tiles(requested, aligned, spacing, tile_blocks)
    grid = {
        "blockBounds": requested,
        "width": width,
        "height": height,
        "blocksPerPixel": spacing,
    }
    identity = code_identity(project, output)
    identifier = "regional-" + uuid.uuid4().hex
    if "presetFile" in document["settings"]:
        document["settings"]["presetFile"] = str(output / "inputs/preset.json")
    effective_bytes = _encoded(document)
    plan = {
        "schemaVersion": 1,
        "kind": "preview-regional-plan",
        "id": identifier,
        "seed": seed,
        "zoom": zoom,
        "blocksPerPixel": spacing,
        "tileBlocks": tile_blocks,
        "geographicBounds": bounds,
        "areaPreset": preset,
        "requestedBlockBounds": requested,
        "blockBounds": requested,
        "alignedBlockBounds": aligned,
        "globalGrid": grid,
        "grid": grid,
        "layers": list(names),
        "workers": workers,
        "sourceProvenance": False,
        "samplingPolicy": SAMPLING,
        "derivedOverviewRetention": "current-only-v1",
        "renderOptions": {
            "mapDetails": map_details,
            "uncertaintyOverlay": uncertainty_overlay,
        },
        "codeIdentity": identity,
        "overrides": overrides,
        "scenario": {
            "path": "inputs/scenario.json",
            "sha256": hashlib.sha256(effective_bytes).hexdigest(),
        },
        "originalScenario": {
            "path": "inputs/original-scenario.json",
            "sha256": hashlib.sha256(original).hexdigest(),
        },
        "resources": [
            {
                "path": "inputs/preset.json",
                "sha256": hashlib.sha256(preset_bytes).hexdigest(),
            }
        ],
        "tiles": tiles,
        "cost": {
            "projectedColumns": (requested["maxXExclusive"] - requested["minX"])
            * (requested["maxZExclusive"] - requested["minZ"]),
            "retainedSamples": samples,
            "tileCount": len(tiles),
            "touchedSnapshots": sum(tile["touchedSnapshots"] for tile in tiles),
            "estimatedWorkerHeapBytes": 1024**3,
            "estimatedOverviewMemoryBytes": samples * 600,
            "estimatedDecodedPlaneBytes": samples * (56 if "biomes" in names else 48),
            "estimatedEncodedBytesUpperBound": samples
            * (56 if "biomes" in names else 48)
            + len(tiles) * 32 * 65536,
            "assumptions": [
                "Touched snapshots count distinct sampled 16x16 cells, not production neighbourhood reads.",
                "Worker heap limit is 1 GiB; snapshot neighbourhoods and production I/O are unchanged by retained spacing.",
                "Python overview estimate uses 600 bytes/sample; layer JSON, PNG encoders and interpreter add memory.",
                "Encoded estimate allows incompressible planes and gzip framing; excludes source cache, logs and derived maps.",
                "Startup, steady work and source I/O require a measured pilot; pixel counts do not predict elapsed time.",
            ],
        },
    }
    plan["planDigest"] = plan_document_digest(plan)
    filesystem_path(output / "inputs").mkdir(parents=True, exist_ok=False)
    filesystem_path(output / "inputs/scenario.json").write_bytes(effective_bytes)
    filesystem_path(output / "inputs/original-scenario.json").write_bytes(original)
    filesystem_path(output / "inputs/preset.json").write_bytes(preset_bytes)
    atomic_json(output / "plan.json", plan)
    _publish(output, plan, [], {}, {})
    return plan


def load_regional_plan(output):
    output = Path(output).resolve(strict=True)
    plan = read_json(output / "plan.json", max_bytes=16 * 1024 * 1024)
    entry(plan, "preview-regional-plan")
    if plan.get("planDigest") != plan_document_digest(plan):
        raise ValueError("Regional plan digest changed; create a new plan")
    for reference in [plan["scenario"], plan["originalScenario"], *plan["resources"]]:
        verify_reference(output, reference)
    integer(plan["workers"], "workers", 1, 8)
    requested, aligned = _aligned_bounds(None, plan["blockBounds"], plan["zoom"])
    if (
        requested != plan["requestedBlockBounds"]
        or aligned != plan["alignedBlockBounds"]
    ):
        raise ValueError("Regional bounds differ from the frozen projection")
    if (
        _tiles(requested, aligned, plan["blocksPerPixel"], plan["tileBlocks"])
        != plan["tiles"]
    ):
        raise ValueError("Regional sample ownership differs from the frozen grid")
    if plan.get("samplingPolicy") != SAMPLING:
        raise ValueError("Unsupported regional sampling semantics")
    options = plan.get(
        "renderOptions", {"mapDetails": "all", "uncertaintyOverlay": True}
    )
    if not isinstance(options, dict) or set(options) != {
        "mapDetails",
        "uncertaintyOverlay",
    }:
        raise ValueError("Unsupported frozen render options")
    render_options(options["mapDetails"], options["uncertaintyOverlay"])
    return plan


def _claim(output, plan, retry_interrupted):
    path = output / ".run.lock"
    owner = {
        "processId": os.getpid(),
        "hostname": socket.gethostname(),
        "token": uuid.uuid4().hex,
        "planDigest": plan["planDigest"],
    }
    for _ in range(3):
        try:
            with filesystem_path(path).open("x", encoding="utf-8") as stream:
                json.dump(owner, stream)
                stream.flush()
                os.fsync(stream.fileno())
            return path, owner
        except FileExistsError:
            old = read_json(path)
            if old.get(
                "hostname", socket.gethostname()
            ) != socket.gethostname() or _pid_alive(old.get("processId")):
                raise ValueError("Another regional preview executor owns .run.lock")
            if not retry_interrupted:
                raise ValueError(
                    "Stale regional owner; inspect it and use --retry-interrupted to retain and replace its lock"
                )
            try:
                path.rename(output / (".run.lock.stale-" + uuid.uuid4().hex))
            except FileNotFoundError:
                continue
    raise ValueError("Regional preview lock changed repeatedly")


def _check_workers(output):
    for path in output.glob("batches/*/owner.json"):
        owner = read_json(path)
        if _pid_alive(owner.get("processId")):
            raise ValueError(
                "A Java batch still owns this regional preview; wait for its exit"
            )


def _match_request(request, plan, tile):
    entry(request, "preview-request")
    expected = {
        "scenarioSha256": plan["scenario"]["sha256"],
        "blockBounds": tile["bounds"],
        "globalGrid": plan["globalGrid"],
        "sampleWindow": tile["sampleWindow"],
        "blocksPerPixel": plan["blocksPerPixel"],
        "layers": plan["layers"],
        "codeIdentity": plan["codeIdentity"],
        "sourceProvenance": False,
    }
    if any(request.get(key) != value for key, value in expected.items()):
        raise ValueError(
            "Attempt settings differ from the frozen regional profile/grid"
        )


def _source_identity(tiles):
    versions, unavailable = {}, 0
    for tile in tiles:
        if not tile.quality:
            raise ValueError(
                "Regional preview requires consumed source input inventories"
            )
        inventory = tile.quality["generationInventory"]["inventory"]
        unavailable += not inventory["stableBatchIdentity"]
        for record in inventory["records"]:
            key = (
                record["dataset"],
                record["provider"],
                record.get("zoom"),
                record["resource"],
            )
            hashes = {value["sha256"] for value in record["versions"]}
            merged = versions.setdefault(key, set()) | hashes
            if len(merged) > 1:
                raise ValueError(
                    "Mixed source input versions detected; preserve attempts and start a new plan"
                )
            versions[key] = merged
    return {
        "status": "observed-compatible" if versions else "unavailable",
        "observedKeys": len(versions),
        "batchesWithIncompleteIdentity": unavailable,
        "scope": "conservative-batch",
        "perTileEqualitySupported": False,
        "limitation": "Only overlapping observed source keys can be compared. Unseen or unavailable inputs have no equality proof.",
    }


def _check_profiles(output, records):
    baseline = None
    for record in records:
        request_path = verify_reference(output, record["request"])
        result = read_json(verify_reference(output, record["workerResult"]))
        root = request_path.parent
        inventory = read_json(verify_reference(root, result["inputs"]["inventory"]))
        settings = read_json(
            verify_reference(root, result["inputs"]["effectiveSettings"])
        )["settings"]
        profile = {
            "settings": settings,
            "preset": result["inputs"]["preset"]["sha256"],
            "runtime": {
                key: inventory.get(key)
                for key in (
                    "javaVersion",
                    "javaVendor",
                    "minecraftVersion",
                    "surfaceBiomes",
                    "packOrder",
                )
            },
            "resources": sorted(
                (value.get("resource", value["path"]), value["sha256"])
                for value in inventory["resources"]
            ),
        }
        if baseline is not None and profile != baseline:
            raise ValueError(
                "Regional receipts mix effective profiles, runtime or resources"
            )
        baseline = profile


def _report(output, index):
    coverage = index["coverage"]
    coverage_href = "preview.json"
    plan_href = "plan.json"
    if index.get("kind") == "preview-render":
        coverage_href = "render.json"
        parent_plan = Path(index["parent"]["path"]) / "plan.json"
        try:
            plan_href = Path(os.path.relpath(parent_plan, output)).as_posix()
        except ValueError:
            # Windows cannot express a relative path across drive letters.
            plan_href = parent_plan.as_uri()
    plan_href = html.escape(plan_href, quote=True)
    grid, window = index.get("grid"), index.get("observedSampleWindow")
    cards = map_cards(index.get("layers", {}), grid=grid, window=window)
    failures = [
        (key, state)
        for key, state in index["tileOutcomes"].items()
        if state in ("failed", "interrupted")
    ]
    contents = (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Regional terrain preview</title>'
        "<style>body{font:16px system-ui;margin:2rem;background:#172029;color:#eee}a{color:#9ddaff}"
        + STYLE
        + "</style>"
        + f"<h1>Regional terrain preview</h1><p>{html.escape(index['id'])}</p>"
        f"<p>{coverage['completeTiles']} / {coverage['plannedTiles']} tiles; {coverage['completedSamples']} / {coverage['plannedSamples']} retained samples, {coverage['validSamples']} valid. "
        "Hatched holes are unobserved. Coarse spacing does not observe every block. North is up.</p>"
        "<p>Production surface decisions; no Minecraft world or placed blocks. "
        f'<a href="{plan_href}">Frozen workload and assumptions</a> · <a href="{coverage_href}">Machine-readable coverage</a></p>'
        + (viewer_markup(output, index["viewer"]) if index.get("viewer") else "")
        + "<details open><summary>Static maps and evidence</summary>"
        + planned_area_control(window, grid)
        + (cards if cards else "<p>No verified terrain map is available.</p>")
        + "<details><summary>Pending and failed tiles</summary><pre>"
        + f"{coverage['plannedTiles'] - coverage['completeTiles']} tiles remain incomplete. Full tile coverage is recorded in {coverage_href}.\n"
        + html.escape(json.dumps(failures, indent=2))
        + "</pre></details></details></html>"
    )
    temporary = output / ("report-" + uuid.uuid4().hex + ".tmp")
    filesystem_path(temporary).write_text(contents, encoding="utf-8")
    filesystem_path(temporary).replace(filesystem_path(output / "report.html"))


def _publish(
    output, plan, records, verified, outcomes, *, layers=None, metrics=None, viewer=None
):
    completed = sum(
        tile.receipt["statistics"]["plannedSamples"] for tile in verified.values()
    )
    valid = sum(
        tile.receipt["statistics"]["validSamples"] for tile in verified.values()
    )
    states = {
        tile["id"]: (
            "complete"
            if tile["id"] in verified
            else outcomes.get(tile["id"], "pending")
        )
        for tile in plan["tiles"]
    }
    coverage = {
        "plannedTiles": len(plan["tiles"]),
        "completeTiles": len(verified),
        "failedTiles": sum(value == "failed" for value in states.values()),
        "interruptedTiles": sum(value == "interrupted" for value in states.values()),
        "plannedSamples": plan["cost"]["retainedSamples"],
        "completedSamples": completed,
        "validSamples": valid,
        "missingSamples": plan["cost"]["retainedSamples"] - valid,
        "complete": len(verified) == len(plan["tiles"]),
    }
    index = {
        "schemaVersion": 1,
        "kind": "preview-regional",
        "id": plan["id"],
        "status": "complete" if coverage["complete"] else "partial",
        "worldCreated": False,
        "plan": _reference(output, output / "plan.json"),
        "seed": plan["seed"],
        "blockBounds": plan["blockBounds"],
        "grid": plan["grid"],
        "globalGrid": plan["globalGrid"],
        "tiles": records,
        "coverage": coverage,
        "tileOutcomes": states,
        "sourceIdentity": (
            _source_identity(list(verified.values()))
            if verified
            else {"status": "unavailable"}
        ),
        "layers": layers or {},
        "renderOptions": plan.get(
            "renderOptions", {"mapDetails": "all", "uncertaintyOverlay": True}
        ),
        "observedSampleWindow": observed_window(list(verified.values())),
        "lastBatch": metrics,
        "components": {
            "sampling": "complete" if coverage["complete"] else "partial",
            "rendering": "complete" if layers else "not-requested",
            "minecraftExpectations": "not-requested",
            "captures": "not-requested",
        },
    }
    if viewer:
        index["viewer"] = viewer
    atomic_json(output / "preview.json", index)
    _report(output, index)
    return index


def execute_regional_preview(
    output,
    *,
    project,
    runner,
    max_tiles=1,
    workers=None,
    retry_failed=False,
    retry_interrupted=False,
    tile_ids=None,
):
    """Run at most one bounded batch, retaining every attempt and verified tile."""
    integer(max_tiles, "max_tiles", 1, MAX_PLANNED_TILES)
    output, project = Path(output).resolve(strict=True), Path(project).resolve(
        strict=True
    )
    plan = load_regional_plan(output)
    workers = plan["workers"] if workers is None else integer(workers, "workers", 1, 8)
    if (
        plan["codeIdentity"].get("status") != "complete"
        or code_identity(project, output) != plan["codeIdentity"]
    ):
        raise ValueError(
            "Production checkout identity changed or is unavailable; create a new plan"
        )
    lock, owner = _claim(output, plan, retry_interrupted)
    records, verified, outcomes = [], {}, {}
    try:
        _check_workers(output)
        planned = {tile["id"]: tile for tile in plan["tiles"]}
        if tile_ids is not None and (
            not tile_ids
            or any(value not in planned for value in tile_ids)
            or len(set(tile_ids)) != len(tile_ids)
        ):
            raise ValueError("Select distinct planned tile IDs")
        from preview_bundle import read_regional_preview

        old_index, _ = read_regional_preview(output)
        entry(old_index, "preview-regional")
        if old_index.get("id") != plan["id"] or old_index.get("plan") != _reference(
            output, output / "plan.json"
        ):
            raise ValueError("Regional index differs from the frozen plan")
        outcomes.update(old_index["tileOutcomes"])

        def accept(tile_id, request_path):
            if code_identity(project, output) != plan["codeIdentity"]:
                raise ValueError("Production checkout changed before tile publication")
            request = read_json(request_path)
            _match_request(request, plan, planned[tile_id])
            _, tile = verify_worker_result(request_path.parent, request)
            candidate = {
                "id": tile_id,
                "request": _reference(output, request_path),
                "workerResult": _reference(
                    output, request_path.parent / "worker-result.json"
                ),
            }
            _check_profiles(output, records + [candidate])
            _source_identity([*verified.values(), tile])
            if code_identity(project, output) != plan["codeIdentity"]:
                raise ValueError("Production checkout changed during tile verification")
            records.append(candidate)
            verified[tile_id] = tile

        for record in old_index["tiles"]:
            tile_id = record["id"]
            if tile_id not in planned or tile_id in verified:
                raise ValueError("Regional index has duplicate or unplanned tiles")
            request_path = verify_reference(output, record["request"])
            verify_reference(output, record["workerResult"])
            accept(tile_id, request_path)
            if records[-1] != record:
                raise ValueError("Regional index references another worker receipt")
        selected = []
        for tile_id in tile_ids or planned:
            if tile_id in verified:
                continue
            attempts_root = output / "tiles" / tile_id
            attempts = sorted(attempts_root.glob("attempt-*/request.json"))
            prior = None
            for request_path in attempts:
                if request_path.is_symlink() or request_path.parent.is_symlink():
                    raise ValueError("Redirected regional attempt")
                result_path = request_path.parent / "worker-result.json"
                if (
                    result_path.exists()
                    and read_json(result_path).get("status") == "complete"
                ):
                    if tile_id in verified:
                        raise ValueError(
                            "Multiple completed attempts for one regional tile"
                        )
                    accept(tile_id, request_path)
                else:
                    state_path = request_path.parent / "status.json"
                    state = (
                        read_json(state_path).get("status")
                        if state_path.exists()
                        else None
                    )
                    prior = (
                        "failed"
                        if result_path.exists() or state == "failed"
                        else None if state == "pending" else "interrupted"
                    )
            if tile_id in verified:
                continue
            if prior:
                outcomes[tile_id] = prior
                allowed = retry_failed if prior == "failed" else retry_interrupted
                if not allowed:
                    raise ValueError(
                        f"{tile_id} has a retained {prior} attempt; use --retry-{prior} explicitly"
                    )
            if len(selected) < max_tiles:
                selected.append(planned[tile_id])
        if not selected:
            if records == old_index["tiles"]:
                print(
                    json.dumps(
                        {
                            "preview": str(output / "preview.json"),
                            "status": old_index["status"],
                            "coverage": old_index["coverage"],
                            "skippedVerifiedTiles": len(verified),
                        }
                    )
                )
                return 0
            _render(
                output,
                plan,
                records,
                verified,
                outcomes,
                None,
                old_index.get("layers", {}),
            )
            return 0
        _publish(output, plan, records, verified, outcomes)
        batch_id = "batch-" + uuid.uuid4().hex
        batch_root = output / "batches" / batch_id
        filesystem_path(batch_root).mkdir(parents=True, exist_ok=False)
        task_paths = []
        for tile in selected:
            root = output / "tiles" / tile["id"] / ("attempt-" + uuid.uuid4().hex)
            filesystem_path(root / "inputs").mkdir(parents=True, exist_ok=False)
            request = {
                "schemaVersion": 1,
                "kind": "preview-request",
                "id": "attempt-" + uuid.uuid4().hex,
                "projectRoot": str(project),
                "scenario": str(output / plan["scenario"]["path"]),
                "scenarioSha256": plan["scenario"]["sha256"],
                "output": str(root),
                "dataDirectory": str(output / "runtime-data"),
                "codeIdentity": plan["codeIdentity"],
                "blocksPerPixel": plan["blocksPerPixel"],
                "layers": plan["layers"],
                "sourceProvenance": False,
                "blockBounds": tile["bounds"],
                "globalGrid": plan["globalGrid"],
                "sampleWindow": tile["sampleWindow"],
            }
            filesystem_path(root / "inputs/scenario.json").write_bytes(
                filesystem_path(output / plan["scenario"]["path"]).read_bytes()
            )
            atomic_json(root / "request.json", request)
            atomic_json(root / "status.json", {"status": "running", "batch": batch_id})
            task_paths.append((tile["id"], root / "request.json"))
        batch = {
            "schemaVersion": 1,
            "kind": "preview-batch-request",
            "id": batch_id,
            "output": str(batch_root),
            "projectRoot": str(project),
            "scenario": str(output / plan["scenario"]["path"]),
            "scenarioSha256": plan["scenario"]["sha256"],
            "dataDirectory": str(output / "runtime-data"),
            "workers": workers,
            "layers": plan["layers"],
            "codeIdentity": plan["codeIdentity"],
            "ownership": {"path": str(lock), "token": owner["token"]},
            "tasks": [{"request": str(path)} for _, path in task_paths],
        }
        atomic_json(batch_root / "request.json", batch)
        started = time.monotonic()
        stop, watcher_errors = threading.Event(), []

        def harvest():
            for tile_id, path in task_paths:
                receipt = path.parent / "worker-result.json"
                if (
                    tile_id not in verified
                    and receipt.exists()
                    and read_json(receipt).get("status") == "complete"
                ):
                    accept(tile_id, path)
                    _publish(output, plan, records, verified, outcomes)

        def watch():
            while not stop.wait(0.25):
                try:
                    harvest()
                except Exception as error:
                    watcher_errors.append(error)
                    return

        watcher = threading.Thread(
            target=watch, name="preview-receipt-publisher", daemon=True
        )
        watcher.start()
        code = None
        try:
            code = runner(batch_root / "request.json")
        finally:
            stop.set()
            watcher.join()
            harvest()
            for tile_id, path in task_paths:
                attempted = (path.parent / "task-started.json").exists() or (
                    path.parent / "worker-result.json"
                ).exists()
                status = (
                    "complete"
                    if tile_id in verified
                    else (
                        "interrupted"
                        if code is None
                        else "failed" if attempted else "pending"
                    )
                )
                outcomes[tile_id] = status
                atomic_json(
                    path.parent / "status.json", {"status": status, "batch": batch_id}
                )
            _publish(output, plan, records, verified, outcomes)
        if watcher_errors:
            raise watcher_errors[0]
        if code_identity(project, output) != plan["codeIdentity"]:
            raise ValueError("Production checkout changed during the regional batch")
        load_regional_plan(output)
        metrics = {
            "id": batch_id,
            "samplingAndLauncherWallTimeSeconds": time.monotonic() - started,
            "selectedTiles": len(task_paths),
            "attemptedTiles": sum(
                (path.parent / "task-started.json").exists()
                or (path.parent / "worker-result.json").exists()
                for _, path in task_paths
            ),
        }
        if (batch_root / "batch-result.json").exists():
            metrics["worker"] = read_json(batch_root / "batch-result.json")
        metrics["retainedBytesBeforeIndex"] = sum(
            path.stat().st_size
            for path in filesystem_path(output).rglob("*")
            if path.is_file()
        )
        _render(
            output,
            plan,
            records,
            verified,
            outcomes,
            metrics,
            old_index.get("layers", {}),
        )
        return code or (
            1 if any(tile["id"] not in verified for tile in selected) else 0
        )
    finally:
        if lock.exists() and read_json(lock).get("token") == owner["token"]:
            filesystem_path(lock).unlink()


def _render(output, plan, records, verified, outcomes, metrics, previous_layers=None):
    started = time.monotonic()
    layers = {}
    viewer = None
    if verified and plan["layers"]:
        from preview_layers import render_regional_layers

        root = output / "renders" / ("render-" + uuid.uuid4().hex)
        filesystem_path(root).mkdir(parents=True, exist_ok=False)
        atomic_json(
            root / "owner.json",
            {"schemaVersion": 1, "kind": "preview-derived-owner", "id": plan["id"]},
        )
        layers = _layer_records(
            render_regional_layers(
                list(verified.values()),
                root / "images",
                tuple(plan["layers"]),
                plan["blockBounds"],
                map_details=plan.get("renderOptions", {}).get("mapDetails", "all"),
                uncertainty_overlay=plan.get("renderOptions", {}).get(
                    "uncertaintyOverlay", True
                ),
            ),
            output,
        )
        viewer = write_viewer(
            output,
            plan["id"],
            list(verified.values()),
            layers,
            bounds=plan["blockBounds"],
            grid=plan["grid"],
            window=observed_window(list(verified.values())),
            evidence_root=output,
            asset_directory=(root.relative_to(output) / "viewer").as_posix(),
        )
    if metrics is not None:
        metrics["renderingWallTimeSeconds"] = time.monotonic() - started
        metrics["controllerWallTimeSeconds"] = (
            metrics["samplingAndLauncherWallTimeSeconds"]
            + metrics["renderingWallTimeSeconds"]
        )
        metrics["retainedBytesAfterRenderingBeforeIndex"] = sum(
            path.stat().st_size
            for path in filesystem_path(output).rglob("*")
            if path.is_file()
        )
    index = _publish(
        output,
        plan,
        records,
        verified,
        outcomes,
        layers=layers,
        metrics=metrics,
        viewer=viewer,
    )
    if plan.get("derivedOverviewRetention") == "current-only-v1":
        # Only a previous published overview carrying our ownership marker may
        # be released, after the replacement index and report are published.
        roots = {
            Path(value["image"]).parent.parent
            for value in (previous_layers or {}).values()
        }
        for relative in roots:
            if (
                len(relative.parts) != 2
                or relative.parts[0] != "renders"
                or not re.fullmatch(r"render-[0-9a-f]{32}", relative.parts[1])
            ):
                continue
            target = output / relative
            if (
                target.is_symlink()
                or (output / "renders").is_symlink()
                or not target.exists()
            ):
                continue
            if target.resolve() != target or not target.resolve().is_relative_to(
                output / "renders"
            ):
                raise ValueError("Previous overview directory was redirected")
            marker = target / "owner.json"
            if marker.is_file() and read_json(marker) == {
                "schemaVersion": 1,
                "kind": "preview-derived-owner",
                "id": plan["id"],
            }:
                shutil.rmtree(target)
    if metrics is not None:
        metrics["retainedBytesAfterOverviewReplacementBeforeFinalIndex"] = sum(
            path.stat().st_size
            for path in filesystem_path(output).rglob("*")
            if path.is_file()
        )
        index = _publish(
            output,
            plan,
            records,
            verified,
            outcomes,
            layers=layers,
            metrics=metrics,
            viewer=viewer,
        )
    print(
        json.dumps(
            {
                "preview": str(output / "preview.json"),
                "status": index["status"],
                "coverage": index["coverage"],
                "lastBatch": metrics,
            },
            allow_nan=False,
        )
    )


def execute_regional_render(
    source, output, layers, *, map_details="all", uncertainty_overlay=True
):
    from preview_bundle import read_regional_preview
    from preview_layers import render_regional_layers

    source, output = Path(source).resolve(strict=True), Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Render output must be a new directory: {output}")
    names = select_layers(layers)
    render_options(map_details, uncertainty_overlay)
    if not names:
        raise ValueError("Render requires at least one layer")
    parent_digest = digest(source / "preview.json")
    index, tiles = read_regional_preview(source)
    filesystem_path(output).mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    rendered = _layer_records(
        render_regional_layers(
            tiles,
            output / "images",
            names,
            index["blockBounds"],
            map_details=map_details,
            uncertainty_overlay=uncertainty_overlay,
        ),
        output,
    )
    viewer = write_viewer(
        output,
        "viewer-" + index["id"],
        tiles,
        rendered,
        bounds=index["blockBounds"],
        grid=index["grid"],
        coverage=index["coverage"],
        window=observed_window(tiles),
        evidence_root=source,
    )
    read_regional_preview(source)
    if digest(source / "preview.json") != parent_digest:
        raise ValueError("Parent regional preview changed during rendering")
    result = copy.deepcopy(index)
    result.update(
        kind="preview-render",
        id="render-" + uuid.uuid4().hex,
        status="complete",
        layers=rendered,
        viewer=viewer,
        parent={"id": index["id"], "path": str(source), "indexSha256": parent_digest},
        wallTimeSeconds=time.monotonic() - started,
        worldCreated=False,
        renderOptions={
            "mapDetails": map_details,
            "uncertaintyOverlay": uncertainty_overlay,
        },
        observedSampleWindow=observed_window(tiles),
    )
    result["components"]["rendering"] = "complete"
    # Producer references are relative to the parent bundle, while this derived
    # record is rooted at its own output. Pin that graph through parent instead.
    result.pop("plan", None)
    result.pop("tiles", None)
    atomic_json(output / "render.json", result)
    _report(output, result)
    print(
        json.dumps(
            {
                "render": str(output / "render.json"),
                "status": "complete",
                "layers": list(rendered),
            }
        )
    )
    return 0
