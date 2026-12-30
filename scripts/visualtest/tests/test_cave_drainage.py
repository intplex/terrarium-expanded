"""Geometric cave-path acceptance using retained synthetic volumes."""

import gzip
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.verification.cave_drainage as caves
import visualtest.verification.caves.paths as cave_analysis_paths
import visualtest.verification.caves.policy as cave_analysis_policy
import visualtest.verification.caves.search as cave_analysis_search
import visualtest.verification.caves.volume as cave_analysis_volume
from visualtest.previews.bundle import digest

PALETTE = [
    {
        "blockId": "minecraft:stone",
        "state": "stone",
        "category": "solid",
        "fluidId": "minecraft:empty",
        "source": False,
        "amount": 0,
        "collision": "full",
    },
    {
        "blockId": "minecraft:air",
        "state": "air",
        "category": "air",
        "fluidId": "minecraft:empty",
        "source": False,
        "amount": 0,
        "collision": "empty",
    },
    {
        "blockId": "minecraft:water",
        "state": "water[level=0]",
        "category": "plain-water",
        "fluidId": "minecraft:water",
        "source": True,
        "amount": 8,
        "collision": "empty",
    },
    {
        "blockId": "minecraft:oak_slab",
        "state": "oak_slab[waterlogged=true]",
        "category": "waterlogged",
        "fluidId": "minecraft:water",
        "source": True,
        "amount": 8,
        "collision": "partial",
    },
    {
        "blockId": "minecraft:oak_fence",
        "state": "oak_fence",
        "category": "uncertain",
        "fluidId": "minecraft:empty",
        "source": False,
        "amount": 0,
        "collision": "partial",
    },
]


def document(cells=None, overrides=None, *, bounds=(-2, -1, 2, 2), missing=()):
    cells, overrides = cells or {}, overrides or {}
    selected = dict(zip(("minX", "minZ", "maxXExclusive", "maxZExclusive"), bounds))
    b = cave_analysis_policy.preflight(selected, 0, 0, 12)["observedBounds"]
    columns = []
    for z in range(b["minZ"], b["maxZExclusive"]):
        for x in range(b["minX"], b["maxXExclusive"]):
            if (x, z) in missing:
                continue
            column = {
                "x": x,
                "z": z,
                "terrainY": 8,
                "effectiveSolidTopY": 8,
                "mappedWaterSurfaceY": None,
                "oceanMask": False,
                "inlandWaterInterior": False,
                "waterDataComplete": True,
                "waterBodyKind": "NONE",
                "inlandWaterY": None,
            }
            column.update(overrides.get((x, z), {}))
            column["permittedWaterCeilingY"] = (
                column["mappedWaterSurfaceY"]
                if column["mappedWaterSurfaceY"] is not None
                else column["effectiveSolidTopY"]
            )
            runs = []
            for y in range(12):
                code = cells.get((x, y, z), 0)
                if runs and code == runs[-1][2]:
                    runs[-1][1] = y + 1
                else:
                    runs.append([y, y + 1, code])
            column["runs"] = runs
            columns.append(column)
    return {
        "schemaVersion": 1,
        "kind": "cave-volume-v1",
        "policyVersion": "cave-volume-v1",
        "blockBounds": selected,
        "observedBounds": b,
        "haloChunks": 0,
        "minY": 0,
        "maxYExclusive": 12,
        "tick": 24,
        "gameTime": 24,
        "palette": deepcopy(PALETTE),
        "columns": columns,
    }


def shaft(*, barrier=None, diagonal=False, missing=()):
    cells = {
        (-1, 7, 0): 1,
        (-1, 6, 0): 2,
        (-1, 5, 0): 2,
        (0, 5, 0): 1,
        (0, 4, 0): 1,
        (0, 3, 0): 1,
    }
    if barrier is not None:
        cells[(0, 5, 0)] = barrier
    if diagonal:
        del cells[(0, 5, 0)]
    overrides = {
        (-1, 0): {"effectiveSolidTopY": 2, "mappedWaterSurfaceY": 6},
        (0, 0): {"effectiveSolidTopY": 4, "mappedWaterSurfaceY": 6},
    }
    return document(cells, overrides, missing=missing)


def roof(*, lower_head=False):
    cells = {(0, y, 0): 2 for y in range(3, 9)}
    cells[(0, 9, 0)] = 1
    cells.update({(x, 3, 0): 1 for x in range(1, 4)})
    cells.update({(3, y, 0): 1 for y in range(4, 8)})
    cells.update({(4, y, 0): 1 for y in range(5, 8)})
    overrides = {
        (0, 0): {"effectiveSolidTopY": 1, "mappedWaterSurfaceY": 8},
        (1, 0): {
            "effectiveSolidTopY": 1 if lower_head else 3,
            "mappedWaterSurfaceY": 4 if lower_head else None,
        },
        (2, 0): {"effectiveSolidTopY": 3},
        (4, 0): {"effectiveSolidTopY": 6, "mappedWaterSurfaceY": 8},
    }
    return document(cells, overrides, bounds=(-1, -1, 6, 2))


