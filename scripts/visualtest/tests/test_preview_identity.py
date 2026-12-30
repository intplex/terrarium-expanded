"""Before/after attribution uses generation bytes, exact edits and frozen packs."""

import contextlib
import copy
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import visualtest.previews.bundle as bundle
import visualtest.previews.controller as preview
from visualtest.analysis.comparison import execute_compare
from visualtest.previews.identity import assess_identity
from visualtest.tests.test_preview import make_fixture, reference, write_json


def identity_fixture(
    root,
    *,
    code="a",
    fix="isolated_columns",
    seed="9007199254740993",
    source_bytes=b"geographic input",
    extra_source=False,
    incomplete=False,
    pack="starter",
    pack_hash="b",
    resource_bytes=b"dimension input",
    absent_code=False,
    palette="red",
    unrelated_preset=False,
    config_bytes=b"shared-tile-threads=4\n",
    retained_config=True,
    recovery_cache=None,
):
    """Publish real verified parent receipts; no mocked identity reader."""
    root = Path(root)
    scenario = root.parent / (root.name + "-scenario.json")
    write_json(scenario, {"seed": seed, "settings": {"base": "bundled"}})
    code_value = (
        {
            "status": "complete",
            "sourceTreeSha256": code * 64,
            "commit": "c" * 40,
            "dirty": False,
            "policy": "fixture-exact-source-bytes-v1",
            "scope": "preview-production-v1",
        }
        if not absent_code
        else {"status": "unavailable", "reason": "fixture"}
    )

    def run(request_path):
        request = bundle.read_json(request_path)
        receipt, tile_ref = make_fixture(root, request)
        result_path = root / "worker-result.json"
        result = bundle.read_json(result_path)
        settings_path = root / result["inputs"]["effectiveSettings"]["path"]
        settings = bundle.read_json(settings_path)
        settings["settings"].update(terrain_fixes=fix, seed=seed)
        write_json(settings_path, settings)
        result["inputs"]["effectiveSettings"] = reference(root, settings_path)
        preset_path = root / result["inputs"]["preset"]["path"]
        profile = {"terrain_fixes": fix, "zoom": 10, "inland_water": {"enabled": True}}
        preset = {
            "dimensions": {
                "minecraft:overworld": {
                    "generator": {"biome_source": profile, "settings": "fixture:noise"}
                }
            }
        }
        if unrelated_preset:
            preset["dimensions"]["minecraft:the_end"] = {"changed": True}
        write_json(preset_path, preset)
        result["inputs"]["preset"] = reference(root, preset_path)
        quality_path = root / receipt["sourceQuality"]["path"]
        quality = bundle.read_json(quality_path)
        source_path = root / quality["inventory"]["generation"]["path"]
        source_wrapper = bundle.read_json(source_path)
        records = []
        for dataset, name, data in (
            ("terrarium", "10/1/2", source_bytes),
            ("osm-coastline-mask", "6/3/4", b"OSM region bytes"),
            *(
                (("surface-water", "9/5/6", b"additional geographic tile"),)
                if extra_source
                else ()
            ),
        ):
            records.append(
                {
                    "id": "input-" + str(len(records)),
                    "dataset": dataset,
                    "provider": "https://example.test/" + dataset,
                    "zoom": 10,
                    "resource": name,
                    "observations": 1,
                    "versions": [
                        {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                    ],
                    "changedBytes": False,
                    "outcomes": ["decoded"],
                    "origins": ["disk"],
                }
            )
        if incomplete:
            records[0].update(versions=[], outcomes=["missing"])
        source_wrapper["inventory"].update(
            records=records,
            recordCount=len(records),
            stableBatchIdentity=not incomplete,
            missingKeys=int(incomplete),
        )
        write_json(source_path, source_wrapper)
        quality["inventory"]["generation"] = reference(root, source_path)
        write_json(quality_path, quality)
        receipt["sourceQuality"] = reference(root, quality_path)
        tile_path = root / tile_ref["path"]
        write_json(tile_path, receipt)
        result["tile"] = reference(root, tile_path)
        inventory_path = root / result["inputs"]["inventory"]["path"]
        inventory = bundle.read_json(inventory_path)
        resource_path = root / "inputs/resources/dimension.json"
        resource_path.parent.mkdir(parents=True, exist_ok=True)
        resource_path.write_bytes(resource_bytes)
        resource_ref = {**reference(root, resource_path), "resource": "/dimension.json"}
        runtime_refs = []
        if retained_config:
            config_path = root / "runtime-data/config/terrarium-expanded.properties"
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_bytes(config_bytes)
            runtime_refs.append(reference(root, config_path))
        if recovery_cache is not None:
            cache_path = (
                root
                / "runtime-data/cache/terrarium_expanded/terrain/bad_tile_registry/cache.bin"
            )
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_bytes(recovery_cache)
            runtime_refs.append(reference(root, cache_path))
        inventory.update(
            javaVersion="21.0.9",
            javaVendor="Fixture JVM",
            minecraftVersion="1.21.11",
            requestedIntegration="vanilla",
            effectiveIntegration="vanilla",
            packOrder=[
                {
                    "id": "server-earth",
                    "origin": pack,
                    "sha256": result["inputs"]["preset"]["sha256"]
                    if pack == "player-preset"
                    else pack_hash * 64,
                }
            ],
            resources=[resource_ref],
            retainedRuntimeInputs=runtime_refs,
            sourceQuality=receipt["sourceQuality"],
        )
        write_json(inventory_path, inventory)
        result["inputs"]["inventory"] = reference(root, inventory_path)
        write_json(result_path, result)
        return 0

    with (
        patch.object(preview, "code_identity", return_value=code_value),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        preview.execute_preview(
            root,
            scenario=scenario,
            project=root.parent,
            bounds={"minX": -5, "minZ": -3, "maxXExclusive": 5, "maxZExclusive": 4},
            spacing=4,
            layers="none",
            runner=run,
        )
    index_path = root / "preview.json"
    index = bundle.read_json(index_path)
    # Presentation is independently indexed; it is intentionally not an input.
    index["layers"] = {"height": {"legend": {"palette": palette}}}
    write_json(index_path, index)
    index, tile = bundle.read_preview(root)
    return SimpleNamespace(root=root, index=index, tiles=[tile])


class PreviewIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.before = identity_fixture(self.root / "before")

    def after(self, **options):
        return identity_fixture(self.root / "after", **options)

    def test_equal_inputs_and_palette_only_change_are_controlled(self):
        result = assess_identity(self.before, self.after(palette="blue"))
        self.assertEqual("controlled", result["classification"])
        self.assertEqual([], result["differences"])
        self.assertEqual(
            ["legends"], [d["path"] for d in result["presentationDifferences"]]
        )
        self.assertEqual(2, result["sourceIdentity"]["beforeObservedKeys"])

    def test_code_allowance_does_not_allow_input_bytes(self):
        after = self.after(code="b", source_bytes=b"updated source")
        result = assess_identity(self.before, after, ["code"])
        self.assertEqual("descriptive", result["classification"])
        self.assertTrue(
            next(
                d for d in result["differences"] if d["path"] == "code.sourceTreeSha256"
            )["allowed"]
        )
        self.assertFalse(
            next(
                d
                for d in result["differences"]
                if d["path"].startswith("sources.records")
            )["allowed"]
        )

    def test_known_code_edit_is_controlled_only_when_declared(self):
        after = self.after(code="b")
        self.assertEqual(
            "descriptive", assess_identity(self.before, after)["classification"]
        )
        self.assertEqual(
            "controlled",
            assess_identity(self.before, after, ["code"])["classification"],
        )

    def test_exact_terrain_fix_edit_preserves_other_settings_and_seed(self):
        after = self.after(fix="none")
        result = assess_identity(self.before, after, ["preset.terrain_fixes"])
        self.assertEqual("controlled", result["classification"])
        self.assertEqual(
            {"preset.terrain_fixes", "effective.preset.terrain_fixes"},
            {d["path"] for d in result["differences"]},
        )
        self.assertTrue(all(d["allowed"] for d in result["differences"]))
        self.assertEqual("isolated_columns", result["differences"][0]["before"])
        self.assertEqual("none", result["differences"][0]["after"])

    def test_accidental_seed_change_remains_unallowed(self):
        after = self.after(fix="none", seed="7")
        result = assess_identity(self.before, after, ["preset.terrain_fixes", "code"])
        self.assertEqual("descriptive", result["classification"])
        self.assertFalse(
            next(
                d
                for d in result["differences"]
                if d["path"] == "effective.settings.seed"
            )["allowed"]
        )

    def test_invalid_broad_unknown_and_seed_allowances_fail(self):
        after = self.after()
        for path in (
            "settings.terrain_fixes",
            "preset.*",
            "preset",
            "preset.inland_water",
            "preset.seed",
            "preset.typo",
            "inputs",
            "code.sourceTreeSha256",
        ):
            with (
                self.subTest(path=path),
                self.assertRaisesRegex(ValueError, "exact resolved preset scalar"),
            ):
                assess_identity(self.before, after, [path])

    def test_resources_and_aggregate_pack_bytes_remain_strict(self):
        after = self.after(
            code="b", fix="none", resource_bytes=b"new dimension", pack_hash="c"
        )
        result = assess_identity(self.before, after, ["code", "preset.terrain_fixes"])
        self.assertEqual("descriptive", result["classification"])
        self.assertEqual(
            {"resources", "packs"},
            {d["path"] for d in result["differences"] if not d["allowed"]},
        )

    def test_player_preset_pack_allows_only_verified_retained_preset_edits(self):
        before = identity_fixture(self.root / "player-before", pack="player-preset")
        after = self.after(pack="player-preset", fix="none")
        result = assess_identity(before, after, ["preset.terrain_fixes"])
        self.assertEqual("controlled", result["classification"])
        self.assertEqual(
            "verified-player-preset-only",
            next(d for d in result["differences"] if d["path"] == "packs")["reason"],
        )

    def test_unrelated_dimension_cannot_hide_in_player_preset(self):
        before = identity_fixture(self.root / "player-before", pack="player-preset")
        after = self.after(pack="player-preset", fix="none", unrelated_preset=True)
        result = assess_identity(before, after, ["preset.terrain_fixes"])
        self.assertEqual("descriptive", result["classification"])
        self.assertFalse(
            next(d for d in result["differences"] if d["path"] == "packs")["allowed"]
        )

    def test_unverified_generation_or_code_is_descriptive_even_when_equal(self):
        for name, options in (
            ("code", {"absent_code": True}),
            ("sources", {"incomplete": True}),
        ):
            before = identity_fixture(self.root / (name + "-before"), **options)
            after = identity_fixture(self.root / (name + "-after"), **options)
            with self.subTest(name=name):
                self.assertEqual(
                    "descriptive",
                    assess_identity(before, after, ["code"])["classification"],
                )

    def test_different_read_sets_need_frozen_union_evidence(self):
        result = assess_identity(self.before, self.after(extra_source=True), ["code"])
        self.assertEqual("descriptive", result["classification"])
        self.assertFalse(result["sourceIdentity"]["sameReadSet"])
        self.assertEqual(
            "different-read-sets-without-frozen-union-evidence",
            next(d for d in result["differences"] if d["path"] == "sources.readSet")[
                "reason"
            ],
        )

    def test_osm_region_versions_and_read_order_are_compared_by_key(self):
        after = self.after()
        inventory = after.tiles[0].quality["generationInventory"]["inventory"]
        inventory["records"].reverse()
        self.assertEqual(
            "controlled", assess_identity(self.before, after)["classification"]
        )
        osm = next(
            r for r in inventory["records"] if r["dataset"] == "osm-coastline-mask"
        )
        osm["versions"][0]["sha256"] = "f" * 64
        result = assess_identity(self.before, after, ["code"])
        self.assertEqual("descriptive", result["classification"])
        change = next(
            d for d in result["differences"] if d["path"].startswith("sources.records")
        )
        self.assertEqual("osm-coastline-mask", change["before"]["dataset"])

    def test_replay_cannot_supply_generation_equality(self):
        after = self.after(extra_source=True)
        quality = after.tiles[0].quality
        quality["replayInventory"] = copy.deepcopy(
            self.before.tiles[0].quality["generationInventory"]
        )
        self.assertEqual(
            "descriptive", assess_identity(self.before, after)["classification"]
        )

    def test_parent_bytes_remain_unchanged(self):
        after = self.after(code="b")
        hashes = {
            p: bundle.digest(p)
            for parent in (self.before, after)
            for p in parent.root.rglob("*")
            if p.is_file()
        }
        assess_identity(self.before, after, ["code"])
        self.assertEqual(hashes, {p: bundle.digest(p) for p in hashes})

    def test_runtime_config_change_is_not_hidden_by_code_allowance(self):
        after = self.after(code="b", config_bytes=b"shared-tile-threads=8\n")
        result = assess_identity(self.before, after, ["code"])
        self.assertEqual("descriptive", result["classification"])
        self.assertFalse(
            next(
                d for d in result["differences"] if d["path"] == "retainedConfiguration"
            )["allowed"]
        )

    def test_unpinned_regional_startup_config_is_descriptive(self):
        before = identity_fixture(self.root / "unpinned-before", retained_config=False)
        after = self.after(retained_config=False)
        result = assess_identity(before, after)
        self.assertEqual("descriptive", result["classification"])
        self.assertEqual(
            "generation-config-not-pinned-for-every-completed-attempt",
            next(
                d
                for d in result["differences"]
                if d["path"] == "runtimeConfiguration.support"
            )["reason"],
        )

    def test_later_recovery_cache_does_not_replace_consumed_byte_evidence(self):
        after = self.after(recovery_cache=b"later derived cache")
        result = assess_identity(self.before, after)
        self.assertEqual("controlled", result["classification"])
        self.assertEqual({}, result["retainedRecoveryCaches"]["before"])
        self.assertTrue(result["retainedRecoveryCaches"]["after"])

    def test_strict_comparison_publication_enforces_code_and_source_identity(self):
        equal = self.after()
        changed = identity_fixture(self.root / "changed-code", code="b")
        changed_inputs = identity_fixture(
            self.root / "changed-inputs", code="b", source_bytes=b"new geographic bytes"
        )
        for name, after, allowances, expected in (
            ("matching", equal, (), 0),
            ("undeclared-code", changed, (), 2),
            ("declared-code", changed, ("code",), 0),
            ("changed-source", changed_inputs, ("code",), 2),
        ):
            output = self.root / ("comparison-" + name)
            with self.subTest(name=name), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    expected,
                    execute_compare(
                        self.before.root,
                        after.root,
                        output,
                        allow_changes=allowances,
                        require_controlled=True,
                    ),
                )
                result = bundle.read_json(output / "comparison.json")
                self.assertEqual(expected, result["exitCode"])
                self.assertEqual(
                    "controlled" if expected == 0 else "descriptive",
                    result["classification"],
                )
                if expected == 0:
                    self.assertTrue((output / "report.html").is_file())
                else:
                    self.assertNotIn("fields", result)
                    self.assertFalse((output / "report.html").exists())

    def test_strict_comparison_allows_declared_terrain_fix_leaf(self):
        after = self.after(fix="none")
        output = self.root / "terrain-fix-comparison"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                execute_compare(
                    self.before.root,
                    after.root,
                    output,
                    allow_changes=("preset.terrain_fixes",),
                    require_controlled=True,
                ),
            )
        result = bundle.read_json(output / "comparison.json")
        self.assertEqual("controlled", result["classification"])
        self.assertTrue(all(d["allowed"] for d in result["identity"]["differences"]))


if __name__ == "__main__":
    unittest.main()
