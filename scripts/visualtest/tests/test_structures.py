"""Structure census invariants, halo distances and north-up rendering."""

import json
import random
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import visualtest.verification.structures as structures
from visualtest.maps.survey_png import _decode
from visualtest.previews.bundle import digest
from visualtest.tests.test_structures_verification import install_structure_evidence


def start(cx, cz, name="minecraft:monument", box=None):
    return dict(
        id=name,
        startChunkX=cx,
        startChunkZ=cz,
        bounds=box
        or dict(
            minX=cx * 16,
            minY=30,
            minZ=cz * 16,
            maxXInclusive=cx * 16 + 6,
            maxYInclusive=60,
            maxZInclusive=cz * 16 + 6,
        ),
    )


class StructuresTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="structures ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.retained = self.root / "world"
        self.retained.mkdir()
        self.bounds = dict(minX=-17, minZ=-17, maxXExclusive=16, maxZExclusive=16)
        self.request = dict(
            blockBounds=self.bounds,
            haloChunks=1,
            structures=dict(generateStructures=True, villages=False),
        )
        footprint = structures._footprint(self.bounds, 1)
        chunks = [
            dict(x=x, z=z, complete=True, generation_failed=False)
            for z in range(footprint["minZ"] // 16, footprint["maxZExclusive"] // 16)
            for x in range(footprint["minX"] // 16, footprint["maxXExclusive"] // 16)
        ]
        self.receipt = dict(
            phase=structures.PHASE,
            tick=143,
            gameTime=721,
            probes=dict(structures={}),
            footprint=dict(
                complete=True,
                requested_chunk_count=len(chunks),
                completed_chunk_count=len(chunks),
                chunks=chunks,
            ),
        )
        (self.retained / "verification-observations.json").write_text(
            json.dumps(self.receipt), encoding="utf-8"
        )

    def install(self, starts=None, mutate_generation=None):
        return install_structure_evidence(
            self.retained,
            self.request,
            starts=starts,
            mutate_generation=mutate_generation,
        )

    def load(self, evidence):
        return structures.load_evidence(
            self.retained, evidence, self.request, self.receipt
        )

    def alter_document(self, evidence, edit):
        path = self.retained / "data/structures.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        edit(document)
        path.write_text(json.dumps(document), encoding="utf-8")
        evidence["startRecords"].update(sha256=digest(path), bytes=path.stat().st_size)

    def analyze(self, evidence):
        target = self.root / "probe"
        target.mkdir()
        result = dict(
            worldId="test-world", clock=dict(tick=143, gameTime=721), evidence=[]
        )
        structures.write_analysis(
            self.root,
            self.retained,
            target,
            evidence,
            self.request,
            self.receipt,
            result,
        )
        return result

    def test_duplicate_start_counts_once_and_two_ids_at_one_origin_survive(self):
        evidence = self.install(
            [start(0, 0), start(0, 0), start(0, 0, "minecraft:village_plains")]
        )
        evidence["uniqueStartCount"] = 2
        evidence["generation"]["unexpectedStartCount"] = 1
        self.alter_document(
            evidence, lambda d: d["generation"].update(unexpectedStartCount=1)
        )
        result = self.analyze(evidence)
        self.assertEqual(2, result["counts"]["scoredStarts"])
        self.assertEqual(1, len(result["observations"]))
        self.assertEqual(2, result["observations"][0]["values"]["startCount"])
        self.assertEqual(2, len(result["observations"][0]["details"]["starts"]))
        self.assertTrue(
            all(
                row["nearestDistanceBlocks"] is None
                for row in result["nearestNeighbors"]
            )
        )

    def test_conflicting_duplicate_is_not_silently_overwritten(self):
        changed = start(0, 0)
        changed["bounds"]["maxXInclusive"] += 1
        evidence = self.install([start(0, 0), changed])
        with self.assertRaisesRegex(ValueError, "Conflicting duplicate"):
            self.load(evidence)

    def test_negative_unaligned_bounds_and_exclusive_upper_edges(self):
        crossing = start(
            -2,
            0,
            box=dict(
                minX=-32,
                minY=30,
                minZ=0,
                maxXInclusive=-17,
                maxYInclusive=60,
                maxZInclusive=6,
            ),
        )
        evidence = self.install(
            [start(-1, -1), start(0, 0), start(1, 0), start(0, 1), crossing]
        )
        result = self.analyze(evidence)
        self.assertEqual(2, result["counts"]["scoredStarts"])
        self.assertEqual(1, result["counts"]["crossingBoxes"])
        self.assertEqual(5, result["counts"]["observedStarts"])
        self.assertEqual(33 * 33, result["scoredAreaColumns"])
        self.assertEqual(
            (-48, -48, 32, 32),
            tuple(
                result["surveyedFootprint"][k]
                for k in ("minX", "minZ", "maxXExclusive", "maxZExclusive")
            ),
        )

    def test_halo_same_type_neighbor_is_sixteen_and_other_id_does_not_substitute(self):
        rows = [
            dict(id="minecraft:monument", startChunkX=0, startChunkZ=0),
            dict(id="minecraft:monument", startChunkX=1, startChunkZ=0),
            dict(id="minecraft:village_plains", startChunkX=0, startChunkZ=0),
        ]
        observed = structures._footprint(self.bounds, 1)
        neighbors = structures.nearest_neighbors(rows, self.bounds, observed)
        self.assertEqual(16, neighbors[0]["nearestDistanceBlocks"])
        self.assertFalse(neighbors[0]["edgeCensored"])
        self.assertIsNone(neighbors[1]["nearestDistanceBlocks"])
        self.assertTrue(neighbors[1]["edgeCensored"])
        legacy = structures.nearest_neighbors(rows, self.bounds)
        self.assertTrue(legacy[0]["edgeCensored"])

    def test_exact_neighbor_search_matches_brute_force_and_tie_order(self):
        rng = random.Random(16)
        points = sorted(
            set((rng.randrange(-20, 20), rng.randrange(-20, 20)) for _ in range(250))
        )
        rows = [
            dict(id="minecraft:monument", startChunkX=x, startChunkZ=z)
            for x, z in points
        ]
        bounds = dict(minX=-512, minZ=-512, maxXExclusive=512, maxZExclusive=512)
        neighbors = structures.nearest_neighbors(rows, bounds)
        for row in neighbors:
            x, z = row["startChunkX"], row["startChunkZ"]
            squared, nx, nz = min(
                ((x - cx) ** 2 + (z - cz) ** 2, cx, cz)
                for cx, cz in points
                if (cx, cz) != (x, z)
            )
            self.assertAlmostEqual(squared**0.5 * 16, row["nearestDistanceBlocks"])
            self.assertEqual(
                (nx, nz), (row["neighborStartChunkX"], row["neighborStartChunkZ"])
            )

    def test_missing_non_full_duplicate_or_failed_chunks_fail(self):
        evidence = self.install()
        edits = [
            lambda r: r["footprint"]["chunks"].pop(),
            lambda r: r["footprint"]["chunks"][0].update(complete=False),
            lambda r: r["footprint"]["chunks"][0].update(generation_failed=True),
            lambda r: r["footprint"]["chunks"].__setitem__(
                0, deepcopy(r["footprint"]["chunks"][1])
            ),
        ]
        for edit in edits:
            with self.subTest(edit=edit):
                receipt = deepcopy(self.receipt)
                edit(receipt)
                with self.assertRaisesRegex(ValueError, "FULL"):
                    structures.load_evidence(
                        self.retained, evidence, self.request, receipt
                    )

    def test_invalid_start_bad_flags_and_outside_footprint_fail(self):
        evidence = self.install([start(0, 0)])
        edits = [
            lambda d: d.update(schemaVersion=True),
            lambda d: d.update(schemaVersion=1.0),
            lambda d: d["starts"][0].update(valid=False),
            lambda d: d["starts"][0].update(startInsideInterior=False),
            lambda d: d["starts"][0].update(intersectsInterior=False),
            lambda d: d["starts"][0].update(startChunkX=300),
            lambda d: d["starts"][0]["bounds"].update(maxYInclusive=29),
            lambda d: d["starts"][0].update(startChunkZ=True),
        ]
        for edit in edits:
            with self.subTest(edit=edit):
                evidence = self.install([start(0, 0)])
                self.alter_document(evidence, edit)
                with self.assertRaises(ValueError):
                    self.load(evidence)

    def test_disabled_generation_differs_from_enabled_zero_and_keeps_unexpected(self):
        evidence = self.install([])
        enabled = self.analyze(evidence)
        self.assertFalse(enabled["generation"]["disabled"])
        self.assertEqual(0, enabled["counts"]["observedStarts"])
        self.assertEqual(
            {"minecraft:monument", "minecraft:village_plains"}, set(enabled["byId"])
        )
        self.assertTrue(
            all(value["scoredStarts"] == 0 for value in enabled["byId"].values())
        )
        self.request["structures"]["generateStructures"] = False
        evidence = self.install([start(0, 0)])
        document, starts, _, _, _ = self.load(evidence)
        self.assertTrue(evidence["generation"]["disabled"])
        self.assertEqual(1, evidence["generation"]["unexpectedStartCount"])
        self.assertEqual(1, len(starts))

    def test_clock_header_hash_length_and_policy_tampering_fail(self):
        edits = [
            lambda e: e.update(tick=144),
            lambda e: e["startRecords"].update(sha256="0" * 64),
            lambda e: e["startRecords"].update(bytes=e["startRecords"]["bytes"] + 1),
            lambda e: e["generation"]["structurePolicy"][0].update(actualAllowed=False),
            lambda e: e["surveyedFootprint"].update(chunkCount=0),
        ]
        for edit in edits:
            with self.subTest(edit=edit):
                evidence = self.install([start(0, 0)])
                edit(evidence)
                with self.assertRaises(ValueError):
                    self.load(evidence)

    def test_overlay_north_up_and_separate_origin_and_crossing_symbols(self):
        crossing = start(
            -2,
            0,
            box=dict(
                minX=-32,
                minY=30,
                minZ=1,
                maxXInclusive=-17,
                maxYInclusive=60,
                maxZInclusive=4,
            ),
        )
        evidence = self.install([start(0, 0), crossing])
        self.analyze(evidence)
        width, height, pixels = _decode((self.root / "probe/overlay.png").read_bytes())
        self.assertEqual((33, 33), (width, height))

        def at(x, z):
            return tuple(
                pixels[
                    ((z + 17) * width + x + 17) * 4 : ((z + 17) * width + x + 17) * 4
                    + 4
                ]
            )

        self.assertEqual(structures.COLORS["scoredOrigin"], at(0, 0))
        self.assertEqual(structures.COLORS["crossingBox"], at(-17, 1))
        self.assertEqual(structures.COLORS["background"], at(-17, -17))


if __name__ == "__main__":
    unittest.main()
