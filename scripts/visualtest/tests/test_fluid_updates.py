"""Exact fluid endpoint and coverage acceptance without a Minecraft process."""

import gzip
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.verification.fluid_updates as fluids
import visualtest.verification.fluids.intervals as fluids_intervals
import visualtest.verification.fluids.policy as fluids_policy
import visualtest.verification.fluids.reader as fluids_reader
from visualtest.maps.survey_png import _decode
from visualtest.previews.bundle import digest

BOUNDS = dict(minX=0, minZ=0, maxXExclusive=2, maxZExclusive=1)
DRY = dict(
    fluidId=None,
    blockId="minecraft:air",
    source=False,
    amount=0,
    waterlogged=False,
    falling=None,
)
WATER = dict(
    fluidId="minecraft:water",
    blockId="minecraft:water",
    source=True,
    amount=8,
    waterlogged=False,
    falling=False,
)
FLOWING = dict(WATER, fluidId="minecraft:flowing_water", source=False, amount=3)
LAVA = dict(WATER, fluidId="minecraft:lava", blockId="minecraft:lava")
LOGGED = dict(WATER, blockId="minecraft:oak_slab", waterlogged=True)


def document(cells=None, *, tick=42, game_time=None):
    cells = cells or {}
    budget = fluids_policy.preflight(BOUNDS, -1, 5, halo_chunks=0)
    columns = []
    for x in range(2):
        runs = []
        for y in range(-1, 5):
            state = cells.get((x, y), DRY)
            if runs and all(
                runs[-1][key] == state[key] for key in fluids_policy.STATE_FIELDS
            ):
                runs[-1]["maxYExclusive"] = y + 1
            else:
                runs.append(dict(state, minY=y, maxYExclusive=y + 1))
        columns.append(
            dict(
                x=x,
                z=0,
                effectiveSolidTopY=0,
                mappedWaterSurfaceY=2,
                waterDataComplete=True,
                intervals=runs,
            )
        )
    return dict(
        budget,
        schemaVersion=1,
        kind="fluid-update-columns-v1",
        policyVersion=fluids_policy.POLICY_VERSION,
        phase=fluids_policy.PHASE,
        tick=tick,
        gameTime=tick + 100 if game_time is None else game_time,
        columns=columns,
    )


def coverage(ticks=1):
    return dict(
        chunks=[
            dict(
                x=0,
                z=0,
                complete=True,
                fullThroughout=True,
                blockTickingThroughout=True,
                observedTicks=ticks + 1,
                interruptedTicks=[],
            )
        ]
    )


def compare(a, b, ticks=1, tracked=None):
    return fluids_intervals.compare_observations(
        a,
        b,
        requested_ticks=ticks,
        coverage=coverage(ticks) if tracked is None else tracked,
    )


def install(root, initial, final, ticks=1, tracked=None):
    refs = {}
    for label, doc in (("initial", initial), ("final", final)):
        relative = "verification/fluid-updates/" + label + ".json.gz"
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(doc, separators=(",", ":")).encode()
        path.write_bytes(gzip.compress(raw, mtime=0))
        refs[label] = dict(
            path=relative,
            sha256=digest(path),
            bytes=path.stat().st_size,
            decodedBytes=len(raw),
        )
    budget = fluids_policy.preflight(BOUNDS, -1, 5, halo_chunks=0)
    evidence = dict(
        budget,
        schemaVersion=1,
        kind="fluid-updates-evidence",
        policyVersion=fluids_policy.POLICY_VERSION,
        phase=fluids_policy.PHASE,
        tick=initial["tick"],
        gameTime=initial["gameTime"],
        initialTick=initial["tick"],
        finalTick=final["tick"],
        initialGameTime=initial["gameTime"],
        finalGameTime=final["gameTime"],
        requestedTickDelta=ticks,
        actualTickDelta=ticks,
        snapshots=refs,
        coverage=coverage(ticks) if tracked is None else tracked,
    )
    request = dict(fluidUpdates=budget, fluidTicks=ticks)
    receipt = dict(
        phase=fluids_policy.PHASE, tick=initial["tick"], gameTime=initial["gameTime"]
    )
    return evidence, request, receipt


