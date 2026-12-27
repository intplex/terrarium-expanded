"""Sequential, fresh-world aquifer experiments on retained preview inputs."""

from __future__ import annotations

import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import time
import uuid
from typing import Any

from preview import atomic_json
from preview_bundle import SHA256, digest, filesystem_path, read_json, verify_reference
from verification_inputs import pack_tree_digest

PRESET_PATH = "data/terrarium_expanded/worldgen/world_preset/earth.json"
PATCH_PATH = (
    "/dimensions/minecraft:overworld/generator/biome_source/generation/aquifers"
)


def derive_control(primary):
    """Invert exactly one effective preset field, preserving every other input."""
    control = deepcopy(primary)
    generation = control["preset"]["dimensions"]["minecraft:overworld"]["generator"][
        "biome_source"
    ]["generation"]
    if type(generation.get("aquifers")) is not bool:
        raise ValueError(
            "Aquifer experiment requires an explicit effective aquifer toggle"
        )
    before = generation["aquifers"]
    generation["aquifers"] = not before
    control["settings"]["generation"]["aquifers"] = not before
    control["presetBytes"] = (
        json.dumps(control["preset"], indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    patch = {"op": "replace", "path": PATCH_PATH, "before": before, "after": not before}
    control["changes"] = control["changes"] + [patch]
    return control, patch


def _rebase(reference, prefix):
    return dict(reference, path=(Path(prefix) / reference["path"]).as_posix())


def _canonical_pack_order(manifest, order):
    """Bind Loom's per-launch common-pack name to its verified resource bytes."""
    runtime = manifest.get("runtime", {})
    fingerprints = {
        entry["id"]: entry for entry in runtime.get("contentFingerprints", [])
    }
    aliases = {}
    for mod in runtime.get("mods", []):
        if (
            mod.get("generated_terrarium_common_container") is not True
            or mod.get("allowed") is not True
        ):
            continue
        fingerprint = fingerprints.get(mod["id"], {})
        if fingerprint.get(
            "canonical_id"
        ) != "terrarium-common-development" or not SHA256.fullmatch(
            str(fingerprint.get("code_resources_sha256", ""))
        ):
            raise ValueError(
                "Generated common pack lacks verified code and resource bytes"
            )
        aliases[mod["id"]] = "terrarium-common-development"
    return [aliases.get(identifier, identifier) for identifier in order]


def _identity(retained, prepared, receipt, source_inventory):
    """Audit staged, installed, active and saved pack identities before comparing."""
    import verification as runner

    manifest = read_json(retained / "manifest.json", max_bytes=32 * 1024 * 1024)
    saved = read_json(retained / "saved-settings.json")
    configuration = read_json(retained / "configuration/source-identity.json")
    if manifest.get("configurationSource") != configuration:
        raise ValueError("Manifest and retained pack configuration differ")
    packs, installed = configuration.get("packs"), manifest.get("installedWorldPacks")
    if (
        not isinstance(packs, list)
        or not packs
        or not isinstance(installed, list)
        or len(packs) != len(installed)
    ):
        raise ValueError("Missing staged or installed pack identity")
    pack_files = []
    for staged, actual in zip(packs, installed, strict=True):
        if (
            staged.get("id") != "server-earth"
            or staged.get("path") != "configuration/datapack/server-earth"
        ):
            raise ValueError("Unsupported aquifer experiment pack")
        root = runner._safe_path(retained / staged["path"])
        sha = pack_tree_digest(filesystem_path(root))
        if (
            staged.get("sha256") != sha
            or actual.get("id") != staged["id"]
            or actual.get("sha256") != sha
        ):
            raise ValueError("Staged and installed pack bytes differ")
        if read_json(root / PRESET_PATH) != prepared["preset"] or digest(
            root / PRESET_PATH
        ) != digest(retained / "configuration/resolved-earth-preset.json"):
            raise ValueError(
                "Staged pack preset differs from the expected resolved preset"
            )
        pack_files.append(
            {
                "id": staged["enabled_id"],
                "files": {
                    path.relative_to(root).as_posix(): digest(path)
                    for path in runner._files(root)
                },
            }
        )
    active_order = [
        item["id"] for item in manifest.get("world", {}).get("loaded_packs", [])
    ]
    if (
        not active_order
        or saved.get("savedWorld", {}).get("enabled_packs") != active_order
        or [value for value in active_order if value.startswith("file/")]
        != [item["id"] for item in pack_files]
    ):
        raise ValueError("Active, saved and staged pack order differs")
    comparable = manifest.get("comparabilityIdentity", {})
    runtime = {
        key: comparable.get(key)
        for key in ("runtime", "javaVersion", "javaVendor", "mappingRecoveryAssets")
    }
    if any(value is None for value in runtime.values()):
        raise ValueError("Missing observed runtime or recovery resource identity")
    runtime["loadedPackOrder"] = _canonical_pack_order(manifest, active_order)
    runtime["packOrderPolicy"] = (
        "Only Loom common-container IDs with verified marker, loaded-code origin and code/resource fingerprints are canonicalized; raw active and saved orders remain retained."
    )
    return {
        "seed": manifest["world"].get("actual_seed"),
        "preset": read_json(retained / "configuration/resolved-earth-preset.json"),
        "runtime": runtime,
        "sourceIdentity": source_inventory,
        "packs": pack_files,
        "footprint": receipt["footprint"],
        "region": read_json(retained / "scenario.json")["region"],
        "resources": {
            item["resource"]: item["sha256"] for item in receipt["resources"]
        },
    }


def _load_capture(attempt, prepared):
    import aquifer_behavior as aquifers
    import verification as runner

    index = read_json(attempt / "verification.json")
    retained = attempt / "worlds" / index["worlds"][0]["id"]
    receipt = read_json(
        retained / "verification-observations.json", max_bytes=32 * 1024 * 1024
    )
    evidence = receipt["probes"]["aquifers"]["evidence"]
    request = read_json(attempt / "inputs/verification-request.json")
    observation = aquifers.load_evidence(retained, evidence, request, receipt)
    generation = prepared["settings"]["generation"]
    expected_mode = (
        "off"
        if not generation["aquifers"]
        else "water_and_lava"
        if generation["lava_aquifers"]
        else "water_only"
    )
    manifest = read_json(retained / "manifest.json", max_bytes=32 * 1024 * 1024)
    saved = read_json(retained / "saved-settings.json")
    if any(
        mode != expected_mode
        for mode in (
            observation.get("effectiveMode"),
            manifest.get("world", {}).get("aquifer_mode"),
            saved.get("savedWorld", {}).get("aquifer_mode"),
        )
    ):
        raise ValueError("Observed, active or persisted effective aquifer mode differs")
    inventories = {}
    for name, filename in (
        ("generation", "source-inventory.json"),
        ("model", "model-source-inventory.json"),
    ):
        ref = evidence.get(
            "sourceInventory" if name == "generation" else "modelSourceInventory"
        )
        if (
            not isinstance(ref, dict)
            or ref.get("path") != "verification/aquifers/" + filename
        ):
            raise ValueError("Aquifer capture is missing consumed source identity")
        inventory_path = verify_reference(retained, ref)
        if filesystem_path(inventory_path).stat().st_size != ref.get("bytes"):
            raise ValueError("Aquifer inventory byte length differs")
        inventories[name] = read_json(inventory_path, max_bytes=32 * 1024 * 1024)
    return (
        observation,
        _identity(retained, prepared, receipt, inventories),
        runner._reference(
            attempt.parent.parent, verify_reference(retained, evidence["columns"])
        ),
    )


def _publish_analysis(output, index, primary, captures):
    import aquifer_behavior as aquifers
    import verification as runner

    probe_dir = output / "probes/aquifers"
    filesystem_path(probe_dir).mkdir(parents=True)
    analysis = aquifers.write_analysis(
        captures[0][0],
        captures[1][0],
        probe_dir,
        primary_identity=captures[0][1],
        control_identity=captures[1][1],
    )
    links = [captures[0][2], captures[1][2]] + [
        _rebase(ref, "probes/aquifers") for ref in analysis.get("evidence", [])
    ]
    clock = {key: captures[0][0][key] for key in ("tick", "gameTime")}
    result: dict[str, Any] = dict(
        analysis,
        schemaVersion=1,
        kind="terrain-probe-result",
        id=index["id"] + ":aquifers",
        probe="aquifers",
        worldId=index["worlds"][0]["id"],
        worlds=[world["id"] for world in index["worlds"]],
        blockBounds=primary["blockBounds"],
        phase=runner.PHASE,
        clock=clock,
        inputHashes=primary["inputHashes"],
        evidence=links,
        configuredGeneration={
            "primary": primary["settings"]["generation"],
            "control": derive_control(primary)[0]["settings"]["generation"],
        },
    )
    fields = result.get("fields", {})
    result["observations"] = [
        dict(
            x=row["x"],
            z=row["z"],
            recordType="aquifer-observation",
            worldId=index["worlds"][0]["id"],
            phase=runner.PHASE,
            clock=clock,
            values={name: row.get(name) for name in fields},
            evidence=links[:4],
            details={
                "controlWorldId": index["worlds"][1]["id"],
                "controlClock": {
                    key: captures[1][0][key] for key in ("tick", "gameTime")
                },
                "validCells": row["validCells"],
                "excludedCells": row["excludedCells"],
            },
        )
        for row in analysis.get("observations", [])
    ]
    atomic_json(probe_dir / "result.json", result)
    index["probes"]["aquifers"] = {
        "status": result["status"],
        "result": runner._reference(output, probe_dir / "result.json"),
        "evidence": links,
    }


def _finalize(output, index, primary, probes, patch, started):
    import aquifer_behavior as aquifers
    import verification as runner

    if "result" not in index["probes"]["aquifers"]:
        probe_dir = output / "probes/aquifers"
        filesystem_path(probe_dir).mkdir(parents=True, exist_ok=True)
        atomic_json(
            probe_dir / "result.json",
            dict(
                schemaVersion=1,
                kind="terrain-probe-result",
                id=index["id"] + ":aquifers",
                probe="aquifers",
                status="failed",
                controlled=False,
                worlds=[world["id"] for world in index["worlds"]],
                blockBounds=primary["blockBounds"],
                direction="enabled-minus-disabled",
                expectedPatch=patch,
                modes={
                    "primary": aquifers.effective_mode(primary["preset"]),
                    "control": aquifers.effective_mode(
                        derive_control(primary)[0]["preset"]
                    ),
                },
                configuredGeneration={
                    "primary": primary["settings"]["generation"],
                    "control": derive_control(primary)[0]["settings"]["generation"],
                },
                fields={},
                observations=[],
                counts={
                    "valid": 0,
                    "excluded": primary["cost"]["scoredColumns"],
                    "denominator": "requested columns; paired observation unavailable",
                },
                error="; ".join(index["failures"]),
            ),
        )
        index["probes"]["aquifers"]["result"] = runner._reference(
            output, probe_dir / "result.json"
        )
    index["components"] = {
        "worldLifecycle": (
            "complete"
            if all(world["status"] == "complete" for world in index["worlds"])
            else "failed"
        ),
        "measurements": (
            "complete"
            if all(index["probes"][name]["status"] == "complete" for name in probes)
            else "failed"
        ),
    }
    index["wallTimeSeconds"] = time.monotonic() - started
    runner._write_report(output, index)
    atomic_json(output / "verification.json", index)
    atomic_json(
        output / "status.json",
        dict(
            schemaVersion=1,
            kind="verification-attempt-status",
            id=index["id"],
            status=index["status"],
            worlds=index["worlds"],
            failures=index["failures"],
        ),
    )


def _publish_primary_probe(output, attempt, name, record):
    """Publish derived links at the experiment root; preserve original attempts."""
    import verification as runner

    record = deepcopy(record)
    if "result" not in record:
        return record
    original = read_json(
        verify_reference(attempt, record["result"]), max_bytes=32 * 1024 * 1024
    )
    destination = output / "probes" / name / "result.json"
    filesystem_path(destination.parent).mkdir(parents=True, exist_ok=True)
    replacements = {}
    if name == "caves":
        for ref in original.get("evidence", []):
            if ref["path"] != "probes/caves/paths.json":
                continue
            paths = read_json(
                verify_reference(attempt, ref), max_bytes=32 * 1024 * 1024
            )
            if "volume" in paths:
                verify_reference(attempt, paths["volume"])
                paths["volume"] = _rebase(paths["volume"], "attempts/primary")
            target = destination.parent / "paths.json"
            atomic_json(target, paths)
            replacements[ref["path"]] = runner._reference(output, target)

    def relocate(ref):
        return replacements.get(ref["path"], _rebase(ref, "attempts/primary"))

    original["evidence"] = [relocate(ref) for ref in original.get("evidence", [])]
    if name == "vegetation":
        if "columns" in original:
            original["columns"] = relocate(original["columns"])
        if "maps" in original:
            original["maps"] = [relocate(ref) for ref in original["maps"]]
    if name == "structures":
        for key in ("startRecords", "monumentConfiguration"):
            if key in original:
                original[key] = relocate(original[key])
        if "maps" in original:
            original["maps"] = [relocate(ref) for ref in original["maps"]]
    if name == "fluid-updates":
        if "snapshots" in original:
            original["snapshots"] = {
                label: relocate(ref) for label, ref in original["snapshots"].items()
            }
        for key in ("changes", "map"):
            if key in original:
                original[key] = relocate(original[key])
        if "maps" in original:
            original["maps"] = [relocate(ref) for ref in original["maps"]]
    for observation in original.get("observations", []):
        observation["evidence"] = [
            relocate(ref) for ref in observation.get("evidence", [])
        ]
    atomic_json(destination, original)
    record["result"] = runner._reference(output, destination)
    if "evidence" in record:
        record["evidence"] = [relocate(ref) for ref in record["evidence"]]
    return record


def execute_pair(
    project,
    source,
    output,
    bounds,
    *,
    probes,
    halo_chunks,
    fluid_ticks,
    eula,
    launch,
    registry=None,
):
    import aquifer_behavior as aquifers
    import verification as runner

    selected = runner.select_probes(probes, registry=registry, fluid_ticks=fluid_ticks)
    project, source, output = (
        Path(project).resolve(),
        Path(source).resolve(),
        Path(output).resolve(),
    )
    if source.is_file() and source.name == "preview.json":
        source = source.parent
    runner.check_profile(project)
    if (
        filesystem_path(output).exists()
        or output.is_relative_to(source)
        or source.is_relative_to(output)
    ):
        raise ValueError(
            "Verification output must be a new directory separate from its parent"
        )
    primary = runner.prepare_verification_inputs(
        source, bounds, halo_chunks=halo_chunks, project=project
    )
    control, patch = derive_control(primary)
    for spec in selected:
        if primary["cost"]["scoredColumns"] > spec.max_columns:
            raise ValueError(
                f"Selection exceeds {spec.id} column budget ({spec.max_columns})"
            )
    budget = aquifers.preflight(
        primary["blockBounds"],
        primary["settings"]["min_y"],
        primary["settings"]["min_y"] + primary["settings"]["height"],
    )
    if "caves" in probes:
        from cave_drainage import preflight

        preflight(
            primary["blockBounds"],
            halo_chunks,
            primary["settings"]["min_y"],
            primary["settings"]["min_y"] + primary["settings"]["height"],
        )
    fluid_budget = None
    if "fluid-updates" in probes:
        from fluid_updates import preflight

        fluid_budget = preflight(
            primary["blockBounds"],
            primary["settings"]["min_y"],
            primary["settings"]["min_y"] + primary["settings"]["height"],
            halo_chunks=halo_chunks,
        )
    runner.accepted_eula(eula)
    identifier = "verify-" + uuid.uuid4().hex
    cost: dict[str, Any] = dict(
        primary["cost"], expectedWorldCount=2, tickBudget=fluid_ticks, aquifers=budget
    )
    if fluid_budget is not None:
        cost["fluidUpdates"] = fluid_budget
        cost["additionalSimulationSecondsAt20Tps"] = fluid_ticks / 20
    print(json.dumps({"verification": identifier, "cost": cost}), file=sys.stderr)
    filesystem_path(output / "inputs").mkdir(parents=True, exist_ok=False)
    atomic_json(output / "inputs/aquifer-patch.json", patch)
    started = time.monotonic()
    index: dict[str, Any] = dict(
        schemaVersion=1,
        kind="terrain-verification",
        id=identifier,
        status="failed",
        parent=primary["parent"],
        seed=primary["scenario"]["seed"],
        blockBounds=primary["blockBounds"],
        haloChunks=halo_chunks,
        inputHashes=primary["inputHashes"],
        previewCoverage=primary.get("previewCoverage", {}),
        changes=primary["changes"],
        expectedPatch=runner._reference(output, output / "inputs/aquifer-patch.json"),
        cost=cost,
        probes={name: {"status": "not-requested"} for name in runner.PROBE_IDS},
        worlds=[],
        failures=[],
        policy={
            "measurementPhase": runner.PHASE,
            "direction": "enabled-minus-disabled",
            "screenshots": "not-requested",
            "controlProbes": ["aquifers"],
        },
    )
    for name in probes:
        index["probes"][name] = {"status": "failed"}
    for role in ("primary", "control"):
        run_id = identifier + "-" + role
        index["worlds"].append(
            dict(
                id=run_id,
                role=role,
                status="not-started",
                artifacts=[],
                runtimePath=str(project / "build/visual-tests" / run_id),
            )
        )
    atomic_json(
        output / "status.json",
        {
            "schemaVersion": 1,
            "kind": "verification-attempt-status",
            "id": identifier,
            "status": "partial",
            "worlds": index["worlds"],
        },
    )
    captures = []
    interrupted = False
    try:
        for position, (role, prepared) in enumerate(
            (("primary", primary), ("control", control))
        ):
            attempt = output / "attempts" / role
            index["worlds"][position]["status"] = "running"
            atomic_json(
                output / "status.json",
                {
                    "schemaVersion": 1,
                    "kind": "verification-attempt-status",
                    "id": identifier,
                    "status": "partial",
                    "worlds": index["worlds"],
                    "failures": index["failures"],
                },
            )
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = runner._execute_single(
                        project,
                        source,
                        attempt,
                        bounds,
                        probes=probes if role == "primary" else ["aquifers"],
                        halo_chunks=halo_chunks,
                        fluid_ticks=fluid_ticks if role == "primary" else 0,
                        eula=eula,
                        launch=launch,
                        registry=registry,
                        _prepared=prepared,
                        _identifier=identifier,
                        _role=role,
                    )
                attempt_index = read_json(attempt / "verification.json")
                world = deepcopy(attempt_index["worlds"][0])
                world["artifacts"] = [
                    _rebase(ref, f"attempts/{role}") for ref in world["artifacts"]
                ]
                index["worlds"][position] = world
                if role == "primary":
                    for name in probes:
                        if name != "aquifers":
                            index["probes"][name] = _publish_primary_probe(
                                output, attempt, name, attempt_index["probes"][name]
                            )
                if code == 130:
                    interrupted = True
                    raise KeyboardInterrupt
                if code or attempt_index["status"] != "complete":
                    raise ValueError(
                        f"{role} world failed: " + "; ".join(attempt_index["failures"])
                    )
                captures.append(_load_capture(attempt, prepared))
            except KeyboardInterrupt:
                interrupted = True
                raise
            except Exception as error:
                index["worlds"][position]["status"] = "failed"
                index["failures"].append(str(error))
            atomic_json(
                output / "status.json",
                {
                    "schemaVersion": 1,
                    "kind": "verification-attempt-status",
                    "id": identifier,
                    "status": "partial",
                    "worlds": index["worlds"],
                    "failures": index["failures"],
                },
            )
        if len(captures) != 2 or index["failures"]:
            raise ValueError(
                "Aquifer experiment requires two successful, fully verified world attempts"
            )
        _publish_analysis(output, index, primary, captures)
        if index["probes"]["aquifers"]["status"] != "complete":
            raise ValueError(
                "Aquifer comparison is uncontrolled or has excluded observations"
            )
        index["status"] = "complete"
    except KeyboardInterrupt:
        interrupted = True
        index["failures"].append(
            "Verification interrupted; inspect the owning process before retrying"
        )
    except Exception as error:
        index["failures"].append(str(error))
    finally:
        _finalize(output, index, primary, probes, patch, started)
    print(
        json.dumps(
            {
                "verification": str(output / "verification.json"),
                "status": index["status"],
                "failures": index["failures"],
            }
        )
    )
    return 130 if interrupted else 0 if index["status"] == "complete" else 1
