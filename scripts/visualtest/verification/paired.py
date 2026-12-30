"""Sequential, fresh-world aquifer experiments on retained preview inputs."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import time
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

import visualtest.verification.inputs as verification_inputs
from visualtest.previews.bundle import filesystem_path, read_json
from visualtest.runtime.publication import atomic_json
from visualtest.verification.aquifer.policy import preflight as aquifer_preflight
from visualtest.verification.runtime.control import derive_control
from visualtest.verification.runtime.pair_capture import _load_capture
from visualtest.verification.runtime.pair_publication import (
    _finalize,
    _publish_analysis,
    _publish_primary_probe,
    _rebase,
)
from visualtest.verification.runtime.paths import _reference
from visualtest.verification.runtime.policy import (
    PHASE,
    PROBE_IDS,
    accepted_eula,
    check_profile,
    select_probes,
)
from visualtest.verification.runtime.single import _execute_single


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
    primary = verification_inputs.prepare_verification_inputs(
        source, bounds, halo_chunks=halo_chunks, project=project
    )
    control, patch = derive_control(primary)
    for spec in selected:
        if primary["cost"]["scoredColumns"] > spec.max_columns:
            raise ValueError(
                f"Selection exceeds {spec.id} column budget ({spec.max_columns})"
            )
    budget = aquifer_preflight(
        primary["blockBounds"],
        primary["settings"]["min_y"],
        primary["settings"]["min_y"] + primary["settings"]["height"],
    )
    if "caves" in probes:
        from visualtest.verification.caves.policy import preflight

        preflight(
            primary["blockBounds"],
            halo_chunks,
            primary["settings"]["min_y"],
            primary["settings"]["min_y"] + primary["settings"]["height"],
        )
    fluid_budget = None
    if "fluid-updates" in probes:
        from visualtest.verification.fluids.policy import preflight

        fluid_budget = preflight(
            primary["blockBounds"],
            primary["settings"]["min_y"],
            primary["settings"]["min_y"] + primary["settings"]["height"],
            halo_chunks=halo_chunks,
        )
    accepted_eula(eula)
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
        expectedPatch=_reference(output, output / "inputs/aquifer-patch.json"),
        cost=cost,
        probes={name: {"status": "not-requested"} for name in PROBE_IDS},
        worlds=[],
        failures=[],
        policy={
            "measurementPhase": PHASE,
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
                    code = _execute_single(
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