class FluidEndpointTests(unittest.TestCase):
    def test_one_tick_unchanged_source_reports_no_updates(self):
        result = compare(document({(0, 1): WATER}), document({(0, 1): WATER}, tick=43))
        self.assertEqual("complete", result["status"])
        self.assertEqual(1, result["actualTickDelta"])
        self.assertEqual(12, result["coverage"]["resolvedVoxels"])
        self.assertEqual(0, result["transitions"]["changed"])
        self.assertEqual([], result["changes"])
        self.assertEqual([0, 0], [row["wetCellDelta"] for row in result["columns"]])

    def test_falling_water_amount_and_source_are_separate_fields(self):
        result = compare(
            document({(0, 1): FLOWING}),
            document({(0, 1): dict(FLOWING, falling=True, amount=5)}, tick=43),
        )
        self.assertEqual(1, result["transitions"]["fallingChanged"])
        self.assertEqual(1, result["transitions"]["amountChanged"])
        self.assertEqual(0, result["transitions"]["flowToSource"])
        self.assertEqual(
            (0, 1, 0), tuple(result["changes"][0][k] for k in ("x", "y", "z"))
        )
        self.assertTrue(result["changes"][0]["after"]["falling"])

    def test_new_waterlogging_and_wet_to_dry_have_opposite_signed_columns(self):
        result = compare(document({(0, 1): WATER}), document({(1, 1): LOGGED}, tick=43))
        self.assertEqual(1, result["transitions"]["newlyWet"])
        self.assertEqual(1, result["transitions"]["newlyDry"])
        self.assertEqual(1, result["transitions"]["waterlogged"])
        self.assertEqual([-1, 1], [row["wetCellDelta"] for row in result["columns"]])

    def test_source_conversion_is_not_a_fluid_family_replacement(self):
        result = compare(
            document({(0, 1): FLOWING}), document({(0, 1): WATER}, tick=43)
        )
        self.assertEqual(1, result["transitions"]["flowToSource"])
        self.assertEqual(1, result["transitions"]["fluidIdChanged"])
        self.assertEqual(0, result["transitions"]["fluidReplacement"])
        result = compare(document({(0, 1): WATER}), document({(0, 1): LAVA}, tick=43))
        self.assertEqual(1, result["transitions"]["fluidReplacement"])
        self.assertEqual(0, result["transitions"]["newlyWet"])
        self.assertEqual(0, result["transitions"]["newlyDry"])

    def test_exact_mapped_band_and_unknown_support(self):
        result = compare(
            document(),
            document(
                {
                    (0, -1): WATER,
                    (0, 0): WATER,
                    (0, 1): WATER,
                    (0, 2): WATER,
                    (0, 3): WATER,
                },
                tick=43,
            ),
        )
        self.assertEqual(3, result["transitions"]["outsideMappedBand"])
        self.assertEqual(0, result["transitions"]["mappedBandUnknown"])
        before, after = document(), document({(0, 1): WATER}, tick=43)
        for doc in (before, after):
            doc["columns"][0]["waterDataComplete"] = False
        self.assertEqual(1, compare(before, after)["transitions"]["mappedBandUnknown"])
        for doc in (before, after):
            doc["columns"][0].update(waterDataComplete=True, mappedWaterSurfaceY=None)
        self.assertEqual(1, compare(before, after)["transitions"]["outsideMappedBand"])

    def test_interrupted_chunk_retains_endpoint_changes_as_unresolved(self):
        tracked = coverage()
        tracked["chunks"][0].update(
            complete=False, blockTickingThroughout=False, interruptedTicks=[43]
        )
        result = compare(
            document(), document({(0, 1): WATER}, tick=43), tracked=tracked
        )
        self.assertEqual("partial", result["status"])
        self.assertEqual(0, result["coverage"]["resolvedVoxels"])
        self.assertEqual(0, result["transitions"]["newlyWet"])
        self.assertEqual(1, result["unresolvedTransitions"]["newlyWet"])
        self.assertEqual("unresolved", result["changes"][0]["coverage"])
        self.assertIsNone(result["columns"][0]["wetCellDelta"])
        self.assertEqual(1, result["columns"][0]["observedWetCellDelta"])

    def test_interrupted_halo_cannot_promote_a_partial_measurement_to_complete(self):
        before, after = document(), document(tick=43)
        before["haloChunks"] = after["haloChunks"] = 1
        tracked = dict(
            chunks=[
                dict(coverage()["chunks"][0], x=x, z=z)
                for z in range(-1, 2)
                for x in range(-1, 2)
            ]
        )
        tracked["chunks"][0].update(
            complete=False, fullThroughout=False, interruptedTicks=[42]
        )
        result = compare(before, after, tracked=tracked)
        self.assertEqual("partial", result["status"])
        self.assertEqual(12, result["coverage"]["resolvedVoxels"])
        self.assertEqual(8, result["coverage"]["completeChunks"])

    def test_missing_column_or_interval_gap_is_unobserved_not_dry(self):
        before, after = document({(0, 1): WATER}), document(tick=43)
        after["columns"].pop(0)
        result = compare(before, after)
        self.assertEqual("partial", result["status"])
        self.assertEqual(6, result["coverage"]["unobservedVoxels"])
        self.assertEqual(0, result["transitions"]["newlyDry"])
        before, after = document({(0, 1): WATER}), document(tick=43)
        after["columns"][0]["intervals"][0]["maxYExclusive"] = 1
        result = compare(before, after)
        self.assertEqual(4, result["coverage"]["unobservedVoxels"])
        self.assertEqual(0, result["transitions"]["newlyDry"])

    def test_partitioned_equal_runs_have_no_changes(self):
        before, after = document(), document(tick=43)
        after["columns"][0]["intervals"] = [
            dict(DRY, minY=-1, maxYExclusive=0),
            dict(DRY, minY=0, maxYExclusive=5),
        ]
        self.assertEqual(0, compare(before, after)["transitions"]["changed"])

    def test_wrong_endpoint_interval_or_game_clock_fails(self):
        for final in (
            document(tick=42),
            document(tick=44),
            document(tick=43, game_time=200),
        ):
            with (
                self.subTest(final=final["tick"]),
                self.assertRaisesRegex(ValueError, "interval"),
            ):
                compare(document(), final)
        for ticks in (0, -1, 1.0, True, fluids_policy.MAX_TICKS + 1, 1 << 64):
            with self.subTest(ticks=ticks), self.assertRaises(ValueError):
                compare(document(), document(tick=43), ticks=ticks)

    def test_missed_callback_is_failure_even_when_coverage_marked_incomplete(self):
        for complete in (True, False):
            tracked = coverage()
            tracked["chunks"][0].update(observedTicks=1, complete=complete)
            with (
                self.subTest(complete=complete),
                self.assertRaisesRegex(ValueError, "callback"),
            ):
                compare(document(), document(tick=43), tracked=tracked)

    def test_coverage_requires_exact_nonduplicate_halo_footprint(self):
        for chunks in (
            [],
            coverage()["chunks"] * 2,
            [dict(coverage()["chunks"][0], x=1)],
        ):
            with self.subTest(chunks=chunks), self.assertRaises(ValueError):
                compare(document(), document(tick=43), tracked=dict(chunks=chunks))

    def test_interruption_ticks_and_eligibility_flags_cannot_contradict(self):
        for mutation in (
            dict(complete=False, fullThroughout=False, interruptedTicks=[]),
            dict(complete=False, blockTickingThroughout=False, interruptedTicks=[]),
            dict(
                complete=False,
                fullThroughout=False,
                blockTickingThroughout=False,
                interruptedTicks=[],
            ),
            dict(
                complete=False,
                fullThroughout=True,
                blockTickingThroughout=True,
                interruptedTicks=[43],
            ),
        ):
            tracked = coverage()
            tracked["chunks"][0].update(mutation)
            with (
                self.subTest(mutation=mutation),
                self.assertRaisesRegex(ValueError, "contradict"),
            ):
                compare(document(), document(tick=43), tracked=tracked)

    def test_malformed_states_and_overlapping_spans_rejected(self):
        mutations = [
            lambda d: d.update(schemaVersion=True),
            lambda d: d.update(schemaVersion=1.0),
            lambda d: d["columns"][0]["intervals"].append(
                dict(DRY, minY=0, maxYExclusive=1)
            ),
            lambda d: d["columns"][0]["intervals"][0].update(source=True),
            lambda d: d["columns"][0]["intervals"][0].update(falling=True),
            lambda d: d["columns"][0]["intervals"][0].pop("falling"),
            lambda d: d["columns"][0]["intervals"][0].update(blockId=None),
            lambda d: d["columns"][0]["intervals"][0].update(amount=1.0),
            lambda d: d["columns"].append(deepcopy(d["columns"][0])),
        ]
        for mutate in mutations:
            bad = document()
            mutate(bad)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                fluids_reader.decode_observation(bad)

    def test_pair_preflight_accounts_both_snapshots_and_ticket_loading(self):
        budget = fluids_policy.preflight(BOUNDS, -64, 320, halo_chunks=2)
        self.assertEqual(2, budget["snapshotCount"])
        self.assertEqual(2 * (768 * 192 + 2 * 1024), budget["estimatedRetainedBytes"])
        self.assertEqual(1200, budget["limits"]["maxTicks"])
        self.assertEqual(49, budget["estimatedFullLoadChunks"])
        self.assertEqual(1, budget["additionalFullLoadHaloChunks"])
        with self.assertRaisesRegex(ValueError, "budget"):
            fluids_policy.preflight(
                dict(minX=0, minZ=0, maxXExclusive=128, maxZExclusive=128), -64, 320
            )


