"""Read-only verification/parity records, including installed cave observations.

These v1 records are deliberately explicit about observation type, world and
clock. Other producer integrations remain pending; readers never generate missing data.
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import re

from inspect_data import InspectionSource, _grid
from preview_bundle import (
    SHA256,
    _logical_path,
    digest,
    entry,
    filesystem_path,
    integer,
    read_json,
    regional_bounds,
    verify_reference,
)

MAX_OBSERVATIONS = 262144
IDENTIFIER = re.compile(r"[a-zA-Z0-9_.:-]{1,128}\Z")
FIELD = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]{0,79}\Z")
STATUSES = {"not-requested", "complete", "partial", "failed", "missing"}
TYPES = {
    "caves": "cave-path",
    "structures": "structure-start",
    "fluid-updates": "fluid-interval",
    "water-placement": "water-placement",
    "aquifers": "aquifer-observation",
    "vegetation": "vegetation-observation",
}


def _identifier(value, label):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label} requires a bounded identifier")
    return value


def _fields(value):
    if not isinstance(value, dict) or len(value) > 32:
        raise ValueError("Observation fields require at most 32 metadata entries")
    for name, metadata in value.items():
        if not FIELD.fullmatch(name) or not isinstance(metadata, dict):
            raise ValueError("Invalid observation field metadata")
        units = metadata.get("units")
        if not isinstance(units, str) or not units.strip() or len(units) > 128:
            raise ValueError("Every observation field requires explicit units")
    return deepcopy(value)


def _clock(value, record_type):
    if not isinstance(value, dict):
        raise ValueError("Every observation requires an explicit clock")
    required = (
        ("startTick", "endTick", "startGameTime", "endGameTime")
        if record_type == "fluid-interval"
        else ("tick", "gameTime")
    )
    if set(value) != set(required):
        raise ValueError("Observation clock does not match its record type")
    for name in required:
        integer(value[name], "observation " + name, 0, (1 << 63) - 1)
    if record_type == "fluid-interval" and (
        value["endTick"] <= value["startTick"]
        or value["endGameTime"] < value["startGameTime"]
    ):
        raise ValueError("Fluid interval requires increasing observation ticks")
    return deepcopy(value)


def _records(root, document, grid, fields, *, probe=None, worlds=None):
    rows = document.get("observations")
    if not isinstance(rows, list) or len(rows) > MAX_OBSERVATIONS:
        raise ValueError("Result observations exceed the bounded fixture contract")
    records = {}
    verified_evidence = set()
    bounds = grid["blockBounds"]
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Observation records must be objects")
        x = integer(row.get("x"), "observation X", -(1 << 63), (1 << 63) - 1)
        z = integer(row.get("z"), "observation Z", -(1 << 63), (1 << 63) - 1)
        if not (
            bounds["minX"] <= x < bounds["maxXExclusive"]
            and bounds["minZ"] <= z < bounds["maxZExclusive"]
        ):
            raise ValueError("Observation lies outside the declared scored bounds")
        if (x, z) in records:
            raise ValueError("Duplicate observation coordinates")
        record_type = row.get("recordType")
        if probe is not None:
            if probe not in TYPES or record_type != TYPES[probe]:
                raise ValueError("Probe and observation record type differ")
        elif record_type not in ("model-parity", "placement-difference"):
            raise ValueError(
                "Parity requires model-parity or placement-difference records"
            )
        world = _identifier(row.get("worldId"), "Observation worldId")
        if worlds is not None and world not in worlds:
            raise ValueError("Observation worldId is absent from parent worlds")
        phase = row.get("phase")
        if not isinstance(phase, str) or not phase.strip() or len(phase) > 128:
            raise ValueError("Observation requires its evidence phase")
        clock = _clock(row.get("clock"), record_type)
        values = row.get("values")
        if not isinstance(values, dict) or set(values) - set(fields):
            raise ValueError("Observation values refer to undeclared fields")
        if any(
            value is not None and type(value) not in (int, float, str, bool)
            for value in values.values()
        ):
            raise ValueError("Observation values must be finite scalar values or null")
        if any(
            isinstance(value, str) and len(value) > 2048 for value in values.values()
        ):
            raise ValueError(
                "Observation string values exceed their bounded field size"
            )
        evidence = row.get("evidence")
        if not isinstance(evidence, list) or not 1 <= len(evidence) <= 16:
            raise ValueError("Observation requires 1..16 supporting record references")
        for reference in evidence:
            # Many columns share the same compressed voxel capture. Verify each
            # distinct path/hash once rather than rereading that volume per row.
            key = (
                (reference.get("path"), reference.get("sha256"))
                if isinstance(reference, dict)
                and isinstance(reference.get("path"), str)
                and isinstance(reference.get("sha256"), str)
                else None
            )
            if key is None or key not in verified_evidence:
                verify_reference(root, reference)
                if key is not None:
                    verified_evidence.add(key)
        if "details" in row and not isinstance(row["details"], dict):
            raise ValueError("Type-specific observation details must be an object")
        records[x, z] = {
            **deepcopy(row),
            "worldId": world,
            "phase": phase,
            "clock": clock,
        }
    return records


class ResultSource(InspectionSource):
    """Sparse exact block observations; gaps carry no sampled observation."""

    def __init__(
        self, root, index_path, index, grid, fields, records, probe_status=None
    ):
        super().__init__(root, index_path, index, grid, fields)
        self._records = records
        self.phase = "verification" if index["kind"] != "preview-parity" else "parity"
        self.probe_status = probe_status
        self.outcomes.update(
            {
                key: deepcopy(index[key])
                for key in ("worlds", "probes", "producerOutcomes")
                if key in index
            }
        )
        self.input_hashes.update(
            {
                key: deepcopy(index[key])
                for key in ("inputHashes", "parent")
                if key in index
            }
        )
        valid = len(records)
        self.coverage = {
            "plannedSamples": grid["width"] * grid["height"],
            "validSamples": valid,
            "missingSamples": grid["width"] * grid["height"] - valid,
            "denominator": "block positions in the declared result footprint",
        }

    def cell(self, column, row, fields=None):
        result = super().cell(column, row, fields)
        point = result["sampled"]
        observation = self._records.get((point["x"], point["z"]))
        if observation is None:
            result["status"] = "missing"
            result["sampled"] = None
            reason = (self.probe_status or {}).get("reason", "observation-not-retained")
            result["missingReasons"] = {name: reason for name in result["fields"]}
            result["missingReasons"]["observation"] = reason
            return result
        result.update(
            status="observed",
            worldId=observation["worldId"],
            phase=observation["phase"],
            clock=deepcopy(observation["clock"]),
            recordType=observation["recordType"],
            evidence=deepcopy(observation["evidence"]),
        )
        if "details" in observation:
            result["details"] = deepcopy(observation["details"])
        for name in result["fields"]:
            value = observation["values"].get(name)
            result["fields"][name] = value
            result["validity"][name] = "valid" if value is not None else "unobserved"
            if value is None:
                result["missingReasons"][name] = "field-not-observed"
            else:
                result["missingReasons"].pop(name, None)
        return result


def _result_grid(index):
    bounds = regional_bounds(index.get("blockBounds"))
    width, height = (
        bounds["maxXExclusive"] - bounds["minX"],
        bounds["maxZExclusive"] - bounds["minZ"],
    )
    if width > 512 or height > 512:
        raise ValueError(
            "Verification/parity fixture bounds exceed 512 blocks per axis"
        )
    return _grid(dict(blockBounds=bounds, blocksPerPixel=1, width=width, height=height))


def _parent_hashes(index):
    parent = index.get("parent")
    if not isinstance(parent, dict):
        raise ValueError("Result requires an immutable parent link")
    _identifier(parent.get("id"), "Parent ID")
    if (
        not isinstance(parent.get("kind"), str)
        or not isinstance(parent.get("indexSha256"), str)
        or not SHA256.fullmatch(parent["indexSha256"])
    ):
        raise ValueError("Result parent requires kind and indexSha256")
    if "seed" in index and (
        not isinstance(index["seed"], str)
        or not re.fullmatch(r"-?[0-9]+", index["seed"])
    ):
        raise ValueError("Result seed must remain a decimal string")


def load_result_source(path, probe=None):
    if probe is not None:
        _identifier(probe, "Selected probe")
    root = _logical_path(filesystem_path(path).resolve(strict=True))
    if filesystem_path(root).is_file():
        index_path, root = root, root.parent
    else:
        present = [
            root / name
            for name in ("verification.json", "parity.json")
            if filesystem_path(root / name).is_file()
        ]
        if len(present) > 1:
            raise ValueError("Result directory contains ambiguous entry points")
        if not present:
            if probe is None:
                raise ValueError("No retained verification or parity result")
            from inspect_data import load_source

            preview = load_source(root)
            status = dict(
                id=probe, status="not-requested", reason="verification-not-retained"
            )
            return ResultSource(
                root, preview.index_path, preview.index, preview.grid, {}, {}, status
            )
        index_path = present[0]
    pinned = digest(index_path)
    index = read_json(index_path, max_bytes=32 * 1024 * 1024)
    kind = index.get("kind")
    if kind not in ("terrain-verification", "verification", "preview-parity"):
        raise ValueError("Unsupported verification/parity result kind")
    entry(index, kind)
    if index.get("status") not in {
        "complete",
        "partial",
        "failed",
        "passed",
        "incomplete",
        "incomparable",
        "mismatched",
    }:
        raise ValueError("Result requires an explicit producer outcome")
    _parent_hashes(index)
    grid = _result_grid(index)
    fields, records, probe_status = {}, {}, None
    if kind == "preview-parity":
        if probe is not None:
            raise ValueError("--probe requires a matching verification result")
        fields = _fields(index.get("fields"))
        records = _records(root, index, grid, fields)
    else:
        worlds = index.get("worlds")
        if not isinstance(worlds, list) or len(worlds) > 16:
            raise ValueError("Verification requires a bounded world outcome inventory")
        world_ids = {
            _identifier(world.get("id"), "World ID")
            for world in worlds
            if isinstance(world, dict)
        }
        if len(world_ids) != len(worlds):
            raise ValueError("Verification world IDs must be unique objects")
        probes = index.get("probes")
        if not isinstance(probes, dict) or len(probes) > 32:
            raise ValueError("Verification requires a bounded probe inventory")
        for name, metadata in probes.items():
            _identifier(name, "Probe ID")
            if not isinstance(metadata, dict) or metadata.get("status") not in STATUSES:
                raise ValueError("Invalid probe outcome")
            if "result" in metadata:
                if metadata["status"] == "not-requested":
                    raise ValueError("An unrequested probe cannot retain observations")
                verify_reference(root, metadata["result"])
        if probe is not None:
            _identifier(probe, "Selected probe")
            metadata = probes.get(probe, {"status": "missing"})
            probe_status = dict(id=probe, status=metadata["status"])
            if "result" not in metadata:
                probe_status["reason"] = (
                    "probe-not-requested"
                    if metadata["status"] == "not-requested"
                    else "probe-result-missing"
                )
            else:
                result = read_json(
                    verify_reference(root, metadata["result"]),
                    max_bytes=32 * 1024 * 1024,
                )
                entry(result, "terrain-probe-result")
                if (
                    result.get("probe") != probe
                    or result.get("status") != metadata["status"]
                ):
                    raise ValueError(
                        "Probe result identity or status differs from parent"
                    )
                fields = _fields(result.get("fields"))
                records = _records(
                    root, result, grid, fields, probe=probe, worlds=world_ids
                )
                probe_status["result"] = deepcopy(metadata["result"])
        else:
            probe_status = dict(
                id=None, status="not-requested", reason="probe-not-selected"
            )
    source = ResultSource(root, index_path, index, grid, fields, records, probe_status)
    if source.index_sha256 != pinned or digest(index_path) != pinned:
        raise ValueError("Result index changed while reading")
    return source
