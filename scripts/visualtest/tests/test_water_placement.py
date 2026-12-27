"""Exact water-band accounting and retained water-placement observations."""

from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zlib
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
import water_placement as water
from preview_bundle import digest
from survey_png import _decode

BOUNDS = dict(minX=-1, minZ=-1, maxXExclusive=0, maxZExclusive=0)
MIN_Y, MAX_Y = 56, 68
STATE_FIELDS = (
    "blockId", "state", "fluidId", "source", "amount", "waterlogged", "falling",
    "air", "ice", "upperFaceFull", "collisionFull",
)


def state(block="minecraft:air", **changes):
    wet = block in ("minecraft:water", "minecraft:lava")
    solid = block in ("minecraft:stone", "minecraft:ice")
    value = dict(
        blockId=block, state=block, fluidId=block if wet else None,
        source=wet, amount=8 if wet else 0, waterlogged=False,
        falling=False if wet else None, air=block == "minecraft:air",
        ice=block == "minecraft:ice", upperFaceFull=solid, collisionFull=solid,
    )
    value.update(changes)
    return value


AIR = state()
STONE = state("minecraft:stone")
WATER = state("minecraft:water")
FLOWING = state("minecraft:water", fluidId="minecraft:flowing_water", source=False, amount=3, falling=True)
LAVA = state("minecraft:lava")
ICE = state("minecraft:ice")
PLANT = state("minecraft:sea_pickle", fluidId="minecraft:water", source=True, amount=8,
              waterlogged=True, falling=False)


def document(cells=None, *, bounds=None, min_y=MIN_Y, max_y=MAX_Y,
             bed=59, head=62, mapped_changes=None):
    """A complete Java producer-shaped capture; overrides are exact voxel states."""
    bounds = bounds or BOUNDS
    cells = cells or {}
    columns = []
    for z in range(bounds["minZ"], bounds["maxZExclusive"]):
        for x in range(bounds["minX"], bounds["maxXExclusive"]):
            states, runs = {}, []
            for y in range(min_y, max_y):
                default = STONE if y <= bed else WATER if head is not None and y <= head else AIR
                value = deepcopy(cells.get((x, y, z), default))
                states[y] = value
                if runs and all(runs[-1][key] == value[key] for key in STATE_FIELDS):
                    runs[-1]["maxYExclusive"] = y + 1
                else:
                    runs.append(dict(value, minY=y, maxYExclusive=y + 1))
            wet = [y for y, value in states.items()
                   if value["fluidId"] in ("minecraft:water", "minecraft:flowing_water")]
            ground = [y for y, value in states.items() if value["blockId"] == "minecraft:stone"]
            ice = [y for y, value in states.items() if value["ice"]]
            visible = [y for y, value in states.items() if not value["air"]]
            top = max(wet) if wet else None
            floor = max((y for y in ground if top is not None and y < top), default=None)
            bottom = top
            while bottom is not None and bottom - 1 in wet:
                bottom -= 1
            low, high = max(min_y, bed + 1), min(max_y, head + 1) if head is not None else None
            mapped = dict(
                terrainY=bed, effectiveSolidTopY=bed, oceanMask=False,
                inlandWaterInterior=False, waterBodyKind="LAKE", inlandWaterY=head,
                mappedWaterSurfaceY=head, permittedWaterCeilingY=head if head is not None else bed,
                waterDataComplete=True, inlandWaterEnabled=True,
                sourceWaterDataAvailable=True, sourceWaterPixelKnown=True,
                candidatePolicy="mapped-water-band-v1",
                candidateMinY=low if high is not None and low < high else None,
                candidateMaxYExclusive=high if high is not None and low < high else None,
            )
            mapped.update(mapped_changes or {})
            observed = dict(
                x=x, z=z, visibleY=max(visible, default=None),
                visibleBlockId=states[max(visible)]["blockId"] if visible else None,
                visibleHasFluid=bool(visible and states[max(visible)]["fluidId"]),
                groundY=max(ground, default=None), groundBlockId="minecraft:stone" if ground else None,
                unknownGround=not ground,
                surfaceWater="ice-covered-water" if ice and wet else "ice" if ice else "open-water" if wet else "dry-ground",
                waterTopY=top, waterSource=states[top]["source"] if top is not None else None,
                waterAmount=states[top]["amount"] if top is not None else None,
                iceY=max(ice, default=None), waterRunBottomY=bottom, waterFloorY=floor,
                waterDepthVoxels=top - floor if top is not None and floor is not None else None,
                floorAirGaps=sum(value["air"] for y, value in states.items()
                                 if floor is not None and top is not None and floor < y < top),
                floorOtherFluidVoxels=0, floorWaterloggedVoxels=sum(value["waterlogged"] for value in states.values()),
                biomeId="minecraft:plains", sampleY=top if top is not None else bed + 1,
                oceanMonumentBiomeEligible=False, oceanBiome=False, treeCover=False,
                fluidIntervals=[],
            )
            columns.append(dict(
                x=x, z=z, mapped=mapped, modelReferenceError=None, observed=observed,
                mappedBed=dict(states[bed], y=bed) if min_y <= bed < max_y else None,
                belowMappedBed=dict(states[bed - 1], y=bed - 1) if min_y <= bed - 1 < max_y else None,
                intervals=runs,
            ))
    budget = water.preflight(bounds, min_y, max_y)
    return dict(
        budget, schemaVersion=1, kind="water-placement-columns-v1", policyVersion="water-placement-v1",
        phase="server-post-tick-after-full-v1", tick=143, gameTime=721,
        haloChunks=2, sourceReferencePolicyVersion="production-source-reference-v11",
        modelReferencePhase="water-placement-model-reference-v1",
        modelReferenceClock=dict(tick=143, gameTime=721),
        candidatePolicy="mapped-water-band-v1", profileMatchesRetained=True,
        profile={}, requestedProfile={}, generationVersion=None,
        columns=columns,
    )


