"""Lossless vegetation observations, overlap policies and exact raster alignment."""

import gzip
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.verification.vegetation.metrics as vegetation_analysis_metrics
import visualtest.verification.vegetation.policy as vegetation_analysis_policy
import visualtest.verification.vegetation.presentation as vegetation_presentation
import visualtest.verification.vegetation.reader as vegetation_analysis_reader
import visualtest.verification.vegetation_report as vegetation
from visualtest.maps.survey_png import _decode
from visualtest.previews.bundle import digest


def fixture(bounds=None, min_y=-64, max_y=320):
    bounds = bounds or dict(minX=-2, minZ=-1, maxXExclusive=0, maxZExclusive=1)
    tags = {
        "minecraft:leaves": ["minecraft:oak_leaves"],
        "minecraft:logs": ["minecraft:oak_log"],
        "minecraft:flowers": ["minecraft:oak_leaves", "minecraft:poppy"],
        "minecraft:saplings": ["minecraft:oak_sapling"],
    }
    explicit = {
        "aquatic-plants": ["minecraft:seagrass"],
        "land-plants": ["minecraft:short_grass"],
    }
    policy = dict(
        minecraftVersion="1.21.1",
        precedence=list(vegetation_analysis_policy.CATEGORIES),
        tagBlockIds=tags,
        explicitBlockIds=explicit,
        resolvedBlockIds={
            **dict(zip(vegetation_analysis_policy.CATEGORIES[:4], tags.values())),
            **explicit,
        },
        excludedBlockIds=[
            "minecraft:air",
            "minecraft:cave_air",
            "minecraft:ice",
            "minecraft:snow",
            "minecraft:snow_block",
            "minecraft:void_air",
        ],
    )
    columns = []
    for z in range(bounds["minZ"], bounds["maxZExclusive"]):
        for x in range(bounds["minX"], bounds["maxXExclusive"]):
            columns.append(
                dict(
                    x=x,
                    z=z,
                    groundY=0,
                    groundBlockId="minecraft:stone",
                    unknownGround=False,
                    visibleY=0,
                    visibleBlockId="minecraft:stone",
                    biomeId="minecraft:forest",
                    sampleY=1,
                    categories={
                        name: dict(
                            highestY=None,
                            highestBlockId=None,
                            voxelCount=0,
                            waterloggedVoxels=0,
                        )
                        for name in vegetation_analysis_policy.CATEGORIES
                    },
                    highestPlantCategory=None,
                    highestPlantY=None,
                    highestPlantBlockId=None,
                    canopyHeight=None,
                    waterloggedVoxels=0,
                    unmatchedCover={},
                )
            )
    if columns:
        row = columns[0]
        row.update(
            visibleY=7,
            visibleBlockId="minecraft:snow",
            highestPlantCategory="leaves",
            highestPlantY=6,
            highestPlantBlockId="minecraft:oak_leaves",
            canopyHeight=6,
        )
        for name in ("leaves", "flowers"):
            row["categories"][name] = dict(
                highestY=6,
                highestBlockId="minecraft:oak_leaves",
                voxelCount=2,
                waterloggedVoxels=0,
            )
        row["categories"]["woody"] = dict(
            highestY=3,
            highestBlockId="minecraft:oak_log",
            voxelCount=3,
            waterloggedVoxels=0,
        )
    if len(columns) > 1:
        row = columns[1]
        row.update(
            visibleY=2,
            visibleBlockId="minecraft:seagrass",
            biomeId="minecraft:plains",
            highestPlantCategory="aquatic-plants",
            highestPlantY=2,
            highestPlantBlockId="minecraft:seagrass",
            waterloggedVoxels=1,
        )
        row["categories"]["aquatic-plants"] = dict(
            highestY=2,
            highestBlockId="minecraft:seagrass",
            voxelCount=1,
            waterloggedVoxels=1,
        )
    if len(columns) > 2:
        columns[2].update(
            visibleY=2,
            visibleBlockId="test:cover",
            unmatchedCover={"test:cover": dict(highestY=2, voxelCount=1)},
        )
    if len(columns) > 3:
        columns[3].update(
            groundY=None,
            groundBlockId=None,
            unknownGround=True,
            categories=None,
            highestPlantCategory=None,
            highestPlantY=None,
            highestPlantBlockId=None,
            canopyHeight=None,
            waterloggedVoxels=None,
            unmatchedCover=None,
        )
    return dict(
        schemaVersion=1,
        kind="vegetation-columns-v1",
        policyVersion=vegetation_analysis_policy.POLICY_VERSION,
        phase=vegetation_analysis_policy.PHASE,
        tick=143,
        gameTime=721,
        blockBounds=deepcopy(bounds),
        minY=min_y,
        maxYExclusive=max_y,
        columnCount=len(columns),
        policy=deepcopy(policy),
        columns=columns,
    )


