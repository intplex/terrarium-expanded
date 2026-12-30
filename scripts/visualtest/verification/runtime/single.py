"""Verified single operations for verification."""

from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import visualtest.verification.inputs as verification_inputs
from visualtest.previews.bundle import filesystem_path, read_json
from visualtest.previews.source_identity import code_identity
from visualtest.runtime.publication import atomic_json

from .paths import _safe_path
from .policy import PHASE, PROBE_IDS, accepted_eula, check_profile, select_probes
from .publication import finalize_single, publish_observations
from .request import build_request
from .storage import _retain, _stage_inputs
from .validation import _resources, _validate_closed, _validate_observations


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
    prepared = _prepared or verification_inputs.prepare_verification_inputs(
        source, bounds, halo_chunks=halo_chunks, project=project
    )
    identifier = _identifier or "verify-" + uuid.uuid4().hex
    request, cost = build_request(
        prepared, probes, halo_chunks, fluid_ticks, selected, identifier
    )
    accepted_eula(eula)
    run_id = identifier + "-" + _role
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
        current = verification_inputs.prepare_verification_inputs(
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
        publish_observations(
            output,
            retained,
            prepared,
            source,
            request,
            receipt,
            identifier,
            run_id,
            index,
        )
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
        current = verification_inputs.prepare_verification_inputs(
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
        finalize_single(
            output, index, prepared, probes, identifier, run_id, world, started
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
