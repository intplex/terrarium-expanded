"""Exact synthetic water-band captures and retained evidence installers."""

import gzip
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import visualtest.verification.water.policy as water_policy
from visualtest.previews.bundle import digest

BOUNDS = dict(minX=-1, minZ=-1, maxXExclusive=0, maxZExclusive=0)

MIN_Y, MAX_Y = 56, 68

STATE_FIELDS = (
    "blockId",
    "state",
    "fluidId",
    "source",
    "amount",
    "waterlogged",
    "falling",
    "air",
    "ice",
    "upperFaceFull",
    "collisionFull",
)


def state(block="minecraft:air", **changes):
    wet = block in ("minecraft:water", "minecraft:lava")
    solid = block in ("minecraft:stone", "minecraft:ice")
    value = dict(
        blockId=block,
        state=block,
        fluidId=block if wet else None,
        source=wet,
        amount=8 if wet else 0,
        waterlogged=False,
        falling=False if wet else None,
        air=block == "minecraft:air",
        ice=block == "minecraft:ice",
        upperFaceFull=solid,
        collisionFull=solid,
    )
    value.update(changes)
    return value


AIR = state()

STONE = state("minecraft:stone")

WATER = state("minecraft:water")

FLOWING = state(
    "minecraft:water",
    fluidId="minecraft:flowing_water",
    source=False,
    amount=3,
    falling=True,
)

LAVA = state("minecraft:lava")

ICE = state("minecraft:ice")

PLANT = state(
    "minecraft:sea_pickle",
    fluidId="minecraft:water",
    source=True,
    amount=8,
    waterlogged=True,
    falling=False,
)


def document(
    cells=None,
    *,
    bounds=None,
    min_y=MIN_Y,
    max_y=MAX_Y,
    bed=59,
    head=62,
    mapped_changes=None,
):
    """A complete Java producer-shaped capture; overrides are exact voxel states."""
    bounds = bounds or BOUNDS
    cells = cells or {}
    columns = []
    for z in range(bounds["minZ"], bounds["maxZExclusive"]):
        for x in range(bounds["minX"], bounds["maxXExclusive"]):
            states, runs = {}, []
            for y in range(min_y, max_y):
                default = (
                    STONE
                    if y <= bed
                    else WATER
                    if head is not None and y <= head
                    else AIR
                )
                value = deepcopy(cells.get((x, y, z), default))
                states[y] = value
                if runs and all(runs[-1][key] == value[key] for key in STATE_FIELDS):
                    runs[-1]["maxYExclusive"] = y + 1
                else:
                    runs.append(dict(value, minY=y, maxYExclusive=y + 1))
            wet = [
                y
                for y, value in states.items()
                if value["fluidId"] in ("minecraft:water", "minecraft:flowing_water")
            ]
            ground = [
                y
                for y, value in states.items()
                if value["blockId"] == "minecraft:stone"
            ]
            ice = [y for y, value in states.items() if value["ice"]]
            visible = [y for y, value in states.items() if not value["air"]]
            top = max(wet) if wet else None
            floor = max(
                (y for y in ground if top is not None and y < top), default=None
            )
            bottom = top
            while bottom is not None and bottom - 1 in wet:
                bottom -= 1
            low, high = (
                max(min_y, bed + 1),
                min(max_y, head + 1) if head is not None else None,
            )
            mapped = dict(
                terrainY=bed,
                effectiveSolidTopY=bed,
                oceanMask=False,
                inlandWaterInterior=False,
                waterBodyKind="LAKE",
                inlandWaterY=head,
                mappedWaterSurfaceY=head,
                permittedWaterCeilingY=head if head is not None else bed,
                waterDataComplete=True,
                inlandWaterEnabled=True,
                sourceWaterDataAvailable=True,
                sourceWaterPixelKnown=True,
                candidatePolicy="mapped-water-band-v1",
                candidateMinY=low if high is not None and low < high else None,
                candidateMaxYExclusive=high
                if high is not None and low < high
                else None,
            )
            mapped.update(mapped_changes or {})
            observed = dict(
                x=x,
                z=z,
                visibleY=max(visible, default=None),
                visibleBlockId=states[max(visible)]["blockId"] if visible else None,
                visibleHasFluid=bool(visible and states[max(visible)]["fluidId"]),
                groundY=max(ground, default=None),
                groundBlockId="minecraft:stone" if ground else None,
                unknownGround=not ground,
                surfaceWater="ice-covered-water"
                if ice and wet
                else "ice"
                if ice
                else "open-water"
                if wet
                else "dry-ground",
                waterTopY=top,
                waterSource=states[top]["source"] if top is not None else None,
                waterAmount=states[top]["amount"] if top is not None else None,
                iceY=max(ice, default=None),
                waterRunBottomY=bottom,
                waterFloorY=floor,
                waterDepthVoxels=top - floor
                if top is not None and floor is not None
                else None,
                floorAirGaps=sum(
                    value["air"]
                    for y, value in states.items()
                    if floor is not None and top is not None and floor < y < top
                ),
                floorOtherFluidVoxels=0,
                floorWaterloggedVoxels=sum(
                    value["waterlogged"] for value in states.values()
                ),
                biomeId="minecraft:plains",
                sampleY=top if top is not None else bed + 1,
                oceanMonumentBiomeEligible=False,
                oceanBiome=False,
                treeCover=False,
                fluidIntervals=[],
            )
            columns.append(
                dict(
                    x=x,
                    z=z,
                    mapped=mapped,
                    modelReferenceError=None,
                    observed=observed,
                    mappedBed=dict(states[bed], y=bed)
                    if min_y <= bed < max_y
                    else None,
                    belowMappedBed=dict(states[bed - 1], y=bed - 1)
                    if min_y <= bed - 1 < max_y
                    else None,
                    intervals=runs,
                )
            )
    budget = water_policy.preflight(bounds, min_y, max_y)
    return dict(
        budget,
        schemaVersion=1,
        kind="water-placement-columns-v1",
        policyVersion="water-placement-v1",
        phase="server-post-tick-after-full-v1",
        tick=143,
        gameTime=721,
        haloChunks=2,
        sourceReferencePolicyVersion="production-source-reference-v11",
        modelReferencePhase="water-placement-model-reference-v1",
        modelReferenceClock=dict(tick=143, gameTime=721),
        candidatePolicy="mapped-water-band-v1",
        profileMatchesRetained=True,
        profile={},
        requestedProfile={},
        generationVersion=None,
        columns=columns,
    )


