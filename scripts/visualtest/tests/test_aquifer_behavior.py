"""Paired aquifer acceptance from exact synthetic fluid spans, without Minecraft."""

import gzip
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.verification.aquifer.identity as aquifer_analysis_identity
import visualtest.verification.aquifer.intervals as aquifer_analysis_intervals
import visualtest.verification.aquifer.policy as aquifer_analysis_policy
import visualtest.verification.aquifer.reader as aquifer_analysis_reader
import visualtest.verification.aquifer_report as aquifers
from visualtest.maps.survey_png import _decode
from visualtest.previews.bundle import digest

BOUNDS = dict(minX=-1, minZ=-2, maxXExclusive=1, maxZExclusive=-1)
WATER = dict(
    fluidId="minecraft:water",
    blockId="minecraft:water",
    source=True,
    amount=8,
    waterlogged=False,
)
LAVA = dict(
    fluidId="minecraft:lava",
    blockId="minecraft:lava",
    source=True,
    amount=8,
    waterlogged=False,
)
FLOWING = dict(
    fluidId="minecraft:flowing_water",
    blockId="minecraft:water",
    source=False,
    amount=3,
    waterlogged=False,
)
LOGGED = dict(
    fluidId="minecraft:water",
    blockId="minecraft:oak_slab",
    source=True,
    amount=8,
    waterlogged=True,
)


def preset(enabled=True, lava=True):
    return dict(
        dimensions={
            "minecraft:overworld": dict(
                generator=dict(
                    biome_source=dict(
                        generation=dict(
                            aquifers=enabled, lava_aquifers=lava, caves=True
                        ),
                        zoom=10,
                    )
                )
            )
        }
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
                resource="-1/-2",
                observations=3,
                versions=[dict(sha256="a" * 64, bytes=123)],
                changedBytes=False,
                outcomes=["decoded"],
                origins=["disk"],
            )
        ],
    )


def identities(enabled=True, lava=True):
    original = dict(
        seed="-923456789012345678",
        preset=preset(enabled, lava),
        runtime=dict(javaVersion="21", mods=[dict(id="earth", sha256="c" * 64)]),
        region=dict(
            blockBounds=BOUNDS,
            haloChunks=0,
            requestOrder="bounded-parallel",
            concurrency=4,
        ),
        resources={"noise": "d" * 64, "dimension": "e" * 64},
        sourceIdentity=inventory(),
        footprint=dict(
            complete=True,
            requested_chunk_count=1,
            completed_chunk_count=1,
            chunks=[dict(x=-1, z=-1, complete=True, generation_failed=False)],
        ),
        packs=[
            dict(
                id="file/server-earth",
                files={
                    aquifer_analysis_policy.PRESET_PATH: "1" * 64,
                    "pack.mcmeta": "f" * 64,
                },
            )
        ],
    )
    control = deepcopy(original)
    control["preset"] = preset(not enabled, lava)
    control["packs"][0]["files"][aquifer_analysis_policy.PRESET_PATH] = "2" * 64
    return original, control


def document(enabled=True, lava=True, cells=None):
    cells = cells or {}
    budget = aquifer_analysis_policy.preflight(BOUNDS, -2, 5)
    columns = []
    for x in (-1, 0):
        intervals = []
        for y in range(-2, 5):
            state = cells.get((x, y), aquifer_analysis_policy.DRY)
            if intervals and all(
                intervals[-1][k] == state[k] for k in aquifer_analysis_policy.DRY
            ):
                intervals[-1]["maxYExclusive"] = y + 1
            else:
                intervals.append(dict(state, minY=y, maxYExclusive=y + 1))
        columns.append(
            dict(
                x=x,
                z=-2,
                effectiveSolidTopY=1,
                terrainY=1,
                waterDataComplete=True,
                intervals=intervals,
            )
        )
    return dict(
        budget,
        schemaVersion=1,
        kind="aquifer-fluid-columns-v1",
        policyVersion=aquifer_analysis_policy.POLICY_VERSION,
        effectiveMode=aquifer_analysis_identity.effective_mode(preset(enabled, lava)),
        phase=aquifer_analysis_policy.PHASE,
        tick=42 if enabled else 50,
        gameTime=123,
        haloChunks=0,
        columns=columns,
        timing=dict(fluidTickingAgeKnown=False),
    )


