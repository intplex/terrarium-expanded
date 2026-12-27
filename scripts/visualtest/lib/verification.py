"""Explicit Minecraft verification orchestration and retained lifecycle evidence.

Scientific probes register here when implemented. Unavailable measurements
reject before world creation. The injectable registry is also the boundary
used by synthetic lifecycle tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
import json
from pathlib import Path
import re
import shutil
import sys
import time
import uuid
from typing import Any

from preview import atomic_json, code_identity
from preview_bundle import (
    _logical_path,
    digest,
    filesystem_path,
    integer,
    read_json,
    verify_reference,
)
from verification_inputs import (
    DIMENSION_RESOURCE,
    NOISE_RESOURCE,
    PROFILE_FIELDS,
    prepare_verification_inputs,
)
from map_retention import _no_links, _tree_files
from survey_png import _decode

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


def _safe_path(path):
    _no_links(filesystem_path(path))
    return Path(path)


def _files(path):
    for item in _tree_files(filesystem_path(path)):
        yield _logical_path(item)


def check_profile(project):
    properties = {}
    for line in (
        (Path(project) / "gradle.properties").read_text(encoding="utf-8").splitlines()
    ):
        key, separator, value = line.partition("=")
        if separator and not line.lstrip().startswith(("#", "!")):
            properties[key.strip()] = value.strip()
    expected = {
        "minecraft_version": "1.21.11",
        "fabric_loader_version": "0.18.5",
        "fabric_api_version": "0.141.3+1.21.11",
        "architectury_api_version": "19.0.1",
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


def _reference(root, path):
    return {"path": path.relative_to(root).as_posix(), "sha256": digest(path)}


def _stage_inputs(inputs, prepared, request):
    filesystem_path(inputs).mkdir()
    atomic_json(inputs / "scenario.json", prepared["scenario"])
    filesystem_path(inputs / "resolved-preset.json").write_bytes(
        prepared["presetBytes"]
    )
    # The dedicated runner has its own source cache policy. Retain original
    # configuration without duplicating mutable later cache copies.
    retained = prepared.get("retainedInputs", []) + [
        item
        for item in prepared.get("runtimeInputs", [])
        if item["path"].startswith("config/")
    ]
    total = 0
    for item in retained:
        target = inputs / item["path"]
        if not target.resolve().is_relative_to(inputs.resolve()):
            raise ValueError("Staged verification input escapes its output")
        source = _safe_path(item["source"])
        total += filesystem_path(source).stat().st_size
        if total > 64 * 1024 * 1024 or len(retained) > MAX_RETAINED_FILES:
            raise ValueError(
                "Retained verification inputs exceed their byte/file budget"
            )
        filesystem_path(target.parent).mkdir(parents=True, exist_ok=True)
        if filesystem_path(target).exists():
            raise ValueError("Duplicate staged verification input destination")
        shutil.copyfile(filesystem_path(source), filesystem_path(target))
        if digest(target) != item["sha256"]:
            raise ValueError("Required input bytes changed while staging")
    atomic_json(inputs / "verification-request.json", request)
    atomic_json(
        inputs / "derivation.json",
        {
            key: value
            for key, value in prepared.items()
            if key
            in ("parent", "changes", "inputHashes", "sourceIdentity", "previewCoverage")
        },
    )
    return [_reference(inputs.parent, path) for path in _files(inputs)]


def _retain(run, destination, output):
    """Copy only bounded durable evidence; keep original producer bytes intact."""
    run = _no_links(run)
    inventory = []
    total = 0
    candidates = [run / name for name in sorted(ROOT_FILES) if (run / name).is_file()]
    for name in ("configuration", "images", "logs", "verification"):
        if (run / name).exists():
            candidates.extend(_files(run / name))
    for path in candidates:
        _safe_path(path)
        relative = path.relative_to(run)
        if relative.as_posix() not in ROOT_FILES and relative.parts[0] not in (
            "configuration",
            "images",
            "logs",
            "verification",
        ):
            continue
        total += filesystem_path(path).stat().st_size
        if total > MAX_RETAINED_BYTES or len(inventory) >= MAX_RETAINED_FILES:
            raise ValueError(
                "Verification evidence exceeds the declared retention budget"
            )
        target = destination / relative
        filesystem_path(target.parent).mkdir(parents=True, exist_ok=True)
        before = digest(path)
        shutil.copyfile(filesystem_path(path), filesystem_path(target))
        if digest(path) != before or digest(target) != before:
            raise ValueError(f"Producer evidence changed during retention: {relative}")
        inventory.append(_reference(output, target))
    return inventory


def _identity(document, run_id, *, launch=False):
    if document.get("run_id" if launch else "runId") != run_id:
        raise ValueError("Verification producer run identity differs")
    if any(
        document.get(key) != "server" for key in ("requestedBackend", "resolvedBackend")
    ):
        raise ValueError("Verification requires the pinned dedicated-server backend")


def _footprint(receipt, prepared):
    bounds, halo = prepared["blockBounds"], prepared["haloChunks"]
    expected = {
        (x, z)
        for z in range(
            bounds["minZ"] // 16 - halo, (bounds["maxZExclusive"] - 1) // 16 + 1 + halo
        )
        for x in range(
            bounds["minX"] // 16 - halo, (bounds["maxXExclusive"] - 1) // 16 + 1 + halo
        )
    }
    footprint = receipt.get("footprint", {})
    chunks = footprint.get("chunks")
    if not isinstance(chunks, list) or len(chunks) != len(expected):
        raise ValueError("Verification is missing requested FULL chunks")
    actual = set()
    for chunk in chunks:
        x = integer(chunk.get("x"), "FULL chunk X", -(1 << 27), (1 << 27) - 1)
        z = integer(chunk.get("z"), "FULL chunk Z", -(1 << 27), (1 << 27) - 1)
        if (
            (x, z) in actual
            or chunk.get("complete") is not True
            or chunk.get("generation_failed") is not False
        ):
            raise ValueError(
                "Verification contains duplicate, failed or non-FULL chunks"
            )
        actual.add((x, z))
    if actual != expected or any(
        footprint.get(key) != value
        for key, value in (
            ("complete", True),
            ("requested_chunk_count", len(expected)),
            ("completed_chunk_count", len(expected)),
        )
    ):
        raise ValueError(
            "Verification FULL footprint differs from the selected bounds and halo"
        )


def _validate_observations(receipt, prepared, request, request_path, run_id):
    if (
        type(receipt.get("schemaVersion")) is not int
        or receipt.get("schemaVersion") != 1
        or receipt.get("kind") != "minecraft-verification-observations"
        or receipt.get("id") != request["id"]
        or receipt.get("runId") != run_id
        or receipt.get("requestSha256") != digest(request_path)
    ):
        raise ValueError(
            "Observation receipt differs from the pinned verification request"
        )
    if receipt.get("phase") != PHASE or receipt.get("ticketsHeld") is not True:
        raise ValueError(
            "Observation was not taken at the declared phase with tickets held"
        )
    if (
        receipt.get("blockBounds") != prepared["blockBounds"]
        or receipt.get("haloChunks") != prepared["haloChunks"]
    ):
        raise ValueError("Observation bounds or halo differ from the request")
    integer(receipt.get("tick"), "observation tick", 0, (1 << 63) - 1)
    integer(receipt.get("gameTime"), "observation game time", 0, (1 << 63) - 1)
    _footprint(receipt, prepared)
    if not isinstance(receipt.get("probes"), dict) or set(receipt["probes"]) != set(
        request["probes"]
    ):
        raise ValueError("Observer selection differs from the requested probes")


def _resources(run, receipt, prepared):
    resources = receipt.get("resources")
    if not isinstance(resources, list) or len(resources) != 2:
        raise ValueError("Missing active dimension and noise resource evidence")
    observed = {}
    for record in resources:
        resource = record.get("resource")
        if resource not in (DIMENSION_RESOURCE, NOISE_RESOURCE) or resource in observed:
            raise ValueError("Invalid or duplicate active registry resource")
        path = verify_reference(run, record)
        if (
            record.get("path") != "verification/resources" + resource
            or record.get("bytes") != filesystem_path(path).stat().st_size
        ):
            raise ValueError("Active registry resource path or byte length differs")
        observed[resource] = record["sha256"]
    profiles = prepared["inputHashes"].get("profiles", [])
    previous = profiles[0].get("resources", {}) if profiles else {}
    return [
        dict(
            resource=name,
            previewSha256=previous.get(name),
            minecraftSha256=sha,
            status=(
                "unavailable"
                if name not in previous
                else "matched"
                if sha == previous[name]
                else "different"
            ),
        )
        for name, sha in sorted(observed.items())
    ]


def _validate_map(run, manifest, bounds):
    render = read_json(run / "configuration/squaremap/render.json")
    width = bounds["maxXExclusive"] - bounds["minX"]
    height = bounds["maxZExclusive"] - bounds["minZ"]
    raster = render.get("raster", {})
    image = run / "images/surface.png"
    if (
        manifest.get("squaremap") != render
        or render.get("status") != "complete"
        or render.get("renderCompleted") is not True
        or render.get("preRenderSaveCompleted") is not True
        or any(
            render.get("bounds", {}).get(key) != value for key, value in bounds.items()
        )
        or raster.get("path") != "images/surface.png"
        or raster.get("complete") is not True
        or raster.get("width") != width
        or raster.get("height") != height
        or raster.get("coveredColumns") != width * height
        or raster.get("sha256") != digest(image)
    ):
        raise ValueError("Squaremap completion, bounds or raster identity differs")
    if filesystem_path(image).stat().st_size > 8 * 1024 * 1024:
        raise ValueError("Squaremap raster exceeds its bounded byte budget")
    actual_width, actual_height, rgba = _decode(filesystem_path(image).read_bytes())
    if (actual_width, actual_height) != (width, height) or any(
        alpha != 255 for alpha in rgba[3::4]
    ):
        raise ValueError(
            "Squaremap does not have exact opaque coverage of the scored bounds"
        )


def _validate_closed(run, prepared, scenario_path, request_path, run_id):
    records = {
        name: read_json(run / (name + ".json"), max_bytes=32 * 1024 * 1024)
        for name in (
            "manifest",
            "results",
            "launch-status",
            "shutdown",
            "saved-settings",
            "launch",
        )
    }
    for name, document in records.items():
        _identity(document, run_id, launch=name in ("launch-status", "launch"))
    request = read_json(request_path)
    configuration = records["launch"].get("verificationRuntimeConfiguration", {})
    installed = configuration.get("files")
    expected = request.get("runtimeConfiguration", [])
    if (
        configuration.get("requestSha256") != digest(request_path)
        or not isinstance(installed, list)
        or len(installed) != len(expected)
    ):
        raise ValueError(
            "Pre-JVM runtime configuration installation receipt is missing or differs"
        )
    for wanted, actual in zip(expected, installed, strict=True):
        if (
            any(
                actual.get(key) != wanted[key]
                for key in ("path", "destination", "sha256")
            )
            or actual.get("bytes")
            != filesystem_path(request_path.parent / wanted["path"]).stat().st_size
        ):
            raise ValueError(
                "Installed runtime configuration differs from the retained preview bytes"
            )
    manifest = records["manifest"]
    if manifest.get("requestedSeed") != prepared["scenario"]["seed"]:
        raise ValueError("Active seed differs from the retained preview")
    if manifest.get("scenarioSha256") != digest(scenario_path):
        raise ValueError(
            "Active scenario differs from the staged verification scenario"
        )
    if manifest.get("serverProperties") != prepared["scenario"]["serverProperties"]:
        raise ValueError("Active structure setting differs from the retained preview")
    resolved_path = run / "configuration/resolved-earth-preset.json"
    if read_json(resolved_path) != prepared["preset"] or manifest.get(
        "resolvedPresetSha256"
    ) != digest(resolved_path):
        raise ValueError(
            "Active Earth preset differs from the retained effective preset"
        )
    saved = records["saved-settings"]
    if (
        saved.get("verified") is not True
        or saved.get("savedWorld", {}).get("saved_seed") != prepared["scenario"]["seed"]
    ):
        raise ValueError(
            "Persisted settings verification is missing or has a different seed"
        )
    settings = prepared["settings"]
    active = manifest.get("world", {})
    expected_active = dict(
        dimension_min_y=settings["min_y"],
        dimension_height=settings["height"],
        resolved_max_mountain_y=settings["max_mountain_y"],
        biome_integration=settings["biome_integration"],
        resolved_biome_integration=settings["biome_integration"],
        generate_structures=settings["generate_structures"],
    )
    if any(active.get(key) != value for key, value in expected_active.items()):
        raise ValueError(
            "Active dimension, integration or generation settings differ from the preview"
        )
    expected_profile = {key: settings[key] for key in PROFILE_FIELDS}
    expected_profile.update(
        max_mountain_y=settings["requested_max_mountain_y"],
        biome_integration=settings["biome_integration"],
    )
    if any(
        active.get("profile_options", {}).get(key) != value
        for key, value in expected_profile.items()
    ):
        raise ValueError("Active Earth profile differs from the preview")
    saved_world = saved["savedWorld"]
    if saved_world.get("generate_structures") != settings["generate_structures"] or any(
        saved_world.get("profile_options", {}).get(key) != value
        for key, value in expected_profile.items()
    ):
        raise ValueError(
            "Persisted Earth profile or structure setting differs from the preview"
        )
    if (
        records["results"].get("status") != "passed"
        or manifest.get("status") != "passed"
        or records["launch-status"].get("status") != "success"
        or records["shutdown"].get("status") != "stopped"
        or manifest.get("liveSaveCompleted") is not True
        or manifest.get("serverClosedNormally") is not True
    ):
        raise ValueError(
            "World generation, map, save or shutdown did not complete successfully"
        )
    if not filesystem_path(run / "images/surface.png").is_file():
        raise ValueError("Required Squaremap evidence is missing")
    _validate_map(run, manifest, prepared["blockBounds"])
    for artifact in manifest.get("artifacts", []):
        relative = artifact.get("path")
        if not isinstance(relative, str):
            raise ValueError("Invalid producer artifact path")
        path = _safe_path(run / relative)
        if not path.resolve().is_relative_to(run.resolve()):
            raise ValueError("Producer artifact escapes its run")
        retained = relative in ROOT_FILES or Path(relative).parts[0] in (
            "configuration",
            "images",
            "logs",
            "verification",
        )
        if (
            retained
            and artifact.get("complete") is True
            and not filesystem_path(path).is_file()
        ):
            raise ValueError(f"Producer artifact is missing: {relative}")
        if filesystem_path(path).is_file() and artifact.get("complete") is True:
            if (
                artifact.get("sha256") != digest(path)
                or artifact.get("bytes") != filesystem_path(path).stat().st_size
            ):
                raise ValueError(
                    f"Producer artifact differs from its original hash: {relative}"
                )
    return records


def _write_report(output, index):
    rows = "".join(
        f"<tr><td>{escape(name)}</td><td>{escape(record['status'])}</td><td>"
        + (
            f'<a href="{escape(record["result"]["path"], quote=True)}">Result</a>'
            if "result" in record
            else ""
        )
        + " ".join(
            f'<a href="{escape(item["path"], quote=True)}">{escape(Path(item["path"]).name)}</a>'
            for item in record.get("evidence", [])
        )
        + "</td></tr>"
        for name, record in index["probes"].items()
    )
    failures = "".join(f"<li>{escape(message)}</li>" for message in index["failures"])
    links = "".join(
        f'<li><a href="{escape(item["path"], quote=True)}">{escape(item["path"])}</a></li>'
        for world in index["worlds"]
        for item in world.get("artifacts", [])
    )
    filesystem_path(output / "report.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Minecraft verification</title>'
        "<style>body{font:16px system-ui;max-width:72rem;margin:2rem auto;padding:1rem}td{padding:.4rem}</style>"
        f"<h1>Minecraft verification: {escape(index['status'])}</h1><p>{escape(index['id'])}</p>"
        "<p>Observed blocks, preview source samples and Squaremap have separate phases. "
        "Missing observations are unobserved. This runner does not certify geographic truth.</p>"
        f"<pre>{escape(json.dumps(index['cost'], indent=2))}</pre><table>{rows}</table><ul>{failures}</ul>"
        '<p><a href="verification.json">Lossless index</a></p>'
        "<p>Saved worlds and source cache bytes remain in disposable build directories. "
        "The pinned evidence below remains available after a build clean.</p>"
        f"<details><summary>Retained original evidence</summary><ul>{links}</ul></details></html>",
        encoding="utf-8",
    )


def _analyze_caves(output, retained, probe_dir, evidence, request, receipt, result):
    """Verify the immutable capture before deriving any geometric claims."""
    from cave_drainage import load_volume, write_analysis

    budget = request["caves"]
    if (
        type(evidence.get("schemaVersion")) is not int
        or evidence.get("schemaVersion") != 1
        or evidence.get("kind") != "cave-volume-evidence"
        or evidence.get("policyVersion") != "cave-volume-v1"
    ):
        raise ValueError("Unsupported cave voxel evidence")
    for key in (
        "blockBounds",
        "observedBounds",
        "haloChunks",
        "minY",
        "maxYExclusive",
        "voxelCount",
        "columnCount",
    ):
        if evidence.get(key) != budget[key]:
            raise ValueError(f"Cave capture differs from preflight: {key}")
    if any(evidence.get(key) != receipt[key] for key in ("tick", "gameTime")):
        raise ValueError("Cave capture clock differs from the common snapshot")
    reference = evidence.get("volume")
    if (
        not isinstance(reference, dict)
        or reference.get("path") != "verification/caves/volume.json.gz"
    ):
        raise ValueError("Cave capture requires its retained voxel runs")
    integer(
        reference.get("bytes"),
        "cave compressed bytes",
        1,
        budget["limits"]["maxCompressedBytes"],
    )
    integer(
        reference.get("decodedBytes"),
        "cave decoded bytes",
        1,
        budget["limits"]["maxDecodedBytes"],
    )
    path = verify_reference(retained, reference)
    if filesystem_path(path).stat().st_size != reference["bytes"]:
        raise ValueError("Cave compressed length differs from its receipt")
    volume = load_volume(
        path,
        expected_sha256=reference["sha256"],
        expected_bounds=budget["blockBounds"],
        expected_tick=receipt["tick"],
    )
    if volume.decoded_bytes != reference["decodedBytes"]:
        raise ValueError("Cave decoded length differs from its receipt")
    for key in ("blockBounds", "observedBounds", "haloChunks", "minY", "maxYExclusive"):
        if volume.metadata.get(key) != budget[key]:
            raise ValueError(f"Cave voxel header differs from preflight: {key}")
    if volume.metadata.get("gameTime") != receipt["gameTime"]:
        raise ValueError("Cave voxel game time differs from the common snapshot")
    voxel_reference = _reference(output, path)
    analysis = write_analysis(volume, probe_dir, voxel_reference=voxel_reference)
    links = [voxel_reference]
    for item in analysis.get("evidence", []):
        derived = verify_reference(probe_dir, item)
        links.append(_reference(output, derived))
    result.update(
        status="partial" if analysis["status"] == "incomplete" else "complete",
        policyVersion=analysis["policyVersion"],
        outcome=analysis["outcome"],
        counts=analysis["counts"],
        findings=analysis["findings"],
        search=analysis["search"],
        pathReplay=analysis["pathReplay"],
        interpretation=analysis["interpretation"],
        evidence=result["evidence"] + links,
        fields={
            "bedStatus": {"units": "classification"},
            "routeObserved": {"units": "boolean"},
            "mappedWaterSurfaceY": {"units": "block-Y"},
            "effectiveSolidTopY": {"units": "block-Y"},
        },
    )
    result["policy"] = dict(
        result["policy"],
        caveGeometry="Face-adjacent air and plain water with empty collision only; bounded geometric connectivity does not establish flow, water loss, generation phase or global containment.",
        initialHead="min(observed surface source Y, mapped head Y)",
        headPropagation="Lower at mapped water surfaces; dry roofs limit local passage only.",
    )
    result["observations"] = [
        dict(
            column,
            recordType="cave-path",
            worldId=result["worldId"],
            phase=result["phase"],
            clock=result["clock"],
            evidence=links,
        )
        for column in analysis["columns"]
    ]


def _execute_single(
    project,
    source,
    output,
    bounds,
    *,
    probes,
    halo_chunks=2,
    fluid_ticks=0,
    eula,
    launch,
    registry=None,
    _prepared=None,
    _identifier=None,
    _role="primary",
):
    selected = select_probes(probes, registry=registry, fluid_ticks=fluid_ticks)
    project, source, output = (
        Path(project).resolve(),
        Path(source).resolve(),
        Path(output).resolve(),
    )
    if source.is_file() and source.name == "preview.json":
        source = source.parent
    check_profile(project)
    if (
        filesystem_path(output).exists()
        or output.is_relative_to(source)
        or source.is_relative_to(output)
    ):
        raise ValueError(
            "Verification output must be a new directory separate from its parent"
        )
    prepared = _prepared or prepare_verification_inputs(
        source, bounds, halo_chunks=halo_chunks, project=project
    )
    for spec in selected:
        if prepared["cost"]["scoredColumns"] > spec.max_columns:
            raise ValueError(
                f"Selection exceeds {spec.id} column budget ({spec.max_columns})"
            )
    cave_budget = None
    if "caves" in probes:
        from cave_drainage import preflight

        cave_budget = preflight(
            prepared["blockBounds"],
            halo_chunks,
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
        )
    aquifer_budget = None
    if "aquifers" in probes:
        from aquifer_behavior import preflight

        aquifer_budget = preflight(
            prepared["blockBounds"],
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
        )
    vegetation_budget = None
    if "vegetation" in probes:
        from vegetation import preflight

        vegetation_budget = preflight(
            prepared["blockBounds"],
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
        )
    water_budget = None
    if "water-placement" in probes:
        from water_placement import preflight

        water_budget = preflight(
            prepared["blockBounds"],
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
        )
    fluid_budget = None
    if "fluid-updates" in probes:
        from fluid_updates import preflight

        fluid_budget = preflight(
            prepared["blockBounds"],
            prepared["settings"]["min_y"],
            prepared["settings"]["min_y"] + prepared["settings"]["height"],
            halo_chunks=halo_chunks,
        )
    accepted_eula(eula)
    identifier = _identifier or "verify-" + uuid.uuid4().hex
    run_id = identifier + "-" + _role
    request: dict[str, Any] = dict(
        schemaVersion=1,
        kind="minecraft-verification-request",
        id=identifier,
        blockBounds=prepared["blockBounds"],
        haloChunks=halo_chunks,
        probes=list(probes),
        fluidTicks=fluid_ticks,
        runtimeConfiguration=[
            dict(path=item["path"], destination=item["path"], sha256=item["sha256"])
            for item in prepared.get("runtimeInputs", [])
            if item["path"].startswith("config/")
        ],
    )
    if any(spec.test_only for spec in selected):
        request["testOnly"] = True
    if cave_budget is not None:
        request["caves"] = cave_budget
    if aquifer_budget is not None:
        request["aquifers"] = aquifer_budget
    if vegetation_budget is not None:
        request["vegetation"] = vegetation_budget
    if water_budget is not None:
        request["waterPlacement"] = water_budget
    if fluid_budget is not None:
        request["fluidUpdates"] = fluid_budget
    if "structures" in probes:
        request["structures"] = {
            "generateStructures": prepared["settings"]["generate_structures"],
            "villages": prepared["settings"]["generation"]["villages"],
        }
    cost: dict[str, Any] = dict(
        prepared["cost"],
        expectedWorldCount=1,
        tickBudget=fluid_ticks,
        additionalGeneration="Minecraft also generates spawn and dependency chunks; scored columns exclude halo.",
    )
    if cave_budget is not None:
        cost["caves"] = cave_budget
    if vegetation_budget is not None:
        cost["vegetation"] = vegetation_budget
    if water_budget is not None:
        cost["waterPlacement"] = water_budget
    if fluid_budget is not None:
        cost["fluidUpdates"] = fluid_budget
        cost["additionalSimulationSecondsAt20Tps"] = fluid_ticks / 20
    print(json.dumps(dict(verification=identifier, cost=cost)), file=sys.stderr)
    filesystem_path(output).mkdir(parents=True, exist_ok=False)
    inputs = output / "inputs"
    scenario_path = inputs / "scenario.json"
    request_path = inputs / "verification-request.json"
    started = time.monotonic()
    index: dict[str, Any] = dict(
        schemaVersion=1,
        kind="terrain-verification",
        id=identifier,
        status="failed",
        parent=prepared["parent"],
        seed=prepared["scenario"]["seed"],
        blockBounds=prepared["blockBounds"],
        haloChunks=halo_chunks,
        inputHashes=prepared["inputHashes"],
        cost=cost,
        changes=prepared["changes"],
        previewCoverage=prepared.get("previewCoverage", {}),
        probes={name: {"status": "not-requested"} for name in PROBE_IDS},
        worlds=[],
        failures=[],
        policy={
            "measurementPhase": PHASE,
            "missingPreviewSamples": "unmatched",
            "sourceReplay": "not-requested",
            "screenshots": "not-requested",
            "liveReview": "not-requested",
        },
    )
    for name in probes:
        index["probes"][name] = {"status": "failed"}
    world: dict[str, Any] = dict(
        id=run_id,
        role=_role,
        status="failed",
        artifacts=[],
        runtimePath=str(project / "build/visual-tests" / run_id),
    )
    index["worlds"].append(world)
    atomic_json(
        output / "status.json",
        dict(
            schemaVersion=1,
            kind="verification-attempt-status",
            id=identifier,
            status="partial",
            reason="Verification has not finalized; it may still be running or interrupted.",
            runId=run_id,
            runtimePath=world["runtimePath"],
        ),
    )
    code = 1
    try:
        index["inputArtifacts"] = _stage_inputs(inputs, prepared, request)
        index["runtimeCodeIdentity"] = code_identity(project, excluded=output)
        # Re-read linked inputs after staging, before allowing any world creation.
        current = prepare_verification_inputs(
            source, bounds, halo_chunks=halo_chunks, project=project
        )
        if (
            current["inputHashes"] != prepared["inputHashes"]
            or current["parent"] != prepared["parent"]
        ):
            raise ValueError("Parent preview inputs changed before verification")
        code, run = launch(scenario_path, request_path, run_id)
        world["exitCode"] = code
        run = _safe_path(run)
        if not filesystem_path(run).is_dir():
            raise ValueError(
                f"Minecraft launcher exited {code}; no owned server run was created. Full launcher logs remain under build/visual-test-config/command-logs/."
            )
        run = run.resolve(strict=True)
        expected_run = project / "build/visual-tests" / run_id
        if run != expected_run.resolve():
            raise ValueError(
                "Launcher returned a directory outside the fresh owned run"
            )
        world["artifacts"] = _retain(run, output / "worlds" / run_id, output)
        retained = output / "worlds" / run_id
        if filesystem_path(retained / "results.json").is_file():
            original = read_json(retained / "results.json", max_bytes=32 * 1024 * 1024)
            world["producerStatus"] = original.get("status", "unavailable")
            failure = original.get("failure", {}).get("message") or original.get(
                "finalizationFailure"
            )
            if isinstance(failure, str):
                index["failures"].append(failure[:4096])
        receipt = read_json(
            retained / "verification-observations.json", max_bytes=32 * 1024 * 1024
        )
        _validate_observations(receipt, prepared, request, request_path, run_id)
        for name in probes:
            record = receipt["probes"][name]
            if not isinstance(record, dict) or record.get("status") not in (
                "complete",
                "partial",
                "failed",
            ):
                raise ValueError(f"Invalid observer outcome for {name}")
            if (
                record.get("phase") != PHASE
                or record.get("tick") != receipt["tick"]
                or record.get("gameTime") != receipt["gameTime"]
            ):
                raise ValueError(
                    f"Observer {name} clock or phase differs from common snapshot"
                )
            if record["status"] == "complete" and not isinstance(
                record.get("evidence"), dict
            ):
                raise ValueError(f"Observer {name} omitted its measurement evidence")
            result: dict[str, Any] = dict(
                schemaVersion=1,
                kind="terrain-probe-result",
                id=identifier + ":" + name,
                probe=name,
                status=record["status"],
                worldId=run_id,
                phase=PHASE,
                clock={"tick": receipt["tick"], "gameTime": receipt["gameTime"]},
                blockBounds=prepared["blockBounds"],
                inputHashes=prepared["inputHashes"],
                policy=index["policy"],
                fields={},
                observations=[],
                findings=record.get("evidence", {}),
                counts={
                    "valid": 0,
                    "excluded": prepared["cost"]["scoredColumns"],
                    "denominator": "block positions; lifecycle observers do not measure columns",
                },
                evidence=[
                    _reference(output, retained / "verification-observations.json")
                ],
            )
            if "error" in record:
                result["error"] = record["error"]
            probe_dir = output / "probes" / name
            filesystem_path(probe_dir).mkdir(parents=True)
            if name == "caves" and record["status"] == "complete":
                _analyze_caves(
                    output,
                    retained,
                    probe_dir,
                    record["evidence"],
                    request,
                    receipt,
                    result,
                )
            if name in ("vegetation", "structures") and record["status"] == "complete":
                if name == "vegetation":
                    from vegetation import write_analysis
                else:
                    from structures import write_analysis

                write_analysis(
                    output,
                    retained,
                    probe_dir,
                    record["evidence"],
                    request,
                    receipt,
                    result,
                )
            if name == "fluid-updates" and record["status"] in ("complete", "partial"):
                from fluid_updates import write_analysis

                write_analysis(
                    output,
                    retained,
                    probe_dir,
                    record["evidence"],
                    request,
                    receipt,
                    result,
                )
            if name == "water-placement" and record["status"] == "complete":
                from water_placement import write_analysis

                write_analysis(
                    output,
                    retained,
                    probe_dir,
                    record["evidence"],
                    request,
                    receipt,
                    result,
                    prepared=prepared,
                    source=source,
                )
            atomic_json(probe_dir / "result.json", result)
            index["probes"][name] = {
                "status": result["status"],
                "result": _reference(output, probe_dir / "result.json"),
            }
            if name in ("water-placement", "caves", "vegetation", "structures", "fluid-updates"):
                index["probes"][name]["evidence"] = result["evidence"]
        index["registryResourceComparison"] = _resources(retained, receipt, prepared)
        records = _validate_closed(
            retained, prepared, scenario_path, request_path, run_id
        )
        index["observedRuntime"] = records["manifest"].get(
            "runtime", {"unavailable": True}
        )
        index["sourceObservations"] = {
            "preview": prepared.get("sourceIdentity", {"unavailable": True}),
            "minecraft": records["manifest"].get(
                "comparabilityIdentity", {"unavailable": True}
            ),
            "equalityEstablished": False,
            "reason": "Generation read sets and mutable source caches do not establish identical consumed bytes.",
        }
        index["observationClocks"] = {
            "blocks": {
                "phase": PHASE,
                "tick": receipt["tick"],
                "gameTime": receipt["gameTime"],
            },
            "sourceReplay": {"status": "not-requested"},
            "maps": {
                key: records["manifest"].get("squaremap", {}).get(key)
                for key in (
                    "startServerTick",
                    "renderEndServerTick",
                    "writeBarrierServerTick",
                    "endServerTick",
                )
            },
            "save": {
                "completedTick": records["manifest"].get("saveCompletedTick"),
                "verifiedAt": records["saved-settings"].get("verifiedAt"),
            },
            "shutdown": {
                "tick": records["shutdown"].get("stoppedTick"),
                "at": records["shutdown"].get("stoppedAt"),
            },
        }
        if code:
            raise ValueError(f"Minecraft launcher failed with exit code {code}")
        current = prepare_verification_inputs(
            source, bounds, halo_chunks=halo_chunks, project=project
        )
        if (
            current["inputHashes"] != prepared["inputHashes"]
            or current["parent"] != prepared["parent"]
        ):
            raise ValueError("Parent preview inputs changed during verification")
        world["status"] = "complete"
        if receipt.get("status") != "complete" or any(
            index["probes"][name]["status"] != "complete" for name in probes
        ):
            raise ValueError("One or more requested observations failed or are partial")
        index["status"] = "complete"
        code = 0
    except KeyboardInterrupt:
        index["failures"].append(
            "Verification interrupted; inspect the owning process before retrying"
        )
        code = 130
    except Exception as error:
        index["failures"].append(str(error))
        code = code or 1
    finally:
        for name in probes:
            if "result" in index["probes"][name]:
                continue
            result = dict(
                schemaVersion=1,
                kind="terrain-probe-result",
                id=identifier + ":" + name,
                probe=name,
                status="failed",
                fields={},
                observations=[],
                findings={},
                counts={
                    "valid": 0,
                    "excluded": prepared["cost"]["scoredColumns"],
                    "denominator": "requested columns; no observation received",
                },
                error="; ".join(index["failures"]) or "Observation was not received",
            )
            probe_dir = output / "probes" / name
            result.update(
                blockBounds=prepared["blockBounds"],
                inputHashes=prepared["inputHashes"],
                policy=index["policy"],
                phase="not-observed",
                clock=None,
            )
            filesystem_path(probe_dir).mkdir(parents=True, exist_ok=True)
            atomic_json(probe_dir / "result.json", result)
            index["probes"][name] = {
                "status": "failed",
                "result": _reference(output, probe_dir / "result.json"),
            }
        index["wallTimeSeconds"] = time.monotonic() - started
        index["components"] = {
            "measurements": (
                "complete"
                if all(index["probes"][name]["status"] == "complete" for name in probes)
                else "failed"
            ),
            "worldLifecycle": world["status"],
        }
        _write_report(output, index)
        atomic_json(output / "verification.json", index)
        atomic_json(
            output / "status.json",
            dict(
                schemaVersion=1,
                kind="verification-attempt-status",
                id=identifier,
                status=index["status"],
                failures=index["failures"],
                runId=run_id,
                runtimePath=world["runtimePath"],
            ),
        )
    print(
        json.dumps(
            dict(
                verification=str(output / "verification.json"),
                status=index["status"],
                failures=index["failures"],
            )
        )
    )
    return code


def execute_verification(
    project,
    source,
    output,
    bounds,
    *,
    probes,
    halo_chunks=2,
    fluid_ticks=0,
    eula,
    launch,
    registry=None,
):
    """Keep ordinary verification single-world; aquifers explicitly opts into a pair."""
    select_probes(probes, registry=registry, fluid_ticks=fluid_ticks)
    if "aquifers" in probes:
        from verification_aquifers import execute_pair

        return execute_pair(
            project,
            source,
            output,
            bounds,
            probes=probes,
            halo_chunks=halo_chunks,
            fluid_ticks=fluid_ticks,
            eula=eula,
            launch=launch,
            registry=registry,
        )
    return _execute_single(
        project,
        source,
        output,
        bounds,
        probes=probes,
        halo_chunks=halo_chunks,
        fluid_ticks=fluid_ticks,
        eula=eula,
        launch=launch,
        registry=registry,
    )