def encoded_fixture(path, document):
    decoded = (json.dumps(document, separators=(",", ":")) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(decoded, mtime=0))
    return dict(
        path="verification/vegetation/columns.json.gz",
        sha256=digest(path),
        bytes=path.stat().st_size,
        decodedBytes=len(decoded),
    )


class VegetationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="vegetation rows ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.document = fixture()
        self.path = self.root / "world/verification/vegetation/columns.json.gz"

    def test_known_ground_denominator_overlap_waterlogging_and_unmatched_cover(self):
        result = vegetation_analysis_metrics.summarize(
            vegetation_analysis_reader.decode_columns(self.document)
        )
        self.assertEqual(1 / 3, result["counts"]["leafCover"])
        self.assertEqual(3, result["counts"]["leafCoverDenominator"])
        self.assertEqual(1, result["counts"]["unknownGroundColumns"])
        self.assertEqual(2, result["counts"]["categories"]["leaves"]["voxels"])
        self.assertEqual(2, result["counts"]["categories"]["flowers"]["voxels"])
        self.assertEqual(1, result["counts"]["waterloggedPlantVoxels"])
        self.assertEqual(
            dict(columns=1, voxels=1), result["unmatchedCover"]["test:cover"]
        )
        self.assertEqual(1 / 2, result["byBiome"]["minecraft:forest"]["leafCover"])
        self.assertEqual(
            1, result["byBiome"]["minecraft:plains"]["leafCoverDenominator"]
        )

    def test_older_vegetation_policy_remains_readable(self):
        self.document["policy"]["minecraftVersion"] = "1.21.11"
        vegetation_analysis_reader.decode_columns(self.document)
        self.document["policy"]["minecraftVersion"] = "unsupported"
        with self.assertRaisesRegex(ValueError, "Unsupported vegetation"):
            vegetation_analysis_reader.decode_columns(self.document)

    def test_zero_eligible_columns_are_unavailable(self):
        for row in self.document["columns"]:
            for key in (
                "groundY",
                "groundBlockId",
                "categories",
                "highestPlantCategory",
                "highestPlantY",
                "highestPlantBlockId",
                "canopyHeight",
                "waterloggedVoxels",
                "unmatchedCover",
            ):
                row[key] = None
            row["unknownGround"] = True
        result = vegetation_analysis_metrics.summarize(
            vegetation_analysis_reader.decode_columns(self.document)
        )
        self.assertIsNone(result["counts"]["leafCover"])
        self.assertEqual(0, result["counts"]["leafCoverDenominator"])
        self.assertTrue(
            all(
                c["columnDenominator"] == 0
                for c in result["counts"]["categories"].values()
            )
        )

    def test_highest_category_uses_y_before_precedence(self):
        row = self.document["columns"][0]
        row.update(
            visibleY=8,
            visibleBlockId="minecraft:oak_log",
            highestPlantCategory="woody",
            highestPlantY=8,
            highestPlantBlockId="minecraft:oak_log",
        )
        row["categories"]["woody"].update(highestY=8)
        vegetation_analysis_reader.decode_columns(self.document)
        self.assertEqual(6, row["canopyHeight"])

    def test_corrupt_rows_and_policies_reject(self):
        cases = [
            lambda d: d.update(schemaVersion=True),
            lambda d: d.update(schemaVersion=1.0),
            lambda d: d["columns"].pop(),
            lambda d: d["columns"].reverse(),
            lambda d: d["columns"][0].update(x=True),
            lambda d: d["columns"][0].update(canopyHeight=7),
            lambda d: d["columns"][0].update(highestPlantCategory="flowers"),
            lambda d: d["columns"][0]["categories"]["leaves"].update(highestY=0),
            lambda d: d["columns"][0]["categories"]["leaves"].update(
                highestBlockId="minecraft:snow"
            ),
            lambda d: d["columns"][0]["categories"]["leaves"].update(voxelCount=7),
            lambda d: d["columns"][1].update(waterloggedVoxels=0),
            lambda d: d["columns"][2].update(
                unmatchedCover={"minecraft:snow": dict(highestY=2, voxelCount=1)}
            ),
            lambda d: d["columns"][2].update(
                unmatchedCover={"minecraft:oak_leaves": dict(highestY=2, voxelCount=1)}
            ),
            lambda d: d["columns"][3].update(canopyHeight=0),
            lambda d: d["columns"][3].update(unknownGround=False),
            lambda d: d["columns"][0].update(sampleY=320),
            lambda d: d["policy"]["resolvedBlockIds"]["leaves"].append(
                "minecraft:snow"
            ),
            lambda d: d["policy"]["precedence"].reverse(),
            lambda d: d.update(columnCount=1),
            lambda d: d.update(phase="after-snapshot"),
        ]
        for position, mutate in enumerate(cases):
            with self.subTest(case=position):
                value = deepcopy(self.document)
                mutate(value)
                with self.assertRaises(ValueError):
                    vegetation_analysis_reader.decode_columns(value)

    def test_gzip_budget_hash_truncation_duplicates_and_trailing_stream(self):
        encoded_fixture(self.path, self.document)
        self.assertEqual(
            self.document,
            vegetation_analysis_reader.load_columns(
                self.path, expected_sha256=digest(self.path)
            ),
        )
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            vegetation_analysis_reader.load_columns(self.path, expected_sha256="0" * 64)
        original = self.path.read_bytes()
        for data in (
            original[:-1],
            original + original,
            original + b"junk",
            gzip.compress(b'{"x":1,"x":2}'),
            gzip.compress(b'{"x":NaN}'),
        ):
            self.path.write_bytes(data)
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                vegetation_analysis_reader.load_columns(self.path)
        self.path.write_bytes(original)
        with (
            patch.object(vegetation_analysis_reader, "MAX_DECODED_BYTES", 128),
            self.assertRaisesRegex(ValueError, "budget"),
        ):
            vegetation_analysis_reader.load_columns(self.path)
        with (
            patch.object(vegetation_analysis_reader, "MAX_COMPRESSED_BYTES", 128),
            self.assertRaisesRegex(ValueError, "budget"),
        ):
            vegetation_analysis_reader.load_columns(self.path)

    def test_preflight_rejects_oversized_scan(self):
        for bounds, lo, hi in (
            (dict(minX=0, minZ=0, maxXExclusive=129, maxZExclusive=129), -64, 320),
            (dict(minX=0, minZ=0, maxXExclusive=128, maxZExclusive=128), -64, 320),
        ):
            with self.assertRaisesRegex(ValueError, "smaller"):
                vegetation_analysis_policy.preflight(bounds, lo, hi)

    def test_impossible_overlap_and_boolean_derived_height_reject(self):
        for mutate in (
            lambda d: d["columns"][0]["categories"]["flowers"].update(highestY=5),
            lambda d: d["columns"][0]["categories"]["flowers"].update(
                highestBlockId="minecraft:poppy"
            ),
            lambda d: d["columns"][0].update(canopyHeight=True),
        ):
            value = deepcopy(self.document)
            mutate(value)
            with self.assertRaises(ValueError):
                vegetation_analysis_reader.decode_columns(value)

    def test_maps_and_coordinate_records_keep_exact_row_major_block_ids(self):
        reference = encoded_fixture(self.path, self.document)
        evidence = {
            key: value
            for key, value in self.document.items()
            if key not in ("columns", "kind")
        }
        evidence.update(kind="vegetation-evidence", columns=reference)
        request = dict(
            vegetation=vegetation_analysis_policy.preflight(
                self.document["blockBounds"], -64, 320
            )
        )
        receipt = dict(phase=vegetation_analysis_policy.PHASE, tick=143, gameTime=721)
        output = self.root / "output"
        probe = output / "probes/vegetation"
        probe.mkdir(parents=True)
        result = dict(
            worldId="world-1", clock=dict(tick=143, gameTime=721), evidence=[]
        )
        vegetation.write_analysis(
            output, self.root / "world", probe, evidence, request, receipt, result
        )
        self.assertEqual(
            self.path.read_bytes(), (probe / "columns.json.gz").read_bytes()
        )
        width, height, rgba = _decode((probe / "cover.png").read_bytes())
        self.assertEqual((2, 2), (width, height))
        self.assertEqual(
            bytes(
                sum(
                    (
                        list(vegetation_analysis_policy.COLORS[name])
                        for name in ("leaves", "aquatic-plants", "bare", "unknown")
                    ),
                    [],
                )
            ),
            rgba,
        )
        _, _, canopy = _decode((probe / "canopy-height.png").read_bytes())
        self.assertEqual(bytes(vegetation_presentation.canopy_color(6)), canopy[:4])
        self.assertEqual(bytes(vegetation_analysis_policy.COLORS["bare"]), canopy[8:12])
        self.assertNotEqual(canopy[8:12], canopy[12:16])
        row = result["observations"][0]
        self.assertEqual("minecraft:oak_leaves", row["values"]["highestPlantBlockId"])
        self.assertEqual(
            {"leaves", "flowers", "woody"}, set(row["details"]["categories"])
        )
        self.assertEqual(1 / 3, result["counts"]["leafCover"])
        self.assertIn("overlap", result["interpretation"])
        another = output / "probes/vegetation-too-large"
        another.mkdir()
        with (
            patch.object(vegetation, "MAX_RESULT_BYTES", 128),
            self.assertRaisesRegex(ValueError, "coordinate-reader budget"),
        ):
            vegetation.write_analysis(
                output,
                self.root / "world",
                another,
                evidence,
                request,
                receipt,
                dict(
                    worldId="world-1", clock=dict(tick=143, gameTime=721), evidence=[]
                ),
            )


if __name__ == "__main__":
    unittest.main()