def analyze(a, b, identities_pair=None):
    ia, ib = identities_pair or identities(
        a["effectiveMode"] != "off",
        a["effectiveMode"] != "water_only" and b["effectiveMode"] != "water_only",
    )
    return aquifer_analysis_intervals.compare_observations(
        a, b, primary_identity=ia, control_identity=ib
    )


class AquiferIdentityTest(unittest.TestCase):
    def test_json_numeric_types_cannot_hide_unexpected_input_changes(self):
        for field in ("preset", "region", "runtime"):
            with self.subTest(field=field):
                a, b = identities()
                if field == "preset":
                    source = b["preset"]["dimensions"]["minecraft:overworld"][
                        "generator"
                    ]["biome_source"]
                    source["zoom"] = 10.0
                elif field == "region":
                    b["region"]["concurrency"] = 4.0
                else:
                    a["runtime"]["enabled"] = False
                    b["runtime"]["enabled"] = 0
                result = aquifer_analysis_identity.compare_identities(a, b)
                self.assertFalse(result["controlled"])
                self.assertIn(
                    field,
                    [
                        row["field"]
                        for row in result["comparisons"]
                        if row["status"] == "mismatched"
                    ],
                )

    def test_empty_model_scope_is_valid_only_with_complete_generation_identity(self):
        a, b = identities()
        empty = inventory()
        empty.update(records=[], recordCount=0, stableBatchIdentity=False)
        for identity in (a, b):
            identity["sourceIdentity"] = dict(
                generation=identity["sourceIdentity"], model=deepcopy(empty)
            )
        self.assertTrue(
            aquifer_analysis_identity.compare_identities(a, b)["controlled"]
        )
        b["sourceIdentity"]["generation"] = deepcopy(empty)
        self.assertFalse(
            aquifer_analysis_identity.compare_identities(a, b)["controlled"]
        )
        b["sourceIdentity"]["generation"] = inventory()
        b["sourceIdentity"]["model"]["missingKeys"] = 1
        self.assertFalse(
            aquifer_analysis_identity.compare_identities(a, b)["controlled"]
        )

    def test_empty_model_scope_requires_an_integer_schema_version(self):
        for version in (True, 1.0):
            with self.subTest(version=version):
                a, b = identities()
                empty = inventory()
                empty.update(
                    schemaVersion=version,
                    records=[],
                    recordCount=0,
                    stableBatchIdentity=False,
                )
                for identity in (a, b):
                    identity["sourceIdentity"] = dict(
                        generation=identity["sourceIdentity"], model=deepcopy(empty)
                    )
                self.assertFalse(
                    aquifer_analysis_identity.compare_identities(a, b)["controlled"]
                )

    def test_all_effective_modes_and_exact_toggle_only(self):
        self.assertEqual(
            "off", aquifer_analysis_identity.effective_mode(preset(False, False))
        )
        self.assertEqual(
            "off", aquifer_analysis_identity.effective_mode(preset(False, True))
        )
        self.assertEqual(
            "water_only", aquifer_analysis_identity.effective_mode(preset(True, False))
        )
        self.assertEqual(
            "water_and_lava",
            aquifer_analysis_identity.effective_mode(preset(True, True)),
        )
        for enabled in (False, True):
            for lava in (False, True):
                with self.subTest(enabled=enabled, lava=lava):
                    a, b = identities(enabled, lava)
                    result = aquifer_analysis_identity.compare_identities(a, b)
                    self.assertTrue(result["controlled"], result)
                    self.assertEqual(enabled, result["expectedPatch"]["before"])
                    self.assertEqual(not enabled, result["expectedPatch"]["after"])

    def test_seed_mismatch_and_unexpected_preset_change_prevent_conclusion(self):
        for change, expected in (
            ("seed", "seed"),
            ("lava", "preset"),
            ("zoom", "preset"),
        ):
            with self.subTest(change=change):
                a, b = identities()
                if change == "seed":
                    b["seed"] = "123"
                elif change == "lava":
                    b["preset"]["dimensions"]["minecraft:overworld"]["generator"][
                        "biome_source"
                    ]["generation"]["lava_aquifers"] = False
                else:
                    b["preset"]["dimensions"]["minecraft:overworld"]["generator"][
                        "biome_source"
                    ]["zoom"] = 9
                result = aquifer_analysis_identity.compare_identities(a, b)
                self.assertFalse(result["controlled"])
                self.assertIn(
                    expected,
                    [
                        c["field"]
                        for c in result["comparisons"]
                        if c["status"] == "mismatched"
                    ],
                )

    def test_runtime_pack_priority_contents_and_full_coverage_are_checked(self):
        mutations = (
            lambda b: b["runtime"].update(javaVersion="22"),
            lambda b: b["packs"][0].update(id="wrong-pack"),
            lambda b: b["packs"][0]["files"].update({"pack.mcmeta": "1" * 64}),
            lambda b: b["footprint"]["chunks"][0].update(complete=False),
            lambda b: b["footprint"]["chunks"].append(
                deepcopy(b["footprint"]["chunks"][0])
            ),
            lambda b: b["resources"].update(noise="c" * 64),
            lambda b: b.pop("runtime"),
        )
        for mutate in mutations:
            a, b = identities()
            mutate(b)
            self.assertFalse(
                aquifer_analysis_identity.compare_identities(a, b)["controlled"]
            )

    def test_source_bytes_match_independent_of_origin_count_and_order(self):
        a, b = identities()
        b["sourceIdentity"]["records"][0].update(origins=["network"], observations=33)
        self.assertTrue(
            aquifer_analysis_identity.compare_identities(a, b)["controlled"]
        )
        b["sourceIdentity"]["records"][0]["versions"][0]["sha256"] = "b" * 64
        self.assertFalse(
            aquifer_analysis_identity.compare_identities(a, b)["controlled"]
        )
        for inventory_change in (
            dict(records=[], recordCount=0),
            dict(stableBatchIdentity=False),
            dict(changedKeys=1),
            dict(missingKeys=1),
            dict(scope="per-tile"),
        ):
            a, b = identities()
            b["sourceIdentity"].update(inventory_change)
            self.assertFalse(
                aquifer_analysis_identity.compare_identities(a, b)["controlled"]
            )

    def test_generation_and_model_sources_are_independent(self):
        a, b = identities()
        for identity in (a, b):
            identity["sourceIdentity"] = dict(
                generation=identity["sourceIdentity"], model=inventory()
            )
        self.assertTrue(
            aquifer_analysis_identity.compare_identities(a, b)["controlled"]
        )
        b["sourceIdentity"]["model"]["records"][0]["versions"][0]["sha256"] = "b" * 64
        self.assertFalse(
            aquifer_analysis_identity.compare_identities(a, b)["controlled"]
        )

    def test_missing_and_duplicate_source_keys_never_establish_equality(self):
        for mutation in (
            lambda s: s["records"][0].update(outcomes=["decoded", "missing"]),
            lambda s: s["records"][0].update(provider="unavailable"),
            lambda s: s["records"][0].update(versions=[]),
            lambda s: s["records"].append(deepcopy(s["records"][0])),
        ):
            a, b = identities()
            mutation(b["sourceIdentity"])
            self.assertFalse(
                aquifer_analysis_identity.compare_identities(a, b)["controlled"]
            )


