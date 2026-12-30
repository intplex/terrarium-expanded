"""Verified validation operations for verification."""

from __future__ import annotations

from pathlib import Path

from visualtest.maps.survey_png import _decode
from visualtest.previews.bundle import (
    digest,
    filesystem_path,
    integer,
    read_json,
    verify_reference,
)

from .input_profiles import (
    DIMENSION_RESOURCE,
    NOISE_RESOURCE,
    PROFILE_FIELDS,
)
from .paths import _safe_path
from .policy import PHASE, ROOT_FILES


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
