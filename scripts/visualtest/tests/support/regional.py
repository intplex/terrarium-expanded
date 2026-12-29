"""Synthetic regional grids, worker receipts and resumable batch fixtures."""

import contextlib
import copy
import gzip
import io
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.previews.bundle as bundle
import visualtest.previews.regional as regional
from visualtest.previews.regional import identity as regional_identity
from visualtest.tests.test_preview import (
    effective_fixture,
    quality_fixture,
    reference,
    write_json,
)

SCRIPT_ROOT = Path(__file__).parents[2]
PROJECT_ROOT = SCRIPT_ROOT.parents[1]


def bounds(x0=-17, z0=-11, x1=31, z1=37):
    return dict(zip(bundle.BOUND_KEYS, (x0, z0, x1, z1)))


def coordinates(plan, window=None):
    """Independent contract implementation: clipped global cell centres."""
    grid = plan["globalGrid"]
    extent = grid["blockBounds"]
    spacing = grid["blocksPerPixel"]
    window = window or {
        "minColumn": 0,
        "minRow": 0,
        "maxColumnExclusive": grid["width"],
        "maxRowExclusive": grid["height"],
    }
    for row in range(window["minRow"], window["maxRowExclusive"]):
        for column in range(window["minColumn"], window["maxColumnExclusive"]):
            yield (
                min(
                    extent["maxXExclusive"] - 1,
                    extent["minX"] + column * spacing + spacing // 2,
                ),
                min(
                    extent["maxZExclusive"] - 1,
                    extent["minZ"] + row * spacing + spacing // 2,
                ),
            )