class AquiferIntervalsTest(unittest.TestCase):
    def test_totals_raw_intervals_and_modeled_bed_split(self):
        # Water spans all three modeled-bed strata, with a persistent wet cavity.
        cells = {(-1, y): WATER for y in range(-1, 4)}
        cells[(0, -2)] = LAVA
        cells[(0, 0)] = LOGGED
        cells[(0, 2)] = FLOWING
        enabled = document(cells=cells)
        disabled = document(False, cells={(-1, -1): WATER, (0, -2): LAVA})
        result = analyze(enabled, disabled)
        c = result["counts"]
        self.assertEqual("complete", result["status"])
        self.assertEqual(
            (14, 0, 6, 2), (c["valid"], c["excluded"], c["changed"], c["unchangedWet"])
        )
        self.assertEqual(7, c["totals"]["enabled"]["water"])
        self.assertEqual(1, c["totals"]["enabled"]["lava"])
        self.assertEqual(1, c["totals"]["enabled"]["waterlogged"])
        self.assertEqual(1, c["totals"]["enabled"]["flowing"])
        self.assertEqual(7, c["totals"]["enabled"]["source"])
        self.assertEqual(2, c["byModeledBed"]["below"]["delta"]["water"])
        self.assertEqual(1, c["byModeledBed"]["at"]["delta"]["water"])
        self.assertEqual(3, c["byModeledBed"]["above"]["delta"]["water"])
        self.assertEqual(14, sum(result["transitionCounts"].values()))
        exact = sum(
            span[1] - span[0]
            for col in result["changedIntervals"]
            for span in col["intervals"]
        )
        self.assertEqual(c["changed"], exact)
        self.assertEqual(6, sum(col["delta"]["water"] for col in result["columns"]))
        self.assertEqual(-6, c["totals"]["delta"]["dry"])

    def test_reversed_primary_direction_is_identical(self):
        enabled = document(cells={(-1, 0): WATER, (0, 4): LAVA})
        disabled = document(False, cells={(0, 0): WATER})
        ia, ib = identities()
        forward = analyze(enabled, disabled, (ia, ib))
        reverse = analyze(disabled, enabled, (ib, ia))
        for field in (
            "counts",
            "transitionCounts",
            "changedIntervals",
            "columns",
            "palette",
        ):
            self.assertEqual(forward[field], reverse[field])
        self.assertEqual("enabled-minus-disabled", reverse["direction"])
        self.assertEqual("off", reverse["modes"]["primary"])

    def test_unchanged_wet_cavity_is_persistence(self):
        cells = {(-1, 0): WATER}
        result = analyze(document(cells=cells), document(False, cells=cells))
        self.assertEqual(0, result["counts"]["changed"])
        self.assertEqual(1, result["counts"]["unchangedWet"])
        self.assertEqual("controlled-no-change", result["outcome"])

    def test_missing_interval_excluded_instead_of_dry(self):
        enabled = document(cells={(-1, 0): WATER})
        disabled = document(False)
        disabled["columns"][0]["intervals"] = [
            dict(aquifer_analysis_policy.DRY, minY=-2, maxYExclusive=0),
            dict(aquifer_analysis_policy.DRY, minY=1, maxYExclusive=5),
        ]
        result = analyze(enabled, disabled)
        self.assertEqual("partial", result["status"])
        self.assertEqual(1, result["counts"]["excluded"])
        self.assertEqual(13, result["counts"]["valid"])
        self.assertEqual(0, result["counts"]["changed"])
        self.assertEqual("missing-interval", result["excluded"][0]["reason"])
        self.assertEqual("controlled-partial-observation", result["outcome"])

    def test_missing_column_and_mismatched_bed_are_excluded(self):
        for mutation, reason in (
            (lambda d: d["columns"].pop(), "missing-column"),
            (
                lambda d: d["columns"][1].update(effectiveSolidTopY=3),
                "different-modeled-bed",
            ),
            (
                lambda d: d["columns"][1].update(effectiveSolidTopY=None),
                "missing-modeled-bed",
            ),
        ):
            disabled = document(False)
            mutation(disabled)
            result = analyze(document(), disabled)
            self.assertEqual(7, result["counts"]["excluded"])
            self.assertEqual(reason, result["excluded"][0]["reason"])

    def test_source_flowing_waterlogged_and_dry_transitions_are_exact(self):
        enabled = document(cells={(-1, 0): FLOWING, (-1, 1): LOGGED})
        disabled = document(False, cells={(-1, 0): WATER, (-1, 1): WATER, (0, 0): LAVA})
        result = analyze(enabled, disabled)
        self.assertEqual(3, result["counts"]["changed"])
        delta = result["counts"]["totals"]["delta"]
        self.assertEqual(0, delta["water"])
        self.assertEqual(-1, delta["lava"])
        self.assertEqual(1, delta["waterlogged"])
        self.assertEqual(1, delta["flowing"])
        self.assertEqual(-2, delta["source"])

    def test_mismatched_seed_still_retains_descriptive_changes(self):
        ia, ib = identities()
        ib["seed"] = "1"
        result = analyze(document(cells={(-1, 0): WATER}), document(False), (ia, ib))
        self.assertFalse(result["controlled"])
        self.assertEqual("uncontrolled-observation", result["outcome"])
        self.assertEqual("partial", result["status"])
        self.assertEqual(1, result["counts"]["changed"])

    def test_invalid_intervals_and_modes_reject(self):
        mutations = (
            lambda d: d.update(schemaVersion=True),
            lambda d: d.update(schemaVersion=1.0),
            lambda d: d["columns"].append(deepcopy(d["columns"][0])),
            lambda d: d["columns"][0]["intervals"].append(
                dict(aquifer_analysis_policy.DRY, minY=0, maxYExclusive=1)
            ),
            lambda d: d["columns"][0]["intervals"][0].update(fluidId="minecraft:water"),
            lambda d: d["columns"][0]["intervals"][0].update(minY=-3),
            lambda d: d.update(phase="later-ticks"),
            lambda d: d.update(columnCount=999),
        )
        for mutation in mutations:
            doc = document()
            mutation(doc)
            with self.assertRaises(ValueError):
                aquifer_analysis_reader.decode_observation(doc)
        with self.assertRaises(ValueError):
            analyze(document(), document())


