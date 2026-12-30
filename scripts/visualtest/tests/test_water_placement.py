"""Water capture validation, exact accounting, attribution and publication."""

import gzip
import json
import unittest
import zlib
from copy import deepcopy
from unittest.mock import patch

import visualtest.verification.water.analysis as water_analysis
import visualtest.verification.water.identity as water_identity
import visualtest.verification.water.policy as water_policy
import visualtest.verification.water.reader as water_reader
import visualtest.verification.water_placement as water
from visualtest.maps.survey_png import _decode
from visualtest.previews.bundle import digest
from visualtest.tests.support.water_placement import (
    AIR,
    BOUNDS,
    FLOWING,
    ICE,
    LAVA,
    MAX_Y,
    MIN_Y,
    PLANT,
    STONE,
    WATER,
    WaterFixture,
    document,
    install,
    inventory,
    state,
)


class WaterCaptureTests(unittest.TestCase):
    def test_single_snapshot_preflight_matches_java_cost_accounting(self):
        budget = water_policy.preflight(BOUNDS, MIN_Y, MAX_Y)
        self.assertEqual(1, budget["columnCount"])
        self.assertEqual(12, budget["voxelCount"])
        self.assertEqual(12 * 192 + 2048, budget["estimatedRetainedBytes"])
        self.assertEqual(1, budget["snapshotCount"])
        for bounds, low, high in (
            (dict(minX=0, minZ=0, maxXExclusive=129, maxZExclusive=129), 0, 1),
            (dict(minX=0, minZ=0, maxXExclusive=32, maxZExclusive=32), -64, 1984),
            (BOUNDS, 0, 4097),
        ):
            with (
                self.subTest(bounds=bounds, low=low, high=high),
                self.assertRaises(ValueError),
            ):
                water_policy.preflight(bounds, low, high)

    def test_java_shaped_lossless_column_decodes(self):
        captured = document()
        self.assertEqual(captured, water_reader.decode_observation(captured))
        self.assertEqual(
            (60, 63),
            tuple(
                captured["columns"][0]["mapped"][name]
                for name in ("candidateMinY", "candidateMaxYExclusive")
            ),
        )

    def test_unknown_collision_support_remains_nullable(self):
        captured = document(
            {
                (-1, 59, -1): state(
                    "minecraft:stone", upperFaceFull=None, collisionFull=None
                )
            }
        )
        self.assertEqual(captured, water_reader.decode_observation(captured))

    def test_unknown_support_requires_explicit_nullable_keys(self):
        for key in ("upperFaceFull", "collisionFull"):
            captured = document()
            del captured["columns"][0]["intervals"][0][key]
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(ValueError, "explicit nullable"),
            ):
                water_reader.decode_observation(captured)
        for bed_key in ("mappedBed", "belowMappedBed"):
            for key in ("upperFaceFull", "collisionFull"):
                captured = document(
                    {
                        (-1, y, -1): state(
                            "minecraft:stone", upperFaceFull=None, collisionFull=None
                        )
                        for y in (58, 59)
                    }
                )
                del captured["columns"][0][bed_key][key]
                with (
                    self.subTest(bed=bed_key, key=key),
                    self.assertRaisesRegex(ValueError, "explicit nullable"),
                ):
                    water_reader.decode_observation(captured)

    def test_eligible_candidate_cannot_omit_policy_or_interval_endpoints(self):
        for key in ("candidatePolicy", "candidateMinY", "candidateMaxYExclusive"):
            captured = document()
            del captured["columns"][0]["mapped"][key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                water_reader.decode_observation(captured)
        captured = document()
        captured["columns"][0]["mapped"].update(
            candidateMinY=None, candidateMaxYExclusive=None
        )
        with self.assertRaisesRegex(ValueError, "omitted an eligible candidate"):
            water_reader.decode_observation(captured)

    def test_bed_state_reconciliation_includes_falling_air_and_ice(self):
        for bed_key in ("mappedBed", "belowMappedBed"):
            for field in ("falling", "air", "ice"):
                bed_state = (
                    WATER if field == "falling" else AIR if field == "air" else STONE
                )
                captured = document({(-1, y, -1): bed_state for y in (58, 59)})
                value = captured["columns"][0][bed_key]
                value[field] = not value[field]
                with (
                    self.subTest(bed=bed_key, field=field),
                    self.assertRaisesRegex(
                        ValueError, "differs from observed interval"
                    ),
                ):
                    water_reader.decode_observation(captured)

    def test_candidate_is_clipped_to_build_limits(self):
        captured = document(min_y=61, max_y=63, bed=59, head=70)
        self.assertEqual(
            (61, 63),
            tuple(
                captured["columns"][0]["mapped"][name]
                for name in ("candidateMinY", "candidateMaxYExclusive")
            ),
        )
        water_reader.decode_observation(captured)
        captured["columns"][0]["mapped"]["candidateMaxYExclusive"] = 64
        with self.assertRaises(ValueError):
            water_reader.decode_observation(captured)

    def test_duplicate_coordinates_overlap_bad_fluid_and_contradicting_bed_reject(self):
        mutations = (
            lambda d: d.update(schemaVersion=True),
            lambda d: d.update(schemaVersion=1.0),
            lambda d: d["columns"].append(deepcopy(d["columns"][0])),
            lambda d: d["columns"][0]["intervals"][1].update(minY=59),
            lambda d: d["columns"][0]["intervals"][1].update(
                fluidId="missing namespace"
            ),
            lambda d: d["columns"][0]["mappedBed"].update(blockId="minecraft:air"),
            lambda d: d["columns"][0]["mapped"].update(candidateMinY=59),
        )
        for mutation in mutations:
            captured = document()
            mutation(captured)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                water_reader.decode_observation(captured)

    def test_missing_column_and_run_are_retained_for_explicit_exclusion(self):
        captured = document()
        captured["columns"] = []
        self.assertEqual([], water_reader.decode_observation(captured)["columns"])
        captured = document({(-1, 61, -1): AIR})
        captured["columns"][0]["intervals"] = [
            run for run in captured["columns"][0]["intervals"] if run["minY"] != 61
        ]
        water_reader.decode_observation(captured)


class WaterRetainedInputTests(WaterFixture):
    def test_hash_verified_gzip_roundtrip_uses_retained_bytes_only(self):
        captured = document()
        evidence, request, receipt = install(self.root, captured)
        with patch(
            "socket.socket", side_effect=AssertionError("offline read opened network")
        ):
            actual, path = water_reader.load_evidence(
                self.root, evidence, request, receipt
            )
        self.assertEqual(captured, actual)
        self.assertEqual(
            captured,
            water_reader.load_observation(
                path, expected_sha256=evidence["columns"]["sha256"]
            ),
        )
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            water_reader.load_observation(path, expected_sha256="0" * 64)

    def test_changed_compressed_and_decoded_lengths_and_epoch_reject(self):
        for mutate in (
            lambda e: e.update(schemaVersion=True),
            lambda e: e.update(schemaVersion=1.0),
            lambda e: e["columns"].update(sha256="f" * 64),
            lambda e: e["columns"].update(bytes=e["columns"]["bytes"] + 1),
            lambda e: e["columns"].update(
                decodedBytes=e["columns"]["decodedBytes"] + 1
            ),
            lambda e: e.update(tick=e["tick"] + 1),
            lambda e: e.update(blockBounds=dict(BOUNDS, minX=-2)),
            lambda e: e["columns"].update(path="../outside.json.gz"),
        ):
            evidence, request, receipt = install(self.root)
            mutate(evidence)
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                water_reader.load_evidence(self.root, evidence, request, receipt)

    def test_truncated_concatenated_and_oversized_gzip_reject(self):
        evidence, _, _ = install(self.root)
        path = self.root / evidence["columns"]["path"]
        original = path.read_bytes()
        for raw in (original[:-8], original + gzip.compress(b"{}"), b"not gzip"):
            path.write_bytes(raw)
            with (
                self.subTest(raw=raw[-20:]),
                self.assertRaises((ValueError, zlib.error)),
            ):
                water_reader.load_observation(path)
        path.write_bytes(original)
        with (
            patch.object(water_reader, "MAX_DECODED_BYTES", 128),
            self.assertRaisesRegex(ValueError, "byte budget"),
        ):
            water_reader.load_observation(path)

    def test_duplicate_json_keys_and_nonfinite_values_reject(self):
        path = self.root / "bad.json.gz"
        for raw in (b'{"schemaVersion":1,"schemaVersion":1}', b'{"value":NaN}'):
            path.write_bytes(gzip.compress(raw, mtime=0))
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                water_reader.load_observation(path)


class WaterAgreementTests(unittest.TestCase):
    def analyze(self, captured):
        analysis = water_analysis.analyze_observation(captured)
        return analysis, analysis["columns"][0]

    def test_closed_lake_bed_has_three_source_water_candidates(self):
        analysis, row = self.analyze(document())
        self.assertEqual("complete", analysis["status"])
        self.assertEqual("open-water", row["agreement"])
        self.assertEqual("upper-face-full", row["bedSupport"])
        self.assertEqual(3, row["expectedWetCells"])
        self.assertEqual(3, row["plainWaterCells"])
        self.assertEqual(3, row["sourceWaterCells"])
        self.assertEqual(0, row["absentCells"])
        self.assertEqual(
            (62, 60, 59, 0),
            tuple(
                row[key]
                for key in (
                    "actualWaterTopY",
                    "contiguousWaterBottomY",
                    "observedFloorY",
                    "waterTopDelta",
                )
            ),
        )

    def test_hand_checked_y60_through_62_above_bed59_with_air_gap(self):
        analysis, row = self.analyze(document({(-1, 61, -1): AIR}))
        self.assertEqual(
            (3, 2, 1),
            tuple(
                analysis["counts"][key]
                for key in ("expectedWetCells", "plainWaterCells", "absentCells")
            ),
        )
        self.assertEqual("missing-water", row["agreement"])
        self.assertEqual(62, row["contiguousWaterBottomY"])
        self.assertEqual(0, row["waterTopDelta"])

    def test_open_dry_breach_retains_observed_bed_and_absent_band(self):
        cells = {(-1, y, -1): AIR for y in range(59, 63)}
        _, row = self.analyze(document(cells))
        self.assertEqual("missing-water", row["agreement"])
        self.assertEqual("open-or-partial-face", row["bedSupport"])
        self.assertEqual(3, row["absentCells"])
        self.assertEqual(0, row["plainWaterCells"])
        self.assertIsNone(row["waterTopDelta"])
        self.assertEqual("minecraft:air", row["mappedBed"]["blockId"])
        self.assertTrue(row["belowMappedBed"]["upperFaceFull"])

    def test_wet_shaft_is_descriptive_below_band_water(self):
        cells = {(-1, y, -1): WATER for y in range(MIN_Y, 60)}
        _, row = self.analyze(
            document(cells, mapped_changes={"inlandWaterInterior": True})
        )
        self.assertEqual("open-water", row["agreement"])
        self.assertEqual(3, row["plainWaterCells"])
        self.assertEqual(4, row["belowBandWaterCells"])
        self.assertEqual(MIN_Y, row["contiguousWaterBottomY"])
        self.assertEqual(0, row["waterTopDelta"])

    def test_other_fluid_is_separate_from_plain_water_and_air(self):
        _, row = self.analyze(document({(-1, 61, -1): LAVA}))
        self.assertEqual("other-fluid", row["agreement"])
        self.assertEqual(2, row["plainWaterCells"])
        self.assertEqual(1, row["otherFluidCells"])
        self.assertEqual(0, row["absentCells"])
        self.assertEqual(1, row["absentPlainWaterCells"])

    def test_ice_cover_and_waterlogged_plant_have_explicit_categories(self):
        for replacement, category, counter in (
            (ICE, "ice-covered", "iceCells"),
            (PLANT, "waterlogged", "waterloggedCells"),
            (
                dict(
                    PLANT,
                    blockId="minecraft:seagrass",
                    state="minecraft:seagrass",
                    waterlogged=False,
                ),
                "embedded-water",
                "embeddedWaterCells",
            ),
        ):
            with self.subTest(category=category):
                _, row = self.analyze(document({(-1, 62, -1): replacement}))
                self.assertEqual(category, row["agreement"])
                self.assertEqual(1, row[counter])
                self.assertEqual(2, row["plainWaterCells"])
                self.assertEqual(1, row["absentPlainWaterCells"])
                self.assertEqual(0, row["absentCells"])

    def test_one_cell_bed_infill_does_not_expand_expected_band(self):
        cells = {(-1, y, -1): AIR for y in range(60, 63)}
        cells[-1, 59, -1] = WATER
        _, row = self.analyze(document(cells))
        self.assertEqual(3, row["expectedWetCells"])
        self.assertEqual(3, row["absentCells"])
        self.assertEqual(1, row["belowBandWaterCells"])
        self.assertEqual(0, row["plainWaterCells"])
        self.assertEqual(59, row["mappedBed"]["y"])
        self.assertEqual(-3, row["waterTopDelta"])

    def test_dry_ocean_classification_does_not_invent_water_candidate(self):
        _, row = self.analyze(
            document(
                bed=63,
                head=None,
                mapped_changes=dict(
                    oceanMask=True, waterBodyKind="NONE", inlandWaterY=None
                ),
            )
        )
        self.assertEqual("no-candidate", row["agreement"])
        self.assertIsNone(row["expectedWetCells"])
        self.assertEqual(0, row["plainWaterCells"])
        self.assertIsNone(row["waterTopDelta"])

    def test_flowing_water_and_unsupported_model_have_distinct_outcomes(self):
        _, row = self.analyze(document({(-1, 61, -1): FLOWING}))
        self.assertEqual("flowing-water", row["agreement"])
        self.assertEqual(1, row["flowingWaterCells"])
        self.assertEqual(2, row["sourceWaterCells"])
        analysis, row = self.analyze(
            document(mapped_changes={"waterDataComplete": False})
        )
        self.assertEqual("unknown-model-support", row["agreement"])
        self.assertIsNone(row["expectedWetCells"])
        self.assertEqual(1, analysis["counts"]["unknownModelColumns"])

    def test_missing_column_and_missing_candidate_cell_are_excluded(self):
        captured = document()
        captured["columns"] = []
        analysis, row = self.analyze(captured)
        self.assertEqual("partial", analysis["status"])
        self.assertEqual(1, analysis["counts"]["missingColumns"])
        self.assertEqual(0, analysis["counts"]["measuredColumns"])
        self.assertEqual("unobserved", row["agreement"])
        self.assertIsNone(row["expectedWetCells"])
        captured = document({(-1, 61, -1): AIR})
        captured["columns"][0]["intervals"] = [
            run for run in captured["columns"][0]["intervals"] if run["minY"] != 61
        ]
        analysis, row = self.analyze(captured)
        self.assertEqual("partial", analysis["status"])
        self.assertEqual(
            (3, 2, 1, 0),
            tuple(
                row[key]
                for key in (
                    "expectedWetCells",
                    "observedCandidateCells",
                    "unobservedCandidateCells",
                    "absentCells",
                )
            ),
        )
        self.assertIsNone(row["waterTopDelta"])

    def test_original_preview_joins_only_at_exact_retained_coordinates(self):
        bounds = dict(minX=-1, minZ=-1, maxXExclusive=1, maxZExclusive=0)
        preview = {
            (-1, -1): dict(
                fields={"effectiveSolidTopY": 58},
                validity={"effectiveSolidTopY": "valid"},
            )
        }
        analysis = water_analysis.analyze_observation(
            document(bounds=bounds), preview_samples=preview
        )
        self.assertEqual(2, analysis["counts"]["measuredColumns"])
        self.assertEqual(1, analysis["counts"]["matchedPreviewSamples"])
        self.assertEqual(1, analysis["counts"]["changedPreviewSamples"])
        self.assertEqual(
            dict(preview=58, model=59),
            analysis["columns"][0]["preview"]["differences"]["effectiveSolidTopY"],
        )
        self.assertIsNone(analysis["columns"][1]["preview"])

    def test_top_discrepancies_sort_by_absolute_signed_actual_minus_mapped(self):
        bounds = dict(minX=-1, minZ=-1, maxXExclusive=1, maxZExclusive=0)
        cells = {(-1, 63, -1): WATER, (-1, 64, -1): WATER, (0, 62, -1): AIR}
        analysis = water_analysis.analyze_observation(document(cells, bounds=bounds))
        self.assertEqual(
            [2, -1], [row["waterTopDelta"] for row in analysis["topDiscrepancies"]]
        )
        self.assertEqual(2, analysis["columns"][0]["aboveBandWaterCells"])


class WaterPublishedResultTests(WaterFixture):
    def write_result(self, captured):
        from visualtest.previews.controller import atomic_json

        retained = self.root / "worlds/primary"
        retained.mkdir(parents=True)
        evidence, request, receipt = install(retained, captured)
        probe_dir = self.root / "probes/water-placement"
        probe_dir.mkdir(parents=True)
        world_id = "verify-" + "a" * 32 + "-primary"
        result = dict(
            schemaVersion=1,
            kind="terrain-probe-result",
            id="synthetic-water-result",
            probe="water-placement",
            status="complete",
            worldId=world_id,
            phase=captured["phase"],
            clock=dict(tick=captured["tick"], gameTime=captured["gameTime"]),
            blockBounds=captured["blockBounds"],
            fields={},
            observations=[],
            evidence=[],
        )
        analysis = water.write_analysis(
            self.root, retained, probe_dir, evidence, request, receipt, result
        )
        result_path = probe_dir / "result.json"
        atomic_json(result_path, result)
        atomic_json(
            self.root / "verification.json",
            dict(
                schemaVersion=1,
                kind="terrain-verification",
                id="synthetic-water-verification",
                status=result["status"],
                blockBounds=captured["blockBounds"],
                parent=dict(
                    id="retained-preview", kind="preview", indexSha256="a" * 64
                ),
                worlds=[dict(id=world_id)],
                probes={
                    "water-placement": dict(
                        status=result["status"],
                        result=dict(
                            path="probes/water-placement/result.json",
                            sha256=digest(result_path),
                        ),
                    )
                },
            ),
        )
        return result, analysis, result_path

    def test_missing_column_stays_missing_in_reader_coverage_and_retained_maps(self):
        from visualtest.analysis.results import load_result_source

        bounds = dict(minX=-1, minZ=-1, maxXExclusive=1, maxZExclusive=0)
        captured = document(bounds=bounds)
        captured["columns"].pop(0)
        result, analysis, result_path = self.write_result(captured)
        self.assertEqual("partial", result["status"])
        self.assertEqual(1, len(result["observations"]))
        self.assertEqual(1, result["counts"]["missingColumns"])
        self.assertEqual("unobserved", analysis["columns"][0]["agreement"])
        self.assertEqual(1, result["observations"][0]["details"]["joinedColumnIndex"])
        with patch(
            "socket.socket", side_effect=AssertionError("offline reader opened network")
        ):
            source = load_result_source(self.root, probe="water-placement")
            missing, observed = source.cell(0, 0), source.cell(1, 0)
        self.assertEqual(2, source.coverage["plannedSamples"])
        self.assertEqual(1, source.coverage["validSamples"])
        self.assertEqual(1, source.coverage["missingSamples"])
        self.assertEqual("missing", missing["status"])
        self.assertIsNone(missing["sampled"])
        self.assertEqual("observed", observed["status"])
        self.assertEqual(3, observed["fields"]["plainWaterCells"])
        self.assertEqual(1, observed["details"]["joinedColumnIndex"])
        joined = json.loads(
            gzip.decompress(
                (result_path.parent / "joined-columns.json.gz").read_bytes()
            )
        )
        self.assertEqual(2, len(joined["columns"]))
        self.assertEqual("unobserved", joined["columns"][0]["agreement"])
        width, height, pixels = _decode(
            (result_path.parent / "agreement.png").read_bytes()
        )
        self.assertEqual((2, 1), (width, height))
        self.assertEqual(tuple(water_policy.COLORS["unobserved"]), tuple(pixels[:4]))

    def test_maximum_column_and_voxel_budget_publishes_below_reader_size_cap(self):
        from visualtest.analysis.results import load_result_source
        from visualtest.previews.bundle import read_json

        bounds = dict(minX=-64, minZ=-64, maxXExclusive=64, maxZExclusive=64)
        template_document = document(min_y=0, max_y=64, bed=31, head=34)
        template = template_document["columns"][0]
        captured = dict(template_document, **water_policy.preflight(bounds, 0, 64))
        captured["columns"] = [
            dict(template, x=x, z=z, observed=dict(template["observed"], x=x, z=z))
            for z in range(-64, 64)
            for x in range(-64, 64)
        ]
        self.assertEqual(water_policy.MAX_COLUMNS, captured["columnCount"])
        self.assertEqual(water_policy.MAX_VOXELS, captured["voxelCount"])
        result, _, result_path = self.write_result(captured)
        self.assertEqual(16384, len(result["observations"]))
        self.assertLess(result_path.stat().st_size, 32 * 1024 * 1024)
        serialized = read_json(result_path, max_bytes=32 * 1024 * 1024)
        self.assertEqual(16384, len(serialized["observations"]))
        self.assertTrue(
            all(len(row["evidence"]) == 2 for row in result["observations"])
        )
        self.assertTrue(
            all(
                set(row["details"]) == {"joinedColumnIndex", "originalPreviewMatched"}
                for row in result["observations"]
            )
        )
        source = load_result_source(self.root, probe="water-placement")
        self.assertEqual(16384, source.coverage["validSamples"])
        self.assertEqual(0, source.coverage["missingSamples"])
        self.assertEqual(3, source.cell(127, 127)["fields"]["plainWaterCells"])


class WaterAttributionTests(unittest.TestCase):
    def test_empty_cached_source_scope_requires_an_integer_schema_version(self):
        for version in (True, 1.0):
            with self.subTest(version=version):
                empty = inventory()
                empty.update(
                    schemaVersion=version,
                    records=[],
                    recordCount=0,
                    stableBatchIdentity=False,
                )
                with self.assertRaises(ValueError):
                    water_identity._source_map(empty)

    def test_missing_generation_version_and_original_source_identity_stay_unresolved(
        self,
    ):
        evidence = document()
        analysis = water_analysis.analyze_observation(evidence)
        result = water_identity.attribution(
            evidence, inventory(), inventory(), None, analysis
        )
        self.assertEqual("unresolved", result["status"])
        checks = {row["field"]: row["status"] for row in result["comparisons"]}
        self.assertEqual("matched", checks["profile"])
        self.assertEqual("unresolved", checks["generationVersion"])
        self.assertEqual("unresolved", checks["previewSources"])

    def test_changed_decoder_bytes_between_generation_and_model_are_flagged(self):
        evidence = document()
        later = inventory()
        later["records"][0]["versions"][0]["sha256"] = "b" * 64
        analysis = water_analysis.analyze_observation(evidence)
        result = water_identity.attribution(
            evidence, inventory(), later, None, analysis
        )
        checks = {row["field"]: row["status"] for row in result["comparisons"]}
        self.assertEqual("different", checks["generationToModelSources"])
        self.assertEqual("unresolved", result["status"])
        self.assertEqual(3, analysis["counts"]["plainWaterCells"])

    def test_changed_preview_model_values_are_retained_separately(self):
        evidence = document()
        analysis = water_analysis.analyze_observation(
            evidence,
            preview_samples={
                (-1, -1): dict(
                    fields={"effectiveSolidTopY": 58},
                    validity={"effectiveSolidTopY": "valid"},
                ),
            },
        )
        prepared = dict(sourceIdentity=dict(generationInventories=[inventory()]))
        result = water_identity.attribution(
            evidence, inventory(), inventory(), prepared, analysis
        )
        checks = {row["field"]: row["status"] for row in result["comparisons"]}
        self.assertEqual("matched", checks["previewSources"])
        self.assertEqual("different", checks["previewModelValues"])
        self.assertEqual("unresolved", result["status"])

    def test_missing_inventory_or_changed_profile_cannot_establish_attribution(self):
        evidence = document()
        evidence["profileMatchesRetained"] = False
        result = water_identity.attribution(
            evidence,
            None,
            inventory(),
            None,
            water_analysis.analyze_observation(evidence),
        )
        checks = {row["field"]: row["status"] for row in result["comparisons"]}
        self.assertEqual("unresolved", checks["profile"])
        self.assertEqual("unresolved", checks["sourceIdentity"])
        self.assertEqual("unresolved", result["status"])