def inventory():
    return dict(
        schemaVersion=1,
        kind="source-input-inventory",
        id="generation",
        phase="generation",
        scope="conservative-batch",
        identityPolicy="sha256-of-exact-decoder-input-bytes-v1",
        recordCount=1,
        stableBatchIdentity=True,
        changedKeys=0,
        missingKeys=0,
        records=[
            dict(
                id="input-0",
                dataset="height",
                provider="https://example.org/height",
                zoom=10,
                resource="0/0",
                observations=1,
                versions=[dict(sha256="a" * 64, bytes=123)],
                changedBytes=False,
                outcomes=["decoded"],
                origins=["disk"],
            )
        ],
    )


def install(root, captured=None):
    captured = captured or document()
    relative = "verification/water-placement/columns.json.gz"
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(captured, separators=(",", ":")).encode()
    path.write_bytes(gzip.compress(raw, mtime=0))
    evidence = {
        key: deepcopy(value) for key, value in captured.items() if key != "columns"
    }
    evidence.update(
        kind="water-placement-evidence",
        columns=dict(
            path=relative,
            sha256=digest(path),
            bytes=path.stat().st_size,
            decodedBytes=len(raw),
        ),
    )
    for field, name in (
        ("sourceInventory", "source-inventory"),
        ("modelSourceInventory", "model-source-inventory"),
    ):
        target = path.parent / (name + ".json")
        target.write_text(json.dumps(inventory()) + "\n", encoding="utf-8")
        evidence[field] = dict(
            path=target.relative_to(root).as_posix(),
            sha256=digest(target),
            bytes=target.stat().st_size,
        )
    request = dict(
        waterPlacement=water_policy.preflight(
            captured["blockBounds"], captured["minY"], captured["maxYExclusive"]
        )
    )
    receipt = dict(
        phase=captured["phase"], tick=captured["tick"], gameTime=captured["gameTime"]
    )
    return evidence, request, receipt


class WaterFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="water capture with spaces ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
