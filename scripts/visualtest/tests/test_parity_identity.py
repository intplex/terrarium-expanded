"""Strict effective packs, runtime modifiers and required consumed dependencies."""

import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from visualtest.analysis.parity_identity import (
    RUNTIME_POLICIES,
    _packs,
    _production,
    _records,
    _required_dependencies,
    _runtime_modules,
    _tree_digest,
    assess_identity,
)
from visualtest.runtime.paths import PROJECT_ROOT


class ParityIdentityTests(unittest.TestCase):
    def test_canonical_v2_retains_raw_identity_without_comparing_layout_differences(
        self,
    ):
        raw = {
            "schemaVersion": 1,
            "kind": "shared-production-identity",
            "status": "complete",
            "policy": "common-loaded-class-bytes-v1",
            "sha256": "a" * 64,
            "classes": 3,
        }
        canonical = {
            **raw,
            "policy": "common-loaded-class-canonical-v2",
            "sha256": "b" * 64,
            "rawPolicy": raw["policy"],
            "rawSha256": raw["sha256"],
            "asmVersion": "9.9",
        }
        other_layout = {**canonical, "rawSha256": "c" * 64}
        self.assertIsNotNone(_production(raw))
        self.assertIsNone(_production({**raw, "schemaVersion": True}))
        self.assertEqual(_production(canonical), _production(other_layout))
        self.assertNotEqual(_production(raw), _production(canonical))
        invalid = deepcopy(canonical)
        del invalid["rawSha256"]
        self.assertIsNone(_production(invalid))
        self.assertIsNone(_production({**canonical, "asmVersion": "unknown"}))

    def test_staged_and_active_pack_bytes_must_both_match(self):
        with tempfile.TemporaryDirectory(prefix="parity packs ") as directory:
            root = Path(directory)
            staged = root / "configuration/datapack/server-earth"
            staged.mkdir(parents=True)
            (staged / "pack.mcmeta").write_text('{"pack":{"pack_format":48}}')
            active = root / "runtime/earth-world/datapacks/server-earth"
            shutil.copytree(staged, active)
            expected = _tree_digest(staged)
            manifest = {
                "configurationSource": {
                    "packs": [
                        {
                            "id": "server-earth",
                            "origin": "starter",
                            "source_sha256": expected,
                            "sha256": expected,
                            "path": staged.relative_to(root).as_posix(),
                        }
                    ]
                },
                "installedWorldPacks": [
                    {
                        "id": "server-earth",
                        "sha256": expected,
                        "path": active.relative_to(root).as_posix(),
                    }
                ],
            }
            self.assertEqual(
                [{"id": "server-earth", "origin": "starter", "sha256": expected}],
                _packs(root, manifest),
            )
            absent = deepcopy(manifest)
            del absent["installedWorldPacks"]
            self.assertIsNone(_packs(root, absent))
            (active / "pack.mcmeta").write_text("changed active pack")
            with self.assertRaisesRegex(
                ValueError, "Active diagnostic datapack SHA-256"
            ):
                _packs(root, manifest)

    def test_aggregate_cannot_hide_a_changed_version_between_tiles(self):
        first = {
            "stableBatchIdentity": True,
            "records": [
                {
                    "dataset": "terrarium",
                    "provider": "https://example.test",
                    "zoom": 10,
                    "resource": "1/2",
                    "versions": [{"sha256": "a" * 64, "bytes": 30}],
                    "outcomes": ["decoded"],
                }
            ],
        }
        same = deepcopy(first)
        self.assertTrue(_records([first, same])[1])
        same["records"][0]["versions"][0]["sha256"] = "b" * 64
        records, stable = _records([first, same])
        self.assertFalse(stable)
        self.assertEqual(2, len(next(iter(records.values()))["versions"]))
        unknown_zoom = deepcopy(first)
        unknown_zoom["records"][0]["zoom"] = None
        self.assertFalse(_records([unknown_zoom])[1])
        resource_zoom = deepcopy(first)
        resource_zoom["records"][0]["zoom"] = -1
        self.assertTrue(_records([resource_zoom])[1])

    def test_dependency_policy_requires_terrain_configuration_recovery_and_enabled_water(
        self,
    ):
        off = [{"settings": {"inland_water": {"enabled": False}}}]
        self.assertEqual(
            {"terrarium", "runtime-config", "recovery-rules"},
            _required_dependencies(off, []),
        )
        on = [{"settings": {"inland_water": {"enabled": True}}}]
        observed = [("osm-coastline-mask", "provider", 6, "1/2")]
        self.assertEqual(
            {
                "terrarium",
                "runtime-config",
                "recovery-rules",
                "surface-water",
                "osm-coastline-mask",
            },
            _required_dependencies(on, observed),
        )

    def test_runtime_modules_are_pinned_to_the_recorded_minecraft_version(self):
        for version, api, architectury, squaremap in (
            ("1.21.1", "0.116.9+1.21.1", "13.0.8", "1.3.2"),
            ("1.21.11", "0.141.3+1.21.11", "19.0.1", "1.3.12"),
        ):
            with self.subTest(version=version):
                runtime = {
                    "mods": [
                        {"id": "minecraft", "version": version},
                        {"id": "fabric-api", "version": api},
                        {"id": "architectury", "version": architectury},
                        {"id": "squaremap", "version": squaremap},
                    ]
                }
                self.assertEqual([], _runtime_modules(runtime)[0])
                runtime["mods"][-1]["version"] = (
                    "1.3.12" if version == "1.21.1" else "1.3.2"
                )
                self.assertIn(
                    "unrecognized-or-unpinned-runtime-mod:squaremap",
                    _runtime_modules(runtime)[0],
                )
        runtime["minecraft_version"] = "1.21.1"
        self.assertIn(
            "unrecognized-or-unpinned-runtime-mod:minecraft",
            _runtime_modules(runtime)[0],
        )
        runtime["minecraft_version"] = "unsupported"
        self.assertIn("unsupported-minecraft-runtime", _runtime_modules(runtime)[0])

    def test_parity_uses_the_pinned_server_observer_modules(self):
        modules = PROJECT_ROOT / "fabric/src/gametest/resources/squaremap-modules.json"
        policy = json.loads(RUNTIME_POLICIES["1.21.1"].read_text(encoding="utf-8"))
        self.assertEqual(
            json.loads(modules.read_text(encoding="utf-8")),
            policy["observationModules"],
        )

    def test_unknown_mods_cannot_be_normalized_as_observation_tools(self):
        runtime = {"mods": [{"id": "minecraft", "version": "1.21.11"}]}
        self.assertEqual([], _runtime_modules(runtime)[0])
        runtime["mods"].append(
            {"id": "terrain_modifier", "version": "1", "allowed": True}
        )
        self.assertIn(
            "unrecognized-or-unpinned-runtime-mod:terrain_modifier",
            _runtime_modules(runtime)[0],
        )
        runtime["mods"][-1] = {
            "id": "generated_1234",
            "version": "1",
            "generated_terrarium_common_container": True,
        }
        self.assertIn(
            "generated-common-content-unverified:generated_1234",
            _runtime_modules(runtime)[0],
        )

    def test_implicit_fabric_pack_requires_verified_1_21_1_fabric_api(self):
        from visualtest.analysis.comparison import read_comparison_bundle
        from visualtest.tests.support.parity_fixture import parity_fixture

        with tempfile.TemporaryDirectory(prefix="parity fabric pack ") as directory:
            pair = parity_fixture(Path(directory) / "case", spacing=8)
            parent = read_comparison_bundle(pair.preview)
            metadata = {**pair.source, "investigationInputs": pair.metadata}
            for version, api, recognized in (
                ("1.21.1", "0.116.9+1.21.1", True),
                ("1.21.1", None, False),
                ("1.21.1", "unverified", False),
                ("1.21.11", "0.141.3+1.21.11", False),
            ):
                with self.subTest(version=version, api=api):
                    manifest = deepcopy(pair.manifest)
                    manifest["world"]["loaded_packs"] = [{"id": "fabric"}]
                    mods = [{"id": "minecraft", "version": version}]
                    if api:
                        mods.append({"id": "fabric-api", "version": api})
                    manifest["runtime"].update(minecraft_version=version, mods=mods)
                    outcome = assess_identity(
                        parent,
                        pair.run,
                        manifest,
                        pair.results,
                        pair.launcher,
                        metadata,
                    )
                    reasons = {reason["path"] for reason in outcome["reasons"]}
                    self.assertEqual(
                        recognized, "unrecognizedLoadedPacks" not in reasons
                    )
                    self.assertEqual(recognized, outcome["status"] == "matched")

    def test_stable_unrelated_inventories_and_unknown_loaded_packs_cannot_pass(self):
        from visualtest.analysis.comparison import read_comparison_bundle
        from visualtest.tests.support.parity_fixture import parity_fixture
        from visualtest.tests.test_preview import reference, write_json

        with tempfile.TemporaryDirectory(prefix="parity identity inputs ") as directory:
            pair = parity_fixture(Path(directory) / "case", spacing=8)
            parent = read_comparison_bundle(pair.preview)
            metadata = {**pair.source, "investigationInputs": pair.metadata}
            for loaded in (
                [{"id": "generated_untracked_override"}],
                [None],
                [{"id": "vanilla"}, {"id": "vanilla"}],
            ):
                manifest = deepcopy(pair.manifest)
                manifest["world"]["loaded_packs"] = loaded
                outcome = assess_identity(
                    parent, pair.run, manifest, pair.results, pair.launcher, metadata
                )
                self.assertEqual("uncontrolled", outcome["status"])
            inventory = deepcopy(
                parent.tiles[0].quality["generationInventory"]["inventory"]
            )
            inventory["records"] = [
                row
                for row in inventory["records"]
                if row["dataset"] == "runtime-config"
            ]
            inventory["recordCount"] = len(inventory["records"])
            parent.tiles[0].quality["generationInventory"]["inventory"] = inventory
            diagnostic = deepcopy(inventory)
            diagnostic["id"] = diagnostic["phase"] = "diagnostic-source-reference"
            path = pair.run / "data/model-source-inventory.json"
            write_json(path, diagnostic)
            pair.metadata["modelSourceInventory"] = reference(pair.run, path)
            outcome = assess_identity(
                parent, pair.run, pair.manifest, pair.results, pair.launcher, metadata
            )
            self.assertEqual("uncontrolled", outcome["status"])
            self.assertTrue(
                any(
                    reason["reason"] == "required-production-dependency-unobserved"
                    for reason in outcome["reasons"]
                )
            )

    def test_malformed_nested_identity_objects_are_invalid_inputs(self):
        from visualtest.analysis.comparison import read_comparison_bundle
        from visualtest.tests.support.parity_fixture import parity_fixture

        with tempfile.TemporaryDirectory(
            prefix="malformed parity identity "
        ) as directory:
            pair = parity_fixture(Path(directory) / "case", spacing=8)
            parent = read_comparison_bundle(pair.preview)
            metadata = {**pair.source, "investigationInputs": pair.metadata}
            for name in ("world", "runtime", "configurationSource"):
                for value in (None, [], "malformed"):
                    with self.subTest(name=name, value=value):
                        manifest = deepcopy(pair.manifest)
                        manifest[name] = value
                        with self.assertRaisesRegex(
                            ValueError, "must be a JSON object"
                        ):
                            assess_identity(
                                parent,
                                pair.run,
                                manifest,
                                pair.results,
                                pair.launcher,
                                metadata,
                            )
            with self.assertRaisesRegex(
                ValueError, "investigationInputs must be a JSON object"
            ):
                assess_identity(
                    parent,
                    pair.run,
                    pair.manifest,
                    pair.results,
                    pair.launcher,
                    {**metadata, "investigationInputs": []},
                )