def inventory():
    return dict(
        schemaVersion=1, kind="source-input-inventory", id="generation", phase="generation",
        scope="conservative-batch", identityPolicy="sha256-of-exact-decoder-input-bytes-v1",
        recordCount=1, stableBatchIdentity=True, changedKeys=0, missingKeys=0,
        records=[dict(
            id="input-0", dataset="height", provider="https://example.org/height", zoom=10,
            resource="0/0", observations=1, versions=[dict(sha256="a" * 64, bytes=123)],
            changedBytes=False, outcomes=["decoded"], origins=["disk"],
        )],
    )


def install(root, captured=None):
    captured = captured or document()
    relative = "verification/water-placement/columns.json.gz"
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(captured, separators=(",", ":")).encode()
    path.write_bytes(gzip.compress(raw, mtime=0))
    evidence = {key: deepcopy(value) for key, value in captured.items() if key != "columns"}
    evidence.update(kind="water-placement-evidence", columns=dict(
        path=relative, sha256=digest(path), bytes=path.stat().st_size, decodedBytes=len(raw),
    ))
    for field, name in (("sourceInventory", "source-inventory"), ("modelSourceInventory", "model-source-inventory")):
        target = path.parent / (name + ".json")
        target.write_text(json.dumps(inventory()) + "\n", encoding="utf-8")
        evidence[field] = dict(path=target.relative_to(root).as_posix(), sha256=digest(target), bytes=target.stat().st_size)
    request = dict(waterPlacement=water.preflight(captured["blockBounds"], captured["minY"], captured["maxYExclusive"]))
    receipt = dict(phase=captured["phase"], tick=captured["tick"], gameTime=captured["gameTime"])
    return evidence, request, receipt