def complete_task(
    request_path, source_version=None, *, result_name="worker-result.json"
):
    """Write real compressed planes and receipt references for one fake JVM task."""
    request = bundle.read_json(request_path)
    root = Path(request["output"])
    directory = root / "tiles/0000/attempt-1"
    directory.mkdir(parents=True, exist_ok=True)
    fixture = bundle.read_json(SCRIPT_ROOT / "tests/fixtures/preview-v1/fixture.json")
    receipt = copy.deepcopy(fixture["receipt"])
    global_grid, window = request["globalGrid"], request["sampleWindow"]
    points = list(coordinates({"globalGrid": global_grid}, window))
    width = window["maxColumnExclusive"] - window["minColumn"]
    height = window["maxRowExclusive"] - window["minRow"]
    count = len(points)
    receipt.update(
        blockBounds=request["blockBounds"],
        globalGrid=global_grid,
        sampleWindow=window,
        grid={
            "width": width,
            "height": height,
            "blocksPerPixel": request["blocksPerPixel"],
            "anchorX": global_grid["blockBounds"]["minX"],
            "anchorZ": global_grid["blockBounds"]["minZ"],
            "sampleRule": "clamped-cell-centre-v1",
            "rowOrder": "z-south-x-east",
        },
    )
    if "generationMode" in request:
        receipt["generationMode"] = request["generationMode"]
        receipt["grid"]["storagePolicy"] = global_grid["storagePolicy"]
    terrain = [100 + x // 4 + z // 8 for x, z in points]
    values = {
        name: terrain
        if name in ("terrainY", "effectiveSolidTopY")
        else [2] * count
        if name in ("inlandWaterYValid", "mappedWaterSurfaceYValid")
        else [1] * count
        if name
        in (
            "columnValid",
            "waterDataComplete",
            "inlandWaterEnabled",
            "sourceWaterDataAvailable",
            "sourceWaterPixelKnown",
        )
        else [0] * count
        for name in receipt["fields"]
    }
    for name, field in receipt["fields"].items():
        size, packing = bundle.TYPES[field["type"]]
        payload = b"".join(struct.pack(packing, value) for value in values[name])
        path = directory / (name + ".bin.gz")
        path.write_bytes(gzip.compress(payload, mtime=0))
        field.update(
            reference(root, path), shape=[height, width], decodedLength=count * size
        )
    receipt["statistics"] = {
        "plannedSamples": count,
        "validSamples": count,
        "missingSamples": 0,
        "degradedSamples": 0,
        "waterDataCompleteSamples": count,
        "inlandWaterEnabledSamples": count,
        "snapshotsVisited": len({(x // 16, z // 16) for x, z in points}),
        "terrainY": {"min": min(terrain), "max": max(terrain)},
        "effectiveSolidTopY": {"min": min(terrain), "max": max(terrain)},
    }
    receipt["sourceQuality"] = quality_fixture(root, request, receipt)
    if source_version is not None:
        quality_path = root / receipt["sourceQuality"]["path"]
        quality = bundle.read_json(quality_path)
        source_path = root / quality["inventory"]["generation"]["path"]
        sources = bundle.read_json(source_path)
        sources["inventory"].update(
            records=[
                {
                    "id": "terrain-fixture",
                    "dataset": "terrain",
                    "provider": "https://example.test/terrain",
                    "zoom": 10,
                    "resource": "tile/0/0",
                    "observations": 1,
                    "versions": [{"sha256": source_version * 64, "bytes": 12}],
                    "changedBytes": False,
                    "outcomes": ["decoded"],
                    "origins": ["disk"],
                }
            ],
            recordCount=1,
            changedKeys=0,
            missingKeys=0,
            stableBatchIdentity=True,
        )
        write_json(source_path, sources)
        quality["inventory"]["generation"] = reference(root, source_path)
        write_json(quality_path, quality)
        receipt["sourceQuality"] = reference(root, quality_path)
    tile_path = directory / "tile.json"
    write_json(tile_path, receipt)
    inputs = root / "inputs"
    source = Path(request["scenario"])
    (inputs / "scenario.json").write_bytes(source.read_bytes())
    scenario = bundle.read_json(source)
    settings = effective_fixture()
    settings["seed"] = scenario["seed"]
    for name, value in scenario["settings"].get("presetOverrides", {}).items():
        if isinstance(value, dict) and isinstance(settings.get(name), dict):
            settings[name].update(value)
        else:
            settings[name] = value
    write_json(inputs / "resolved-preset.json", {"fixture": "constant-profile"})
    write_json(
        inputs / "effective-settings.json",
        {
            "schemaVersion": 1,
            "kind": "preview-effective-settings",
            "id": request["id"],
            "settings": settings,
        },
    )
    write_json(
        inputs / "inventory.json",
        {
            "schemaVersion": 1,
            "kind": "preview-input-inventory",
            "id": request["id"],
            "codeIdentity": request["codeIdentity"],
            "resources": [],
            "retainedRuntimeInputs": [],
            "sourceQuality": receipt["sourceQuality"],
        },
    )
    result = {
        "schemaVersion": 1,
        "kind": "preview-worker-result",
        "id": request["id"],
        "status": "complete",
        "tile": reference(root, tile_path),
        "inputs": {
            key: reference(root, inputs / filename)
            for key, filename in (
                ("scenario", "scenario.json"),
                ("preset", "resolved-preset.json"),
                ("effectiveSettings", "effective-settings.json"),
                ("inventory", "inventory.json"),
            )
        },
        "wallTimeSeconds": 0.25,
        "statistics": receipt["statistics"],
        "components": {
            "sampling": "complete",
            "sourceQuality": "complete",
            "sourceProvenance": "not-requested",
        },
    }
    write_json(root / result_name, result)
    return request


class RegionalCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.scenario = self.root / "scenario.json"
        self.document = bundle.read_json(
            PROJECT_ROOT
            / "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json"
        )
        self.document["region"] = {
            "blockBounds": bounds(),
            "haloChunks": 2,
            "requestOrder": "bounded-parallel",
            "concurrency": 4,
        }
        write_json(self.scenario, self.document)
        identity = patch.object(
            regional_identity,
            "code_identity",
            return_value={"status": "complete", "sourceTreeSha256": "a" * 64},
        )
        identity.start()
        self.addCleanup(identity.stop)
        self.calls = []
        self.source_version = None
        self.output = self.root / "preview"

    def plan(self, name="preview", **options):
        return regional.plan_regional_preview(
            self.root / name,
            scenario=self.scenario,
            project=PROJECT_ROOT,
            **options,
        )

    def runner(self, path):
        request = bundle.read_json(path)
        self.calls.append(request)
        for task in request["tasks"]:
            complete_task(Path(task["request"]), self.source_version)
        return 0

    def execute(self, **options):
        with contextlib.redirect_stdout(io.StringIO()):
            return regional.execute_regional_preview(
                self.output, project=PROJECT_ROOT, runner=self.runner, **options
            )