class AquiferRetentionTest(unittest.TestCase):
    def test_partial_column_map_is_transparent_and_total_is_unknown(self):
        a, b = document(cells={(-1, 0): WATER}), document(False)
        b["columns"][0]["intervals"] = [
            dict(aquifer_analysis_policy.DRY, minY=-2, maxYExclusive=0),
            dict(aquifer_analysis_policy.DRY, minY=1, maxYExclusive=5),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            result = aquifers.write_analysis(
                a,
                b,
                Path(tmp),
                primary_identity=identities()[0],
                control_identity=identities()[1],
            )
            _, _, rgba = _decode((Path(tmp) / "delta-water.png").read_bytes())
            self.assertEqual(0, rgba[3])
            self.assertIsNone(result["observations"][0]["deltaWaterCells"])
            self.assertEqual(1, result["observations"][0]["excludedCells"])

    def test_signed_maps_exact_intervals_and_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = (
                document(cells={(-1, 0): WATER}),
                document(False, cells={(0, 0): LAVA}),
            )
            result = aquifers.write_analysis(
                a,
                b,
                Path(tmp),
                primary_identity=identities()[0],
                control_identity=identities()[1],
            )
            exact = json.loads(
                gzip.decompress((Path(tmp) / "changed-intervals.json.gz").read_bytes())
            )
            self.assertEqual(
                2,
                sum(s[1] - s[0] for col in exact["columns"] for s in col["intervals"]),
            )
            signed = json.loads(
                gzip.decompress((Path(tmp) / "column-changes.json.gz").read_bytes())
            )
            self.assertEqual([1, 0], [c["delta"]["water"] for c in signed["columns"]])
            width, height, rgba = _decode((Path(tmp) / "delta-water.png").read_bytes())
            self.assertEqual((2, 1), (width, height))
            self.assertEqual(bytes((35, 35, 255, 255)), bytes(rgba[:4]))
            self.assertEqual(bytes((255, 255, 255, 255)), bytes(rgba[4:8]))
            for ref in result["evidence"]:
                self.assertEqual(digest(Path(tmp) / ref["path"]), ref["sha256"])

    def test_budget_and_bounded_gzip_protocol(self):
        with self.assertRaisesRegex(ValueError, "pre-generation budget"):
            aquifer_analysis_policy.preflight(
                dict(minX=0, minZ=0, maxXExclusive=256, maxZExclusive=256), -2, 5
            )
        with self.assertRaisesRegex(ValueError, "pre-generation budget"):
            aquifer_analysis_policy.preflight(
                dict(minX=0, minZ=0, maxXExclusive=128, maxZExclusive=128), 0, 4096
            )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "observation.gz"
            data = json.dumps(document()).encode()
            path.write_bytes(gzip.compress(data))
            self.assertEqual(
                document(),
                aquifer_analysis_reader.load_observation(
                    path, expected_sha256=digest(path)
                ),
            )
            path.write_bytes(gzip.compress(data) + gzip.compress(data))
            with self.assertRaisesRegex(ValueError, "exactly one"):
                aquifer_analysis_reader.load_observation(path)
            path.write_bytes(gzip.compress(data)[:-8])
            with self.assertRaisesRegex(ValueError, "incomplete"):
                aquifer_analysis_reader.load_observation(path)
            path.write_bytes(gzip.compress(b'{"schemaVersion":1,"schemaVersion":2}'))
            with self.assertRaises(ValueError):
                aquifer_analysis_reader.load_observation(path)
            path.write_bytes(gzip.compress(data))
            with patch.object(aquifer_analysis_reader, "MAX_DECODED_BYTES", 100):
                with self.assertRaisesRegex(ValueError, "decoded observation exceeds"):
                    aquifer_analysis_reader.load_observation(path)

    def test_load_evidence_matches_receipt_clocks_and_lengths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "verification/aquifers/columns.json.gz"
            path.parent.mkdir(parents=True)
            doc = document()
            data = json.dumps(doc).encode()
            path.write_bytes(gzip.compress(data))
            evidence = {k: deepcopy(v) for k, v in doc.items() if k != "columns"}
            evidence["kind"] = "aquifer-fluid-evidence"
            evidence["columns"] = dict(
                path="verification/aquifers/columns.json.gz",
                sha256=digest(path),
                bytes=path.stat().st_size,
                decodedBytes=len(data),
            )
            request = dict(
                aquifers=aquifer_analysis_policy.preflight(BOUNDS, -2, 5), haloChunks=0
            )
            receipt = dict(tick=42, gameTime=123, phase=aquifer_analysis_policy.PHASE)
            self.assertEqual(
                doc,
                aquifer_analysis_reader.load_evidence(root, evidence, request, receipt),
            )
            evidence["columns"]["decodedBytes"] += 1
            with self.assertRaisesRegex(ValueError, "decoded byte length"):
                aquifer_analysis_reader.load_evidence(root, evidence, request, receipt)
            evidence["columns"]["decodedBytes"] -= 1
            evidence["tick"] += 1
            with self.assertRaisesRegex(ValueError, "receipt: tick"):
                aquifer_analysis_reader.load_evidence(root, evidence, request, receipt)


if __name__ == "__main__":
    unittest.main()
