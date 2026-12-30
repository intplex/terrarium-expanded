"""Hand-authored model observations and input identities."""

import hashlib
from pathlib import Path

SCRIPT_ROOT = Path(__file__).parents[2]

BOUNDS = dict(minX=-20, minZ=-20, maxXExclusive=13, maxZExclusive=-11)

SEED = "9007199254740993"

SEA_LEVEL = 71

SOURCE_POLICY = "production-source-reference-v11"

EXTRACTION_POLICY = "generated-columns-v2"

PRODUCTION_IDENTITY = dict(
    schemaVersion=1,
    kind="shared-production-identity",
    policy="common-loaded-class-bytes-v1",
    status="complete",
    sha256="c" * 64,
    classes=41,
)

MODEL_FIELDS = (
    "terrainY",
    "effectiveSolidTopY",
    "oceanMask",
    "waterBodyKind",
    "inlandWaterInterior",
    "inlandWaterY",
    "mappedWaterSurfaceY",
)


def frozen_column(x, z):
    """Hand-authored accepted references, including different refined/bed heights.

    This frozen output fixture tests the offline comparison contract; production
    refinement itself is exercised by the Java terrain tests and real pilot.
    """
    if x < -12:
        terrain, bed, ocean, kind, interior, inland = 60, 58, True, "NONE", False, None
    elif x < -4:
        # Accepted coastline correction: raw low elevation has become land.
        terrain, bed, ocean, kind, interior, inland = 72, 72, False, "NONE", False, None
    elif x < 4:
        terrain, bed, ocean, kind, interior, inland = 78, 76, False, "LAKE", True, 82
    elif x < 12:
        # Isolated-column refinement and mapped-bed adjustment remain separate.
        terrain, bed, ocean, kind, interior, inland = 88, 87, False, "NONE", False, None
    else:
        terrain, bed, ocean, kind, interior, inland = 73, 72, False, "RIVER", False, 75
    return dict(
        x=x,
        z=z,
        terrainY=terrain,
        effectiveSolidTopY=bed,
        oceanMask=ocean,
        waterBodyKind=kind,
        inlandWaterInterior=interior,
        inlandWaterY=inland,
        mappedWaterSurfaceY=SEA_LEVEL - 1 if ocean else inland,
        waterDataComplete=True,
    )


def observed_column(model):
    bed, water = model["effectiveSolidTopY"], model["mappedWaterSurfaceY"]
    return dict(
        x=model["x"],
        z=model["z"],
        groundY=bed,
        groundBlockId="minecraft:stone",
        unknownGround=False,
        visibleY=water if water is not None else bed,
        visibleBlockId="minecraft:water" if water is not None else "minecraft:stone",
        visibleHasFluid=water is not None,
        treeCover=False,
        waterTopY=water,
        waterSource=True if water is not None else None,
        waterAmount=8 if water is not None else None,
        iceY=None,
        waterRunBottomY=bed + 1 if water is not None else None,
        waterFloorY=bed if water is not None else None,
        waterDepthVoxels=water - bed if water is not None else None,
        surfaceWater="open-water" if water is not None else "dry-ground",
        floorAirGaps=0,
        floorOtherFluidVoxels=0,
        floorWaterloggedVoxels=0,
        biomeId="minecraft:ocean" if model["oceanMask"] else "minecraft:plains",
        sampleY=water if water is not None else bed + 1,
        oceanBiome=model["oceanMask"],
        oceanMonumentBiomeEligible=False,
        fluidIntervals=[],
    )


def source_inventory(phase="source-reference", *, changed=False):
    records = []
    for dataset, resource, payload in (
        ("terrarium", "10/511/511", b"frozen terrain decoder input"),
        ("surface-water", "10/511/511", b"frozen water decoder input"),
        ("osm-coastline-mask", "6/31/31", b"frozen coastline decoder input"),
        ("runtime-config", "terrarium-expanded.properties", b"shared-tile-threads=4\n"),
        ("recovery-rules", "bad_tile_registry/cache.bin", b"frozen no recovery rules"),
    ):
        records.append(
            dict(
                id="input-" + str(len(records)),
                dataset=dataset,
                provider="https://example.test/" + dataset,
                zoom=-1 if dataset in ("runtime-config", "recovery-rules") else 10,
                resource=resource,
                observations=1,
                versions=[
                    dict(sha256=hashlib.sha256(payload).hexdigest(), bytes=len(payload))
                ],
                changedBytes=False,
                outcomes=["decoded"],
                origins=["disk"],
            )
        )
    if changed:
        records[0]["versions"][0]["sha256"] = "f" * 64
    return dict(
        schemaVersion=1,
        kind="source-input-inventory",
        id=phase,
        phase=phase,
        scope="conservative-batch",
        identityPolicy="sha256-of-exact-decoder-input-bytes-v1",
        reconstructsBytes=False,
        perTileEqualitySupported=False,
        recordCount=len(records),
        stableBatchIdentity=True,
        changedKeys=0,
        missingKeys=0,
        records=records,
    )
