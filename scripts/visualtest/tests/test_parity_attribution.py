"""ParityAttributionTests."""

import gzip
import json
import unittest
from copy import deepcopy

import visualtest.previews.bundle as bundle
from visualtest.tests.support.parity_case import ParityCase
from visualtest.tests.support.parity_fixture import parity_fixture, rewrite_run
from visualtest.tests.support.parity_model import PRODUCTION_IDENTITY, source_inventory
from visualtest.tests.test_preview import write_json


class ParityAttributionTests(ParityCase):
    def test_source_hash_change_is_uncontrolled_without_hiding_exact_values(self):
        pair = parity_fixture(self.root / "case")
        write_json(
            pair.run / "data/model-source-inventory.json",
            source_inventory("diagnostic-source-reference", changed=True),
        )
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(297, record["model"]["matched"])
        self.assertEqual(0, record["model"]["mismatched"])
        self.assertNotEqual("passed", record["status"])

    def test_shared_code_and_relevant_resource_changes_prevent_strict_pass(self):
        for changed in ("production", "resource"):
            with self.subTest(changed=changed):
                pair = parity_fixture(self.root / changed)
                if changed == "production":
                    pair.metadata["productionIdentity"] = dict(
                        PRODUCTION_IDENTITY, sha256="d" * 64
                    )
                else:
                    pair.metadata["modelResources"][0]["sha256"] = "d" * 64
                rewrite_run(pair)
                code, record, _ = self.compare(pair, "parity-" + changed)
                self.assertEqual(2, code, json.dumps(record, indent=2))
                self.assertEqual(0, record["model"]["mismatched"])

    def test_tool_and_loader_difference_does_not_replace_shared_code_identity(self):
        pair = parity_fixture(self.root / "case")
        pair.manifest["code"] = dict(commit="d" * 40, dirty=True)
        pair.manifest["requestedBackend"] = "client"
        pair.manifest["resolvedBackend"] = "client"
        pair.manifest["runtime"]["backend"] = "client"
        pair.manifest["runtime"]["loader_environment"] = "client"
        write_json(pair.run / "manifest.json", pair.manifest)
        self.assert_pass(self.compare(pair), 297)

    def test_unsupported_historical_policy_is_incomparable(self):
        pair = parity_fixture(self.root / "case")
        pair.source["policyVersion"] = "production-source-reference-v1"
        pair.metadata["sourceReferencePolicyVersion"] = pair.source["policyVersion"]
        rewrite_run(pair)
        code, record, _ = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))

    def test_policy_profile_header_and_active_dimension_require_agreement(self):
        for mutation in (
            "source-flags",
            "receipt-flags",
            "receipt-policy",
            "active-dimension",
        ):
            with self.subTest(mutation=mutation):
                pair = parity_fixture(self.root / mutation, spacing=8)
                if mutation == "source-flags":
                    pair.source["waterSuppressionEnabled"] = False
                elif mutation == "receipt-flags":
                    pair.metadata["terrainFixesMode"] = "none"
                elif mutation == "receipt-policy":
                    pair.metadata["sourceReferencePolicyVersion"] = (
                        "production-source-reference-v1"
                    )
                else:
                    pair.manifest["world"]["dimension"] = "minecraft:the_nether"
                    write_json(pair.run / "manifest.json", pair.manifest)
                rewrite_run(pair)
                code, record, _ = self.compare(pair, "parity-" + mutation)
                self.assertEqual(2, code, json.dumps(record, indent=2))
                self.assertEqual(0, record["model"]["mismatched"])

    def test_clock_types_and_ranges_are_validated_in_every_producer_record(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        original = dict(
            source=deepcopy(pair.source),
            investigation=deepcopy(pair.metadata),
            columns=deepcopy(pair.columns),
        )
        case = 0
        for location in ("source", "investigation", "columns", "diagnostics"):
            for field in ("snapshotTick", "snapshotGameTime"):
                for invalid in (True, -1, 1.5, "143", 1 << 63, None):
                    with self.subTest(location=location, field=field, invalid=invalid):
                        pair.source = deepcopy(original["source"])
                        pair.metadata = deepcopy(original["investigation"])
                        pair.columns = deepcopy(original["columns"])
                        target = {
                            "source": pair.source,
                            "investigation": pair.metadata,
                            "columns": pair.columns,
                        }.get(location)
                        if target is not None:
                            target[field] = invalid
                        rewrite_run(pair)
                        if location == "diagnostics":
                            path = pair.run / "data/diagnostics.json"
                            diagnostic = bundle.read_json(path)
                            diagnostic[field] = invalid
                            write_json(path, diagnostic)
                        case += 1
                        code, record, _ = self.compare(
                            pair, "invalid-clock-" + str(case)
                        )
                        self.assertEqual(1, code, json.dumps(record, indent=2))
                        self.assertIn(field, record["error"])

    def test_source_game_time_uses_recorded_investigation_fallback_and_preserves_unknown(
        self,
    ):
        from visualtest.analysis.results import load_result_source

        pair = parity_fixture(self.root / "case", spacing=8)
        self.assertNotIn("snapshotGameTime", pair.source)
        for index, game_time in enumerate((723, 0, None)):
            with self.subTest(game_time=game_time):
                if game_time is None:
                    pair.metadata.pop("snapshotGameTime", None)
                else:
                    pair.metadata["snapshotGameTime"] = game_time
                rewrite_run(pair)
                result = self.compare(pair, "source-clock-" + str(index))
                record = self.assert_pass(result, 10)
                source = load_result_source(result[2])
                self.assertEqual(
                    dict(tick=143, gameTime=game_time), source.cell(4, 4)["clock"]
                )
                self.assertEqual(
                    141, record["placement"]["clocks"]["blockSnapshotTick"]
                )
                self.assertEqual(
                    721, record["placement"]["clocks"]["blockSnapshotGameTime"]
                )

    def test_block_receipt_clock_must_agree_with_column_stream(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        for field in ("snapshotTick", "snapshotGameTime"):
            with self.subTest(field=field):
                rewrite_run(pair)
                path = pair.run / "data/diagnostics.json"
                diagnostic = bundle.read_json(path)
                diagnostic[field] += 1
                write_json(path, diagnostic)
                code, record, _ = self.compare(pair, "block-clock-" + field)
                self.assertEqual(1, code, json.dumps(record, indent=2))
                self.assertIn("disagrees", record["error"])

    def test_historical_policy_keeps_raw_discrepancies_without_verified_equality(self):
        pair = parity_fixture(self.root / "case", spacing=8)
        pair.source["policyVersion"] = "production-source-reference-v1"
        pair.metadata["sourceReferencePolicyVersion"] = pair.source["policyVersion"]
        selected = next(
            row for row in pair.source["columns"] if (row["x"], row["z"]) == (-16, -16)
        )
        selected["effectiveSolidTopY"] += 1
        rewrite_run(pair)
        code, record, output = self.compare(pair)
        self.assertEqual(2, code, json.dumps(record, indent=2))
        self.assertEqual(1, record["model"]["mismatched"])
        self.assertEqual(0, record["model"]["matched"])
        self.assertEqual(10, record["model"]["missing"])
        self.assertEqual(
            0, record["model"]["fields"]["effectiveSolidTopY"]["mismatched"]
        )
        self.assertEqual(10, record["model"]["fields"]["effectiveSolidTopY"]["missing"])
        self.assertEqual(10, record["support"]["plannedSamples"])
        self.assertEqual(287, record["support"]["unsampledBlockPositions"])
        with gzip.open(
            output / record["mismatches"]["path"], "rt", encoding="utf-8"
        ) as stream:
            raw = [json.loads(line) for line in stream]
        self.assertEqual(1, len(raw))
        self.assertFalse(raw[0]["controlled"])
        self.assertFalse(raw[0]["policySupported"])
        self.assertEqual((-16, -16), (raw[0]["x"], raw[0]["z"]))
        self.assertEqual(58, raw[0]["fields"]["effectiveSolidTopY"]["preview"]["value"])
        self.assertEqual(
            59, raw[0]["fields"]["effectiveSolidTopY"]["reference"]["value"]
        )


if __name__ == "__main__":
    unittest.main()
