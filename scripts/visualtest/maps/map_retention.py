"""Compact Squaremap evidence with verified, explicitly owned scratch disposal."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import uuid
from datetime import datetime, timezone
from html import escape
from pathlib import Path, PurePosixPath
from typing import Any

from visualtest.maps.survey_png import _decode
from visualtest.runtime.backends import BACKEND_FIELDS, verify_backend_identity

RECEIPT = "map-retention.json"
OWNERSHIP = "map-scratch-owner.json"
RUN_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}\Z")
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_FILES = 512
ROOT_FILES = {
    "manifest.json",
    "results.json",
    "launch-status.json",
    "launch.json",
    "scenario.json",
    "squaremap-tool.json",
    "shutdown.json",
    "saved-settings.json",
}
REQUIRED = {
    "manifest.json",
    "results.json",
    "launch-status.json",
    "scenario.json",
    "images/surface.png",
    "configuration/resolved-earth-preset.json",
    "configuration/source-identity.json",
    "configuration/squaremap/config.yml",
    "configuration/squaremap/render.json",
}
BOUND_KEYS = ("minX", "minZ", "maxXExclusive", "maxZExclusive")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _no_links(path):
    """Check supplied spelling before resolution can conceal a Windows junction."""
    path = Path(path).expanduser().absolute()
    for candidate in (path, *path.parents):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Linked/reparse paths are not map evidence: {candidate}")
    return path


def _read(path):
    path = _no_links(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"Map metadata exceeds its byte budget: {path}")
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _write(path, value):
    with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def _replace_receipt(path, value):
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    _write(temporary, value)
    os.replace(temporary, path)


def _tree_files(directory):
    directory = _no_links(directory)
    for root, dirs, files in os.walk(directory, followlinks=False):
        root = Path(root)
        for name in sorted(dirs):
            _no_links(root / name)
        for name in sorted(files):
            path = _no_links(root / name)
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError(f"Map evidence is not a regular file: {path}")
            yield path


def _allowed(relative):
    return (
        relative in ROOT_FILES
        or relative in ("images/surface.png", "report.html")
        or relative.startswith("configuration/")
        or relative.startswith("logs/")
    )


def _relative_name(value):
    if not isinstance(value, str) or "\\" in value or ":" in value:
        raise ValueError("Retained file path must be a relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or str(path) != value:
        raise ValueError("Retained file path escapes its map directory")
    if not _allowed(value):
        raise ValueError(f"File is outside compact map policy: {value}")
    return value


def _object(document, key) -> dict[str, Any]:
    value = document.get(key)
    return value if isinstance(value, dict) else {}


def _producer_hashes(source, manifest):
    """Respect producer hashes rather than blessing modified configuration."""
    artifacts = manifest.get("artifacts", [])
    if not isinstance(artifacts, list):
        raise ValueError("Producer artifact inventory must be an array")
    seen = set()
    for row in artifacts:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            raise ValueError("Producer artifact inventory contains an invalid record")
        relative = row["path"]
        if not _allowed(relative) or relative == "report.html":
            continue
        _relative_name(relative)
        if relative.casefold() in seen:
            raise ValueError("Producer artifact inventory repeats retained files")
        seen.add(relative.casefold())
        path = _no_links(source / relative)
        if (
            row.get("complete") is not True
            or type(row.get("bytes")) is not int
            or path.stat().st_size != row["bytes"]
            or _sha(path) != row.get("sha256")
        ):
            raise ValueError(
                f"Retained file differs from original producer artifact: {relative}"
            )
    preset = _sha(source / "configuration/resolved-earth-preset.json")
    for expected in (
        manifest.get("resolvedPresetSha256"),
        _object(manifest, "comparabilityIdentity").get("resolvedPresetSha256"),
    ):
        if expected is not None and expected != preset:
            raise ValueError("Resolved preset differs from its producer identity")


def _closed_map_run(source, expected_run_id=None):
    """Validate normal closure, exact input identity and every surface pixel."""
    source = _no_links(source)
    if not source.is_dir():
        raise ValueError(f"Map producer directory is missing: {source}")
    for relative in REQUIRED:
        if not _no_links(source / relative).is_file():
            raise ValueError(f"Map producer is missing {relative}")
    manifest = _read(source / "manifest.json")
    results = _read(source / "results.json")
    launch = _read(source / "launch-status.json")
    verify_backend_identity(manifest, results, launch)
    if (
        any(name in manifest for name in BACKEND_FIELDS)
        or (source / "launch.json").is_file()
    ):
        verify_backend_identity(manifest, _read(source / "launch.json"))
    scenario = _read(source / "scenario.json")
    identifier = manifest.get("runId")
    if (
        not isinstance(identifier, str)
        or not RUN_ID.fullmatch(identifier)
        or expected_run_id is not None
        and identifier != expected_run_id
        or results.get("runId") != identifier
        or launch.get("run_id") != identifier
    ):
        raise ValueError("Map producer identities do not match")
    if manifest.get("resolvedBackend") == "server":
        for filename, key, expected in (
            ("shutdown.json", "status", "stopped"),
            ("saved-settings.json", "verified", True),
        ):
            receipt = _read(source / filename)
            verify_backend_identity(manifest, receipt)
            verified = (
                receipt.get(key) is True
                if expected is True
                else receipt.get(key) == expected
            )
            if receipt.get("runId") != identifier or not verified:
                raise ValueError(
                    f"Server map producer lacks matching verified {filename}"
                )
    if (
        manifest.get("evidenceMode") != "maps"
        or results.get("status") != "passed"
        or launch.get("status") != "success"
        or not launch.get("finished_at")
        or not manifest.get("finishedAt")
        or manifest.get("serverClosedNormally") is not True
        or manifest.get("liveSaveCompleted") is not True
        or _object(_object(manifest, "region"), "completion").get("complete")
        is not True
    ):
        raise ValueError(
            "Compact maps require a successful, saved and closed map-only run"
        )
    if (source / "review-session.json").exists():
        raise ValueError("A live review cannot be treated as map-only scratch")
    if (
        manifest.get("scenarioId") != scenario.get("id")
        or manifest.get("scenarioSha256") != _sha(source / "scenario.json")
        or manifest.get("requestedSeed") != scenario.get("seed")
    ):
        raise ValueError("Map producer scenario identity differs from retained bytes")
    bounds: dict[str, int] = {}
    for key in BOUND_KEYS:
        value = _object(_object(manifest, "region"), "interior").get(key)
        if type(value) is not int:
            raise ValueError("Map producer needs integer scored bounds")
        bounds[key] = value
    width, height = (
        bounds["maxXExclusive"] - bounds["minX"],
        bounds["maxZExclusive"] - bounds["minZ"],
    )
    if not 1 <= width <= 512 or not 1 <= height <= 512:
        raise ValueError("Map producer bounds exceed one bounded 512-pixel tile")
    requested = _object(scenario, "region").get("blockBounds")
    if requested is not None and (
        not isinstance(requested, dict)
        or any(requested.get(k) != bounds[k] for k in BOUND_KEYS)
    ):
        raise ValueError("Map producer bounds differ from its scenario")
    render = _read(source / "configuration/squaremap/render.json")
    raster = _object(render, "raster")
    if (
        manifest.get("squaremap") != render
        or render.get("status") != "complete"
        or render.get("renderCompleted") is not True
        or render.get("preRenderSaveCompleted") is not True
        or any(
            _object(render, "bounds").get(key) != value for key, value in bounds.items()
        )
        or raster.get("path") != "images/surface.png"
        or raster.get("complete") is not True
        or raster.get("width") != width
        or raster.get("height") != height
        or raster.get("coveredColumns") != width * height
        or raster.get("sha256") != _sha(source / "images/surface.png")
    ):
        raise ValueError("Squaremap completion, bounds or raster hash differs")
    pw, ph, rgba = _decode((source / "images/surface.png").read_bytes())
    if (pw, ph) != (width, height) or any(alpha != 255 for alpha in rgba[3::4]):
        raise ValueError("Squaremap needs exact opaque coverage of its scored bounds")
    _producer_hashes(source, manifest)
    return manifest, bounds


def _inventory(source):
    files = [source / name for name in sorted(ROOT_FILES) if (source / name).is_file()]
    files.append(source / "images/surface.png")
    for name in ("configuration", "logs"):
        if (source / name).is_dir():
            files.extend(_tree_files(source / name))
    if not 1 <= len(files) < MAX_FILES:
        raise ValueError(f"Compact map file count exceeds {MAX_FILES}")
    total = 0
    for path in files:
        _no_links(path)
        size = path.stat().st_size
        total += size
        if size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
            raise ValueError("Compact map metadata exceeds its retained byte budget")
    return sorted(files, key=lambda path: path.relative_to(source).as_posix())


def _report(manifest, bounds):
    identifier = escape(manifest["runId"])
    coordinates = escape(json.dumps(bounds))
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Squaremap region — {identifier}</title>
<style>body{{font-family:system-ui;max-width:960px;margin:2rem auto;padding:1rem;background:#17201d;color:#e8eeeb}}a{{color:#9ed9fa}}img{{max-width:100%;height:auto;image-rendering:pixelated}}code{{overflow-wrap:anywhere}}</style>
<main><h1>Squaremap region</h1><p>Run <code>{identifier}</code></p>
<p>World generation, Squaremap rendering, saving and normal closure completed.
Geographic terrain correctness was not evaluated. Detailed block measurements and Minecraft screenshots were not requested.</p>
<p><strong>North ↑ · East →</strong>. One pixel represents one generated block column. Bounds: <code>{coordinates}</code>.</p>
<a href="images/surface.png"><img src="images/surface.png" alt="North-up Squaremap surface of the generated region"></a>
<p><a href="scenario.json">Scenario</a> · <a href="manifest.json">Original manifest</a> ·
<a href="results.json">Component results</a> · <a href="launch-status.json">Launcher result</a> ·
<a href="configuration/squaremap/render.json">Squaremap completion</a> ·
<a href="configuration/resolved-earth-preset.json">Resolved settings</a> ·
<a href="configuration/source-identity.json">Source identity</a> · <a href="{RECEIPT}">Retention receipt</a></p>
<p>This compact export retains original map/configuration/execution bytes and this derived report.
The original producer report, world save, runtime, source tiles and dependency caches are omitted.
Paths to those omitted dependencies inside the original records describe their original execution location;
they are not retained-file promises. This export cannot reopen the original world or certify exact source replay.</p></main></html>"""