class CaveDrainageTests(unittest.TestCase):
    def analyze(self, raw, **options):
        volume = cave_analysis_volume.decode_volume(raw)
        result, paths = cave_analysis_search.analyze_volume(volume, **options)
        for path in paths:
            self.assertTrue(cave_analysis_paths.replay_path(volume, path))
        return volume, result, paths

    def test_open_shaft_crosses_negative_chunk_plane_and_every_path_replays(self):
        volume, result, paths = self.analyze(shaft())
        self.assertEqual("routes-observed", result["outcome"])
        self.assertEqual("complete", result["status"])
        self.assertEqual(1, len(paths))
        self.assertEqual(
            {"blocked": 1, "open": 1, "submerged": 0, "uncertain": 0},
            result["counts"]["bedStatuses"],
        )
        self.assertEqual(0, paths[0]["chunkCrossings"][0]["plane"])
        self.assertEqual([-1, 0], paths[0]["chunkCrossings"][0]["fromChunk"])
        self.assertEqual([0, 0], paths[0]["chunkCrossings"][0]["toChunk"])
        self.assertTrue(
            all(s["y"] <= s["highestPermittedY"] for s in paths[0]["steps"])
        )
        altered = deepcopy(paths[0])
        altered["steps"][2]["highestPermittedY"] += 1
        with self.assertRaises(ValueError):
            cave_analysis_paths.replay_path(volume, altered)

    def test_diagonal_gap_is_not_face_connected(self):
        _, result, paths = self.analyze(shaft(diagonal=True))
        self.assertEqual("no-route-observed-within-bounds", result["outcome"])
        self.assertEqual([], paths)

    def test_lower_downstream_head_prevents_reascending(self):
        _, result, paths = self.analyze(roof(lower_head=True))
        self.assertEqual([], paths)
        self.assertEqual("no-route-observed-within-bounds", result["outcome"])

    def test_higher_head_revisits_a_voxel_reached_first_by_lower_head(self):
        cells = {(0, 4, 0): 2, (0, 5, 0): 1, (0, 9, 2): 1}
        cells.update({(0, y, 2): 2 for y in range(4, 9)})
        cells.update({(1, 4, z): 1 for z in range(3)})
        cells.update({(x, 4, 0): 1 for x in range(1, 4)})
        cells.update({(3, y, 0): 1 for y in range(5, 8)})
        cells.update({(4, y, 0): 1 for y in range(5, 8)})
        overrides = {
            (0, 0): {"effectiveSolidTopY": 1, "mappedWaterSurfaceY": 4},
            (0, 2): {"effectiveSolidTopY": 1, "mappedWaterSurfaceY": 8},
            (4, 0): {"effectiveSolidTopY": 6, "mappedWaterSurfaceY": 8},
        }
        _, _, paths = self.analyze(document(cells, overrides, bounds=(-1, -1, 6, 4)))
        self.assertEqual(1, len(paths))
        self.assertEqual(8, paths[0]["source"]["initialHeadY"])
        self.assertEqual(2, paths[0]["source"]["z"])

    def test_initial_head_caps_to_connected_lower_mapped_water(self):
        raw = shaft()
        flowing = deepcopy(PALETTE[2])
        flowing.update(source=False, amount=7, fluidId="minecraft:flowing_water")
        raw["palette"].append(flowing)
        for column in raw["columns"]:
            if (column["x"], column["z"]) == (-1, 0):
                column["runs"] = [
                    [0, 5, 0],
                    [5, 6, 2],
                    [6, 7, 5],
                    [7, 9, 2],
                    [9, 10, 1],
                    [10, 12, 0],
                ]
        _, _, paths = self.analyze(raw)
        self.assertEqual(1, len(paths))
        self.assertEqual(8, paths[0]["source"]["observedSurfaceY"])
        self.assertEqual(6, paths[0]["source"]["initialHeadY"])

    def test_disconnected_lower_pool_cannot_replace_upper_surface_seed(self):
        raw = shaft()
        for column in raw["columns"]:
            if (column["x"], column["z"]) == (-1, 0):
                column["runs"] = [
                    [0, 5, 0],
                    [5, 7, 2],
                    [7, 8, 1],
                    [8, 9, 0],
                    [9, 11, 2],
                    [11, 12, 1],
                ]
        _, result, paths = self.analyze(raw)
        self.assertEqual([], paths)
        self.assertEqual(0, result["counts"]["surfaceSources"])

    def test_dry_roof_limits_local_passage_without_lowering_carried_head(self):
        _, result, paths = self.analyze(roof())
        self.assertEqual(1, len(paths))
        steps = paths[0]["steps"]
        low = next(s for s in steps if s["x"] == 1)
        self.assertEqual(3, low["highestPermittedY"])
        self.assertEqual(8, low["carriedHeadY"])
        self.assertTrue(any(s["x"] == 3 and s["y"] >= 6 for s in steps))
        self.assertEqual("routes-observed", result["outcome"])

    def test_waterlogged_barrier_blocks_plain_water_paths(self):
        _, result, paths = self.analyze(shaft(barrier=3))
        self.assertEqual([], paths)
        self.assertEqual("complete", result["status"])

    def test_uncertain_shape_and_missing_neighbor_are_incomplete(self):
        _, result, paths = self.analyze(shaft(barrier=4))
        self.assertEqual([], paths)
        self.assertIn(
            "ambiguous-collision-or-mapped-policy",
            result["search"]["incompleteReasons"],
        )
        _, result, paths = self.analyze(shaft(missing=((0, 0),)))
        self.assertEqual("incomplete-search", result["outcome"])
        self.assertGreater(result["search"]["unobservedEdgeEncounters"], 0)
        self.assertEqual(1, result["counts"]["missingColumns"])

    def test_search_budget_distinct_from_empty_candidates(self):
        _, result, paths = self.analyze(shaft(), max_visits=0)
        self.assertEqual([], paths)
        self.assertEqual("incomplete-search", result["outcome"])
        self.assertIn(
            "search-visit-budget-exhausted", result["search"]["incompleteReasons"]
        )
        _, result, _ = self.analyze(document())
        self.assertEqual("empty-candidates", result["outcome"])
        self.assertEqual("complete", result["status"])
        self.assertEqual(0, result["search"]["visits"])

    def test_water_filled_lower_cavity_and_submerged_bed(self):
        raw = shaft()
        for column in raw["columns"]:
            if (column["x"], column["z"]) == (0, 0):
                column["runs"] = [[0, 3, 0], [3, 6, 2], [6, 12, 0]]
        _, result, paths = self.analyze(raw)
        self.assertEqual(1, result["counts"]["bedStatuses"]["submerged"])
        self.assertEqual("plain-water", paths[0]["steps"][-1]["category"])

    def test_replay_rejects_fabricated_bed_and_omitted_chunk_plane(self):
        volume, _, paths = self.analyze(shaft())
        for change in ("bed", "crossings"):
            changed = deepcopy(paths[0])
            if change == "bed":
                changed["bed"]["y"] = 5
            else:
                changed["chunkCrossings"] = []
            with self.assertRaises(ValueError):
                cave_analysis_paths.replay_path(volume, changed)

    def test_compressed_runs_hash_and_retained_artifacts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "volume.json.gz"
            path.write_bytes(gzip.compress(json.dumps(shaft()).encode()))
            volume = cave_analysis_volume.load_volume(
                path, expected_sha256=digest(path), expected_tick=24
            )
            result = caves.write_analysis(
                volume, root / "analysis", voxel_reference={"path": "volume.json.gz"}
            )
            self.assertEqual(2, len(result["evidence"]))
            paths = json.loads((root / "analysis/paths.json").read_text())["paths"]
            self.assertTrue(cave_analysis_paths.replay_path(volume, paths[0]))
            self.assertIn(
                "highest permitted Y", (root / "analysis/cross-section.svg").read_text()
            )
            with self.assertRaises(ValueError):
                cave_analysis_volume.load_volume(path, expected_sha256="0" * 64)
            path.write_bytes(path.read_bytes() + gzip.compress(b"{}"))
            with self.assertRaises(ValueError):
                cave_analysis_volume.load_volume(path)

    def test_bad_runs_and_oversized_volume_reject(self):
        for changed in ("gap", "overlap", "palette", "duplicate", "ceiling"):
            raw = shaft()
            first = raw["columns"][0]
            if changed == "gap":
                first["runs"][0][0] = 1
            elif changed == "overlap":
                first["runs"] = [[0, 8, 0], [7, 12, 0]]
            elif changed == "palette":
                first["runs"][0][2] = 100
            elif changed == "duplicate":
                raw["columns"][1] = deepcopy(first)
            else:
                first["permittedWaterCeilingY"] += 1
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                cave_analysis_volume.decode_volume(raw)
        with self.assertRaisesRegex(ValueError, "smaller rectangle --block-bounds"):
            cave_analysis_policy.preflight(
                dict(minX=0, minZ=0, maxXExclusive=512, maxZExclusive=512), 1, -64, 320
            )

    def test_decoded_gzip_budget_enforced_before_json_parse(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "volume.json.gz"
            path.write_bytes(gzip.compress(b" " * 4096))
            with (
                patch.object(cave_analysis_volume, "MAX_DECODED_BYTES", 100),
                self.assertRaisesRegex(ValueError, "byte budget"),
            ):
                cave_analysis_volume.load_volume(path)


if __name__ == "__main__":
    unittest.main()