class FluidPublicationTests(unittest.TestCase):
    def test_publication_keeps_snapshots_signed_map_and_exact_coordinates(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            retained, probe = output / "records", output / "probes/fluid-updates"
            probe.mkdir(parents=True)
            evidence, request, receipt = install(
                retained, document({(0, 1): WATER}), document({(1, 1): LOGGED}, tick=43)
            )
            result = dict(
                worldId="world-a", phase=fluids_policy.PHASE, clock={}, evidence=[]
            )
            fluids.write_analysis(
                output, retained, probe, evidence, request, receipt, result
            )
            self.assertEqual("complete", result["status"])
            for label in ("initial", "final"):
                self.assertEqual(
                    (retained / evidence["snapshots"][label]["path"]).read_bytes(),
                    (probe / (label + ".json.gz")).read_bytes(),
                )
            width, height, pixels = _decode(
                (probe / "wet-cell-change.png").read_bytes()
            )
            self.assertEqual((2, 1), (width, height))
            self.assertEqual(bytes((210, 90, 40, 255, 35, 121, 220, 255)), pixels)
            changes = json.loads(
                gzip.decompress((probe / "changes.json.gz").read_bytes())
            )
            self.assertEqual(
                [(0, 1, 0), (1, 1, 0)],
                [tuple(row[k] for k in ("x", "y", "z")) for row in changes["changes"]],
            )
            self.assertIn(
                "before.falling",
                gzip.decompress((probe / "changes.csv.gz").read_bytes()).decode(),
            )
            row = result["observations"][0]
            self.assertEqual("fluid-interval", row["recordType"])
            self.assertEqual(
                dict(startTick=42, endTick=43, startGameTime=142, endGameTime=143),
                row["clock"],
            )
            self.assertEqual(-1, row["values"]["wetCellDelta"])
            self.assertLessEqual(len(row["evidence"]), 16)

    def test_missing_final_or_header_clock_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            retained = Path(tmp)
            evidence, request, receipt = install(
                retained, document(), document(tick=43)
            )
            for mutate in (
                lambda e: e.update(schemaVersion=True),
                lambda e: e.update(schemaVersion=1.0),
                lambda e: e["snapshots"].pop("final"),
                lambda e: e.update(finalTick=44),
                lambda e: e.update(actualTickDelta=2),
                lambda e: e.update(voxelCount=7),
            ):
                bad = deepcopy(evidence)
                mutate(bad)
                with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                    fluids_reader.load_evidence(retained, bad, request, receipt)

    def test_bounded_single_gzip_and_identity_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.gz"
            encoded = gzip.compress(json.dumps(document()).encode(), mtime=0)
            path.write_bytes(encoded)
            self.assertEqual(
                document(),
                fluids_reader.load_observation(path, expected_sha256=digest(path)),
            )
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                fluids_reader.load_observation(path, expected_sha256="0" * 64)
            for bad in (encoded + encoded, encoded[:-5], encoded + b"trailing"):
                path.write_bytes(bad)
                with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                    fluids_reader.load_observation(path)
            path.write_bytes(encoded)
            with (
                patch.object(fluids_reader, "MAX_DECODED_BYTES", 50),
                self.assertRaisesRegex(ValueError, "budget"),
            ):
                fluids_reader.load_observation(path)
            with (
                patch.object(fluids_reader, "MAX_COMPRESSED_BYTES", 1),
                self.assertRaisesRegex(ValueError, "budget"),
            ):
                fluids_reader.load_observation(path)


if __name__ == "__main__":
    unittest.main()
