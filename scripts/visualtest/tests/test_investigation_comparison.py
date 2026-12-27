"""Retained-world input comparability and aligned measurement differences."""

import copy
import unittest

import visualtest.analysis.investigate as analysis
from visualtest.analysis.investigation import (
    comparison,
)
from visualtest.tests.support.investigation import comparison_bundle


class ComparisonTests(unittest.TestCase):
    def pair(self):
        primary = comparison_bundle()
        control = copy.deepcopy(primary)
        control["manifest"]["runId"] = "control"
        return primary, control

    def test_matching_inputs_expose_actual_column_differences(self):
        primary, control = self.pair()
        control["columns"][0]["groundY"] += 1
        result = comparison.compare_bundles(primary, control)
        self.assertEqual("passed", result["status"])
        self.assertEqual([], result["reasons"])
        self.assertEqual(1, result["differentColumns"]["groundY"])

    def test_structure_setting_mismatch_cannot_pass_a_comparison_check(self):
        primary, control = self.pair()
        control["manifest"]["serverProperties"]["generate-structures"] = False
        result = comparison.compare_bundles(primary, control)
        self.assertEqual("not-comparable", result["status"])
        self.assertTrue(any("structures" in reason for reason in result["reasons"]))
        metrics = analysis.metric_values(
            {"case": "cave", "numericEvidence": {}, "comparison": result}
        )
        self.assertIsNone(metrics["comparison.changedColumns.groundY"])

    def test_player_pack_bytes_and_priority_must_match(self):
        for change in ("bytes", "order"):
            with self.subTest(change=change):
                primary, control = self.pair()
                packs = control["manifest"]["configurationSource"]["packs"]
                if change == "bytes":
                    packs[1]["sha256"] = "2" * 64
                else:
                    packs.reverse()
                result = comparison.compare_bundles(primary, control)
                self.assertEqual("not-comparable", result["status"])
                self.assertTrue(
                    any("player-pack" in reason for reason in result["reasons"])
                )

    def test_explicitly_empty_player_packs_are_known_but_missing_metadata_is_not(self):
        primary, control = self.pair()
        for item in (primary, control):
            item["manifest"]["configurationSource"]["packs"] = []
        self.assertEqual(
            "passed", comparison.compare_bundles(primary, control)["status"]
        )
        del control["manifest"]["configurationSource"]
        self.assertEqual(
            "not-comparable", comparison.compare_bundles(primary, control)["status"]
        )

    def test_dimension_halo_java_and_extraction_policy_must_match(self):
        changes = (
            ("world", "dimension_height", 512),
            ("region", "halo", {"minX": -80}),
            ("runtime", "java_version", "25.0.1"),
            ("runtime", "java_vendor", "Different JDK"),
            ("diagnostics", "extractionPolicyVersion", "generated-columns-v2"),
        )
        for section, field, value in changes:
            with self.subTest(section=section, field=field):
                primary, control = self.pair()
                control["manifest"][section][field] = value
                self.assertEqual(
                    "not-comparable",
                    comparison.compare_bundles(primary, control)["status"],
                )

    def test_relocated_runtime_and_pack_paths_preserve_byte_identity(self):
        primary, control = self.pair()
        entry = control["manifest"]["runtime"]["contentFingerprints"][0]
        entry["original_artifacts"][0]["path"] = "file:///other-machine/mod.jar"
        entry["runtime_roots"][0]["path"] = "jar:file:///other-cache/mod.jar!/"
        for pack in control["manifest"]["configurationSource"]["packs"]:
            pack.update(source="C:/other-checkout/pack", path="runtime/datapacks/pack")
        self.assertEqual(
            "passed", comparison.compare_bundles(primary, control)["status"]
        )

    def test_generated_common_normalization_requires_verified_matching_code(self):
        primary, control = self.pair()
        for index, item in enumerate((primary, control)):
            generated = {
                "id": f"generated_{index}",
                "canonical_id": "terrarium-common-development",
                "version": "1.0",
                "origin_kind": "PATH",
                "runtime_bytes_available": True,
                "normalization_reason": "Verified generated marker and loaded common-code origin",
                "code_resources_sha256": "3" * 64,
                "code_resources_hash_algorithm": "terrarium-code-resources-sha256-v1: verified code/resources",
                "original_artifacts": [{"sha256": str(index) * 64}],
                "runtime_roots": [{"sha256": str(index + 1) * 64}],
            }
            item["manifest"]["runtime"]["contentFingerprints"].append(generated)
        control["manifest"]["runtime"]["contentFingerprints"].reverse()
        self.assertEqual(
            "passed", comparison.compare_bundles(primary, control)["status"]
        )
        generated = control["manifest"]["runtime"]["contentFingerprints"][0]
        generated["code_resources_sha256"] = "4" * 64
        self.assertEqual(
            "not-comparable", comparison.compare_bundles(primary, control)["status"]
        )
        generated["code_resources_sha256"] = "3" * 64
        del generated["normalization_reason"]
        self.assertEqual(
            "not-comparable", comparison.compare_bundles(primary, control)["status"]
        )

    def test_missing_retained_input_metadata_remains_unavailable(self):
        for field in ("serverProperties", "world", "diagnostics"):
            with self.subTest(field=field):
                primary, control = self.pair()
                del primary["manifest"][field]
                del control["manifest"][field]
                result = comparison.compare_bundles(primary, control)
                self.assertEqual("not-comparable", result["status"])
                self.assertTrue(result["reasons"])