class WaterCaptureTests(unittest.TestCase):
    def test_single_snapshot_preflight_matches_java_cost_accounting(self):
        budget = water.preflight(BOUNDS, MIN_Y, MAX_Y)
        self.assertEqual(1, budget["columnCount"])
        self.assertEqual(12, budget["voxelCount"])
        self.assertEqual(12 * 192 + 2048, budget["estimatedRetainedBytes"])
        self.assertEqual(1, budget["snapshotCount"])
        for bounds, low, high in (
            (dict(minX=0, minZ=0, maxXExclusive=129, maxZExclusive=129), 0, 1),
            (dict(minX=0, minZ=0, maxXExclusive=32, maxZExclusive=32), -64, 1984),
            (BOUNDS, 0, 4097),
        ):
            with self.subTest(bounds=bounds, low=low, high=high), self.assertRaises(ValueError):
                water.preflight(bounds, low, high)

    def test_java_shaped_lossless_column_decodes(self):
        captured = document()
        self.assertEqual(captured, water.decode_observation(captured))
        self.assertEqual((60, 63), tuple(captured["columns"][0]["mapped"][name]
                                       for name in ("candidateMinY", "candidateMaxYExclusive")))

    def test_unknown_collision_support_remains_nullable(self):
        captured = document({(-1, 59, -1): state("minecraft:stone", upperFaceFull=None, collisionFull=None)})
        self.assertEqual(captured, water.decode_observation(captured))

    def test_unknown_support_requires_explicit_nullable_keys(self):
        for key in ("upperFaceFull", "collisionFull"):
            captured = document()
            del captured["columns"][0]["intervals"][0][key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "explicit nullable"):
                water.decode_observation(captured)
        for bed_key in ("mappedBed", "belowMappedBed"):
            for key in ("upperFaceFull", "collisionFull"):
                captured = document({(-1, y, -1): state("minecraft:stone", upperFaceFull=None, collisionFull=None)
                                     for y in (58, 59)})
                del captured["columns"][0][bed_key][key]
                with self.subTest(bed=bed_key, key=key), self.assertRaisesRegex(ValueError, "explicit nullable"):
                    water.decode_observation(captured)

    def test_eligible_candidate_cannot_omit_policy_or_interval_endpoints(self):
        for key in ("candidatePolicy", "candidateMinY", "candidateMaxYExclusive"):
            captured = document()
            del captured["columns"][0]["mapped"][key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                water.decode_observation(captured)
        captured = document()
        captured["columns"][0]["mapped"].update(candidateMinY=None, candidateMaxYExclusive=None)
        with self.assertRaisesRegex(ValueError, "omitted an eligible candidate"):
            water.decode_observation(captured)

    def test_bed_state_reconciliation_includes_falling_air_and_ice(self):
        for bed_key in ("mappedBed", "belowMappedBed"):
            for field in ("falling", "air", "ice"):
                bed_state = WATER if field == "falling" else AIR if field == "air" else STONE
                captured = document({(-1, y, -1): bed_state for y in (58, 59)})
                value = captured["columns"][0][bed_key]
                value[field] = not value[field]
                with self.subTest(bed=bed_key, field=field), self.assertRaisesRegex(ValueError, "differs from observed interval"):
                    water.decode_observation(captured)

    def test_candidate_is_clipped_to_build_limits(self):
        captured = document(min_y=61, max_y=63, bed=59, head=70)
        self.assertEqual((61, 63), tuple(captured["columns"][0]["mapped"][name]
                                       for name in ("candidateMinY", "candidateMaxYExclusive")))
        water.decode_observation(captured)
        captured["columns"][0]["mapped"]["candidateMaxYExclusive"] = 64
        with self.assertRaises(ValueError):
            water.decode_observation(captured)

    def test_duplicate_coordinates_overlap_bad_fluid_and_contradicting_bed_reject(self):
        mutations = (
            lambda d: d.update(schemaVersion=True),
            lambda d: d.update(schemaVersion=1.0),
            lambda d: d["columns"].append(deepcopy(d["columns"][0])),
            lambda d: d["columns"][0]["intervals"][1].update(minY=59),
            lambda d: d["columns"][0]["intervals"][1].update(fluidId="missing namespace"),
            lambda d: d["columns"][0]["mappedBed"].update(blockId="minecraft:air"),
            lambda d: d["columns"][0]["mapped"].update(candidateMinY=59),
        )
        for mutation in mutations:
            captured = document()
            mutation(captured)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                water.decode_observation(captured)

    def test_missing_column_and_run_are_retained_for_explicit_exclusion(self):
        captured = document()
        captured["columns"] = []
        self.assertEqual([], water.decode_observation(captured)["columns"])
        captured = document({(-1, 61, -1): AIR})
        captured["columns"][0]["intervals"] = [
            run for run in captured["columns"][0]["intervals"] if run["minY"] != 61
        ]
        water.decode_observation(captured)


class WaterRetainedInputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="water capture with spaces ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_hash_verified_gzip_roundtrip_uses_retained_bytes_only(self):
        captured = document()
        evidence, request, receipt = install(self.root, captured)
        with patch("socket.socket", side_effect=AssertionError("offline read opened network")):
            actual, path = water.load_evidence(self.root, evidence, request, receipt)
        self.assertEqual(captured, actual)
        self.assertEqual(captured, water.load_observation(path, expected_sha256=evidence["columns"]["sha256"]))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            water.load_observation(path, expected_sha256="0" * 64)

    def test_changed_compressed_and_decoded_lengths_and_epoch_reject(self):
        for mutate in (
            lambda e: e.update(schemaVersion=True),
            lambda e: e.update(schemaVersion=1.0),
            lambda e: e["columns"].update(sha256="f" * 64),
            lambda e: e["columns"].update(bytes=e["columns"]["bytes"] + 1),
            lambda e: e["columns"].update(decodedBytes=e["columns"]["decodedBytes"] + 1),
            lambda e: e.update(tick=e["tick"] + 1),
            lambda e: e.update(blockBounds=dict(BOUNDS, minX=-2)),
            lambda e: e["columns"].update(path="../outside.json.gz"),
        ):
            evidence, request, receipt = install(self.root)
            mutate(evidence)
            with self.subTest(mutation=mutate), self.assertRaises(ValueError):
                water.load_evidence(self.root, evidence, request, receipt)

    def test_truncated_concatenated_and_oversized_gzip_reject(self):
        evidence, _, _ = install(self.root)
        path = self.root / evidence["columns"]["path"]
        original = path.read_bytes()
        for raw in (original[:-8], original + gzip.compress(b"{}"), b"not gzip"):
            path.write_bytes(raw)
            with self.subTest(raw=raw[-20:]), self.assertRaises((ValueError, zlib.error)):
                water.load_observation(path)
        path.write_bytes(original)
        with patch.object(water, "MAX_DECODED_BYTES", 128), self.assertRaisesRegex(ValueError, "byte budget"):
            water.load_observation(path)

    def test_duplicate_json_keys_and_nonfinite_values_reject(self):
        path = self.root / "bad.json.gz"
        for raw in (b'{"schemaVersion":1,"schemaVersion":1}', b'{"value":NaN}'):
            path.write_bytes(gzip.compress(raw, mtime=0))
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                water.load_observation(path)


class WaterAgreementTests(unittest.TestCase):
    def analyze(self, captured):
        analysis = water.analyze_observation(captured)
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
        self.assertEqual((62, 60, 59, 0), tuple(row[key] for key in (
            "actualWaterTopY", "contiguousWaterBottomY", "observedFloorY", "waterTopDelta")))

    def test_hand_checked_y60_through_62_above_bed59_with_air_gap(self):
        analysis, row = self.analyze(document({(-1, 61, -1): AIR}))
        self.assertEqual((3, 2, 1), tuple(analysis["counts"][key] for key in (
            "expectedWetCells", "plainWaterCells", "absentCells")))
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
        _, row = self.analyze(document(cells, mapped_changes={"inlandWaterInterior": True}))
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
            (dict(PLANT, blockId="minecraft:seagrass", state="minecraft:seagrass", waterlogged=False), "embedded-water", "embeddedWaterCells"),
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
        _, row = self.analyze(document(bed=63, head=None, mapped_changes=dict(
            oceanMask=True, waterBodyKind="NONE", inlandWaterY=None)))
        self.assertEqual("no-candidate", row["agreement"])
        self.assertIsNone(row["expectedWetCells"])
        self.assertEqual(0, row["plainWaterCells"])
        self.assertIsNone(row["waterTopDelta"])

    def test_flowing_water_and_unsupported_model_have_distinct_outcomes(self):
        _, row = self.analyze(document({(-1, 61, -1): FLOWING}))
        self.assertEqual("flowing-water", row["agreement"])
        self.assertEqual(1, row["flowingWaterCells"])
        self.assertEqual(2, row["sourceWaterCells"])
        analysis, row = self.analyze(document(mapped_changes={"waterDataComplete": False}))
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
        captured["columns"][0]["intervals"] = [run for run in captured["columns"][0]["intervals"]
                                                if run["minY"] != 61]
        analysis, row = self.analyze(captured)
        self.assertEqual("partial", analysis["status"])
        self.assertEqual((3, 2, 1, 0), tuple(row[key] for key in (
            "expectedWetCells", "observedCandidateCells", "unobservedCandidateCells", "absentCells")))
        self.assertIsNone(row["waterTopDelta"])

    def test_original_preview_joins_only_at_exact_retained_coordinates(self):
        bounds = dict(minX=-1, minZ=-1, maxXExclusive=1, maxZExclusive=0)
        preview = {(-1, -1): dict(fields={"effectiveSolidTopY": 58},
                                  validity={"effectiveSolidTopY": "valid"})}
        analysis = water.analyze_observation(document(bounds=bounds), preview_samples=preview)
        self.assertEqual(2, analysis["counts"]["measuredColumns"])
        self.assertEqual(1, analysis["counts"]["matchedPreviewSamples"])
        self.assertEqual(1, analysis["counts"]["changedPreviewSamples"])
        self.assertEqual(dict(preview=58, model=59),
                         analysis["columns"][0]["preview"]["differences"]["effectiveSolidTopY"])
        self.assertIsNone(analysis["columns"][1]["preview"])

    def test_top_discrepancies_sort_by_absolute_signed_actual_minus_mapped(self):
        bounds = dict(minX=-1, minZ=-1, maxXExclusive=1, maxZExclusive=0)
        cells = {(-1, 63, -1): WATER, (-1, 64, -1): WATER,
                 (0, 62, -1): AIR}
        analysis = water.analyze_observation(document(cells, bounds=bounds))
        self.assertEqual([2, -1], [row["waterTopDelta"] for row in analysis["topDiscrepancies"]])
        self.assertEqual(2, analysis["columns"][0]["aboveBandWaterCells"])


class WaterPublishedResultTests(unittest.TestCase):
    setUp = WaterRetainedInputTests.setUp

    def write_result(self, captured):
        from preview import atomic_json

        retained = self.root / "worlds/primary"
        retained.mkdir(parents=True)
        evidence, request, receipt = install(retained, captured)
        probe_dir = self.root / "probes/water-placement"
        probe_dir.mkdir(parents=True)
        world_id = "verify-" + "a" * 32 + "-primary"
        result = dict(
            schemaVersion=1, kind="terrain-probe-result", id="synthetic-water-result",
            probe="water-placement", status="complete", worldId=world_id,
            phase=captured["phase"], clock=dict(tick=captured["tick"], gameTime=captured["gameTime"]),
            blockBounds=captured["blockBounds"], fields={}, observations=[], evidence=[],
        )
        analysis = water.write_analysis(self.root, retained, probe_dir, evidence, request, receipt, result)
        result_path = probe_dir / "result.json"
        atomic_json(result_path, result)
        atomic_json(self.root / "verification.json", dict(
            schemaVersion=1, kind="terrain-verification", id="synthetic-water-verification",
            status=result["status"], blockBounds=captured["blockBounds"],
            parent=dict(id="retained-preview", kind="preview", indexSha256="a" * 64),
            worlds=[dict(id=world_id)], probes={"water-placement": dict(
                status=result["status"], result=dict(path="probes/water-placement/result.json",
                                                   sha256=digest(result_path)),
            )},
        ))
        return result, analysis, result_path

    def test_missing_column_stays_missing_in_reader_coverage_and_retained_maps(self):
        from inspect_results import load_result_source

        bounds = dict(minX=-1, minZ=-1, maxXExclusive=1, maxZExclusive=0)
        captured = document(bounds=bounds)
        captured["columns"].pop(0)
        result, analysis, result_path = self.write_result(captured)
        self.assertEqual("partial", result["status"])
        self.assertEqual(1, len(result["observations"]))
        self.assertEqual(1, result["counts"]["missingColumns"])
        self.assertEqual("unobserved", analysis["columns"][0]["agreement"])
        self.assertEqual(1, result["observations"][0]["details"]["joinedColumnIndex"])
        with patch("socket.socket", side_effect=AssertionError("offline reader opened network")):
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
        joined = json.loads(gzip.decompress((result_path.parent / "joined-columns.json.gz").read_bytes()))
        self.assertEqual(2, len(joined["columns"]))
        self.assertEqual("unobserved", joined["columns"][0]["agreement"])
        width, height, pixels = _decode((result_path.parent / "agreement.png").read_bytes())
        self.assertEqual((2, 1), (width, height))
        self.assertEqual(tuple(water.COLORS["unobserved"]), tuple(pixels[:4]))

    def test_maximum_column_and_voxel_budget_publishes_below_reader_size_cap(self):
        from inspect_results import load_result_source
        from preview_bundle import read_json

        bounds = dict(minX=-64, minZ=-64, maxXExclusive=64, maxZExclusive=64)
        template_document = document(min_y=0, max_y=64, bed=31, head=34)
        template = template_document["columns"][0]
        captured = dict(template_document, **water.preflight(bounds, 0, 64))
        captured["columns"] = [
            dict(template, x=x, z=z, observed=dict(template["observed"], x=x, z=z))
            for z in range(-64, 64) for x in range(-64, 64)
        ]
        self.assertEqual(water.MAX_COLUMNS, captured["columnCount"])
        self.assertEqual(water.MAX_VOXELS, captured["voxelCount"])
        result, _, result_path = self.write_result(captured)
        self.assertEqual(16384, len(result["observations"]))
        self.assertLess(result_path.stat().st_size, 32 * 1024 * 1024)
        serialized = read_json(result_path, max_bytes=32 * 1024 * 1024)
        self.assertEqual(16384, len(serialized["observations"]))
        self.assertTrue(all(len(row["evidence"]) == 2 for row in result["observations"]))
        self.assertTrue(all(set(row["details"]) == {"joinedColumnIndex", "originalPreviewMatched"}
                            for row in result["observations"]))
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
                    schemaVersion=version, records=[], recordCount=0,
                    stableBatchIdentity=False,
                )
                with self.assertRaises(ValueError):
                    water._source_map(empty)

    def test_missing_generation_version_and_original_source_identity_stay_unresolved(self):
        evidence = document()
        analysis = water.analyze_observation(evidence)
        result = water.attribution(evidence, inventory(), inventory(), None, analysis)
        self.assertEqual("unresolved", result["status"])
        checks = {row["field"]: row["status"] for row in result["comparisons"]}
        self.assertEqual("matched", checks["profile"])
        self.assertEqual("unresolved", checks["generationVersion"])
        self.assertEqual("unresolved", checks["previewSources"])

    def test_changed_decoder_bytes_between_generation_and_model_are_flagged(self):
        evidence = document()
        later = inventory()
        later["records"][0]["versions"][0]["sha256"] = "b" * 64
        analysis = water.analyze_observation(evidence)
        result = water.attribution(evidence, inventory(), later, None, analysis)
        checks = {row["field"]: row["status"] for row in result["comparisons"]}
        self.assertEqual("different", checks["generationToModelSources"])
        self.assertEqual("unresolved", result["status"])
        self.assertEqual(3, analysis["counts"]["plainWaterCells"])

    def test_changed_preview_model_values_are_retained_separately(self):
        evidence = document()
        analysis = water.analyze_observation(evidence, preview_samples={
            (-1, -1): dict(fields={"effectiveSolidTopY": 58}, validity={"effectiveSolidTopY": "valid"}),
        })
        prepared = dict(sourceIdentity=dict(generationInventories=[inventory()]))
        result = water.attribution(evidence, inventory(), inventory(), prepared, analysis)
        checks = {row["field"]: row["status"] for row in result["comparisons"]}
        self.assertEqual("matched", checks["previewSources"])
        self.assertEqual("different", checks["previewModelValues"])
        self.assertEqual("unresolved", result["status"])

    def test_missing_inventory_or_changed_profile_cannot_establish_attribution(self):
        evidence = document()
        evidence["profileMatchesRetained"] = False
        result = water.attribution(evidence, None, inventory(), None, water.analyze_observation(evidence))
        checks = {row["field"]: row["status"] for row in result["comparisons"]}
        self.assertEqual("unresolved", checks["profile"])
        self.assertEqual("unresolved", checks["sourceIdentity"])
        self.assertEqual("unresolved", result["status"])


if __name__ == "__main__":
    unittest.main()
