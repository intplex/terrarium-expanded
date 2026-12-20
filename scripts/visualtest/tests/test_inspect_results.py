"""Future result-reader contracts use fixtures without running a producer."""

from copy import deepcopy
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
from inspect_results import load_result_source  # noqa: E402
from preview_bundle import digest, read_json  # noqa: E402
from test_preview import write_json  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures/inspection-results-v1"


class InspectResultTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="inspection result fixtures ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        shutil.copytree(FIXTURES / "verification", self.root / "verification")
        shutil.copytree(FIXTURES / "parity", self.root / "parity")

    def result(self, probe="water-placement"):
        return load_result_source(self.root / "verification", probe)

    def rewrite_probe(self, probe, mutation):
        root = self.root / "verification"
        index = read_json(root / "verification.json")
        reference = index["probes"][probe]["result"]
        path = root / reference["path"]
        result = read_json(path)
        mutation(result)
        write_json(path, result)
        reference["sha256"] = digest(path)
        write_json(root / "verification.json", index)

    def test_distinct_observation_types_retain_world_phase_clock_and_paths(self):
        for probe, expected in (
            ("water-placement", "water-placement"),
            ("caves", "cave-path"),
            ("structures", "structure-start"),
            ("fluid-updates", "fluid-interval"),
        ):
            with self.subTest(probe=probe):
                source = self.result(probe)
                record = source.cell(1, 0)
                self.assertEqual("observed", record["status"])
                self.assertEqual(expected, record["recordType"])
                self.assertEqual("synthetic-world-1", record["worldId"])
                self.assertIn("clock", record)
                self.assertEqual("post-full-end-of-tick", record["phase"])
                for evidence in record["evidence"]:
                    self.assertEqual(
                        evidence["sha256"], digest(source.root / evidence["path"])
                    )
                self.assertEqual("failed", source.outcomes["status"])
                self.assertEqual("failed", source.outcomes["worlds"][0]["shutdown"])

    def test_unrequested_missing_and_unselected_probes_stay_unobserved(self):
        for probe, expected in (
            ("aquifers", "not-requested"),
            ("vegetation", "missing"),
            (None, "not-requested"),
        ):
            with self.subTest(probe=probe):
                source = self.result(probe)
                self.assertEqual(expected, source.probe_status["status"])
                self.assertEqual("missing", source.cell(1, 0)["status"])
                self.assertIsNone(source.cell(1, 0)["sampled"])

    def test_sparse_gaps_are_not_nearby_exact_observations(self):
        source = self.result()
        rows = list(source.iter_cells())
        self.assertEqual(3, len(rows))
        self.assertEqual(
            ["missing", "observed", "missing"], [r["status"] for r in rows]
        )
        self.assertIsNone(rows[0]["sampled"])
        self.assertEqual({"x": -1, "z": 0}, rows[1]["sampled"])
        self.assertEqual(1, source.coverage["validSamples"])
        self.assertEqual(2, source.coverage["missingSamples"])

    def test_parity_reader_keeps_control_status_and_distinct_placement_records(self):
        source = load_result_source(self.root / "parity")
        self.assertEqual("parity", source.phase)
        self.assertEqual("descriptive", source.outcomes["classification"])
        self.assertEqual("model-parity", source.cell(1, 0)["recordType"])
        self.assertEqual(3, source.cell(1, 0)["fields"]["effectiveSolidTopY.delta"])
        with self.assertRaisesRegex(ValueError, "matching verification"):
            load_result_source(self.root / "parity", "water-placement")

    def test_wrong_record_type_duplicate_coordinates_and_clock_fail(self):
        mutations = (
            lambda result: result["observations"][0].update(
                recordType="structure-start"
            ),
            lambda result: result["observations"].append(
                deepcopy(result["observations"][0])
            ),
            lambda result: result["observations"][0].update(
                clock={"tick": -1, "gameTime": 5}
            ),
            lambda result: result["observations"][0].update(worldId="unknown-world"),
            lambda result: result.update(probe="caves"),
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                original = read_json(self.root / "verification/verification.json")
                reference = original["probes"]["water-placement"]["result"]
                path = self.root / "verification" / reference["path"]
                before = path.read_bytes()
                self.rewrite_probe("water-placement", mutation)
                with self.assertRaises(ValueError):
                    self.result()
                path.write_bytes(before)
                write_json(self.root / "verification/verification.json", original)

    def test_invalid_supporting_hash_and_path_fail_without_any_producer(self):
        self.rewrite_probe(
            "water-placement",
            lambda result: result["observations"][0]["evidence"][0].update(
                sha256="0" * 64
            ),
        )
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.result()
        self.rewrite_probe(
            "water-placement",
            lambda result: result["observations"][0]["evidence"][0].update(
                path="../foreign.json"
            ),
        )
        with self.assertRaises(ValueError):
            self.result()

    def test_unsupported_result_version_and_numeric_seed_reject(self):
        path = self.root / "parity/parity.json"
        index = read_json(path)
        index["schemaVersion"] = 2
        write_json(path, index)
        with self.assertRaises(ValueError):
            load_result_source(path)
        index["schemaVersion"] = 1
        index["seed"] = 9007199254740993
        write_json(path, index)
        with self.assertRaisesRegex(ValueError, "decimal string"):
            load_result_source(path)


if __name__ == "__main__":
    unittest.main()