def export_map_run(source, destination, expected_run_id=None):
    """Publish an immutable compact copy; preserve failed staging and its reason."""
    source, destination = _no_links(source), _no_links(destination)
    if destination.exists():
        raise ValueError(f"Refusing an existing map destination: {destination}")
    source, destination = source.resolve(strict=True), destination.resolve()
    if (
        destination == source
        or destination.is_relative_to(source)
        or source.is_relative_to(destination)
    ):
        raise ValueError("Compact map source and destination must be separate trees")
    manifest, bounds = _closed_map_run(source, expected_run_id)
    files = _inventory(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    _no_links(destination.parent)
    # Deep datapack paths already approach Windows MAX_PATH. Do not repeat the
    # run ID in staging and add another full UUID ahead of those original paths.
    staging = destination.with_name(f".map-{uuid.uuid4().hex[:12]}.partial")
    staging.mkdir()
    receipt: dict[str, Any] = {
        "schemaVersion": 1,
        "retentionMode": "maps",
        "status": "copying",
        "createdAtUTC": _now(),
        "runId": manifest["runId"],
        "runStatus": "passed",
        "launcherStatus": "success",
        "sourceRunDirectory": str(source),
        "scenarioId": manifest["scenarioId"],
        "scenarioSha256": manifest["scenarioSha256"],
        "requestedSeed": manifest["requestedSeed"],
        "bounds": bounds,
        "renderedColumns": (bounds["maxXExclusive"] - bounds["minX"])
        * (bounds["maxZExclusive"] - bounds["minZ"]),
        "files": [],
        "derivedFiles": ["report.html"],
        "inventoryPolicy": "File count, byte total and hashes exclude map-retention.json itself.",
        "omitted": [
            "saved world/runtime",
            "source tile and dependency caches",
            "detailed block measurements",
            "Minecraft framebuffer captures",
            "original producer report",
        ],
        "policy": "Original map PNG and execution/configuration records retained byte-for-byte; report.html is a derived compact presentation. World and cached source bytes are omitted. Map observation evidence does not certify geographic correctness or exact world/source replay.",
    }
    if (source / OWNERSHIP).is_file():
        receipt["scratchOwnership"] = _read(source / OWNERSHIP)
    if any(name in manifest for name in BACKEND_FIELDS):
        receipt.update(verify_backend_identity(manifest))
    _write(staging / RECEIPT, receipt)
    try:
        for path in files:
            relative = path.relative_to(source).as_posix()
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            before = _sha(path)
            with path.open("rb") as original, target.open("xb") as output:
                shutil.copyfileobj(original, output, 256 * 1024)
            if _sha(path) != before or _sha(target) != before:
                raise ValueError(f"Map evidence changed while copying {relative}")
            receipt["files"].append(
                {
                    "path": relative,
                    "bytes": target.stat().st_size,
                    "sha256": before,
                    "origin": "producer",
                }
            )
        report = staging / "report.html"
        report.write_text(_report(manifest, bounds), encoding="utf-8", newline="\n")
        receipt["files"].append(
            {
                "path": "report.html",
                "bytes": report.stat().st_size,
                "sha256": _sha(report),
                "origin": "derived",
            }
        )
        receipt["retainedFiles"] = len(receipt["files"])
        receipt["retainedBytes"] = sum(row["bytes"] for row in receipt["files"])
        receipt["sourceManifestSha256"] = _sha(source / "manifest.json")
        receipt["status"], receipt["completedAtUTC"] = "complete", _now()
        _replace_receipt(staging / RECEIPT, receipt)
        verify_map_export(staging)
        if destination.exists():
            raise ValueError(
                "Map destination appeared during publication; existing evidence was preserved"
            )
        staging.rename(destination)
        return receipt
    except Exception as error:
        receipt["status"], receipt["failure"], receipt["failedAtUTC"] = (
            "partial",
            str(error),
            _now(),
        )
        _replace_receipt(staging / RECEIPT, receipt)
        raise ValueError(
            f"Compact map export failed; staging retained at {staging}: {error}"
        ) from error


def verify_map_export(directory):
    """Verify every declared byte and reject added, missing or unsafe files."""
    directory = _no_links(directory).resolve(strict=True)
    receipt = _read(directory / RECEIPT)
    if (
        type(receipt.get("schemaVersion")) is not int
        or receipt.get("schemaVersion") != 1
        or receipt.get("retentionMode") != "maps"
        or receipt.get("status") != "complete"
        or receipt.get("runStatus") != "passed"
        or receipt.get("launcherStatus") != "success"
        or not isinstance(receipt.get("runId"), str)
        or not RUN_ID.fullmatch(receipt["runId"])
        or receipt.get("derivedFiles") != ["report.html"]
    ):
        raise ValueError(
            "Map retention receipt is not a complete successful map export"
        )
    rows = receipt.get("files")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_FILES:
        raise ValueError("Map retention receipt needs a bounded file inventory")
    names, size = set(), 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid map-retention file record")
        name = _relative_name(row.get("path"))
        if row.get("origin") != ("derived" if name == "report.html" else "producer"):
            raise ValueError("Retained map origin differs from its derived-file policy")
        if name.casefold() in names:
            raise ValueError("Duplicate compact map file record")
        names.add(name.casefold())
        path = _no_links(directory / name)
        amount = row.get("bytes")
        if type(amount) is not int or not 0 <= amount <= MAX_FILE_BYTES:
            raise ValueError("Invalid retained map byte size")
        size += amount
        if (
            size > MAX_TOTAL_BYTES
            or path.stat().st_size != amount
            or _sha(path) != row.get("sha256")
        ):
            raise ValueError(f"Retained map bytes differ: {name}")
    actual = {
        p.relative_to(directory).as_posix().casefold() for p in _tree_files(directory)
    }
    if (
        actual != names | {RECEIPT}
        or not {p.casefold() for p in REQUIRED | {"report.html"}} <= names
    ):
        raise ValueError("Compact map files differ from the exact retention inventory")
    if (
        receipt.get("retainedFiles") != len(rows)
        or receipt.get("retainedBytes") != size
    ):
        raise ValueError("Compact map retention totals differ")
    manifest, bounds = _closed_map_run(directory, receipt.get("runId"))
    verify_backend_identity(manifest, receipt)
    if (
        receipt.get("bounds") != bounds
        or receipt.get("scenarioId") != manifest.get("scenarioId")
        or receipt.get("scenarioSha256") != manifest.get("scenarioSha256")
        or receipt.get("requestedSeed") != manifest.get("requestedSeed")
        or receipt.get("sourceManifestSha256") != _sha(directory / "manifest.json")
        or receipt.get("renderedColumns")
        != (bounds["maxXExclusive"] - bounds["minX"])
        * (bounds["maxZExclusive"] - bounds["minZ"])
    ):
        raise ValueError(
            "Compact map identity/coverage differs from its producer records"
        )
    return receipt


def _scratch_path(source, owned_root, expected_run_id):
    if not isinstance(expected_run_id, str) or not RUN_ID.fullmatch(expected_run_id):
        raise ValueError("Scratch disposal requires an exact run ID")
    source, root = _no_links(source), _no_links(owned_root)
    root, source = root.resolve(strict=True), source.resolve()
    if root.name != "visual-tests" or root.parent.name != "build":
        raise ValueError(
            "Map scratch must belong to the explicit build/visual-tests root"
        )
    if source.parent != root or source.name != expected_run_id or source == root:
        raise ValueError("Scratch target escaped its exact owned producer directory")
    return source, root


def claim_map_scratch(source, *, expected_run_id, owned_root):
    """Mark only a newly announced nonterminal run as current-controller scratch."""
    source, _ = _scratch_path(source, owned_root, expected_run_id)
    if not source.is_dir() or (source / "launch-status.json").exists():
        raise ValueError(
            "Only a fresh nonterminal producer can become disposable scratch"
        )
    manifest = source / "manifest.json"
    if manifest.is_file() and _read(manifest).get("finishedAt"):
        raise ValueError("An existing closed producer cannot become disposable scratch")
    ownership = {
        "schemaVersion": 1,
        "runId": expected_run_id,
        "sourceRunDirectory": str(source),
        "controllerProcessId": os.getpid(),
        "token": uuid.uuid4().hex,
        "createdAtUTC": _now(),
        "policy": "Fresh map attempt announced to this controller; discard only after verified compact publication and normal closure.",
    }
    _write(source / OWNERSHIP, ownership)
    return ownership


def discard_map_scratch(source, receipt_path, *, expected_run_id, owned_root):
    """Discard only a verified closed scratch tree owned by this controller."""
    source, _ = _scratch_path(source, owned_root, expected_run_id)
    receipt_path = _no_links(receipt_path).resolve(strict=True)
    if receipt_path.name != RECEIPT or receipt_path.is_relative_to(source):
        raise ValueError(
            "Verified map evidence must be outside its disposable producer"
        )
    receipt = verify_map_export(receipt_path.parent)
    ownership = _object(receipt, "scratchOwnership")
    if (
        receipt.get("runId") != expected_run_id
        or Path(receipt.get("sourceRunDirectory", "")) != source
        or ownership.get("runId") != expected_run_id
        or ownership.get("sourceRunDirectory") != str(source)
        or ownership.get("controllerProcessId") != os.getpid()
        or not isinstance(ownership.get("token"), str)
        or not re.fullmatch(r"[a-f0-9]{32}", ownership["token"])
    ):
        raise ValueError("Map scratch lacks this controller's fresh-run ownership")
    if not source.exists():
        return {
            "status": "already-absent",
            "runId": expected_run_id,
            "sourceRunDirectory": str(source),
        }
    if _read(source / OWNERSHIP) != ownership:
        raise ValueError("Scratch ownership changed; producer was preserved")
    _closed_map_run(source, expected_run_id)
    if _sha(source / "manifest.json") != receipt["sourceManifestSha256"]:
        raise ValueError(
            "Producer changed after compact publication; scratch was preserved"
        )
    for row in receipt["files"]:
        if row["origin"] != "producer":
            continue
        original = _no_links(source / row["path"])
        if original.stat().st_size != row["bytes"] or _sha(original) != row["sha256"]:
            raise ValueError(
                f"Producer changed after compact publication: {row['path']}"
            )
    # Validate the resolved absolute target and every descendant before mutation.
    list(_tree_files(source))
    _scratch_path(source, owned_root, expected_run_id)
    shutil.rmtree(source)
    return {
        "status": "discarded",
        "runId": expected_run_id,
        "sourceRunDirectory": str(source),
        "retentionReceipt": str(receipt_path),
        "completedAtUTC": _now(),
    }
