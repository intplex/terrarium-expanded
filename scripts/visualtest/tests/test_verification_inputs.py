"""Real receipt integrity and bounded diagnostic derivation without Minecraft."""

import contextlib
import hashlib
import io
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.previews.bundle as bundle
import visualtest.previews.controller as preview
import visualtest.previews.regional as regional
from visualtest.previews.regional import identity as regional_identity
from visualtest.runtime.paths import PROJECT_ROOT
from visualtest.tests.support.regional import complete_task
from visualtest.tests.test_preview import make_fixture, reference, write_json
from visualtest.verification.inputs import prepare_verification_inputs
from visualtest.verification.runtime.input_profiles import (
    DIMENSION_RESOURCE,
    NOISE_RESOURCE,
    PROFILE_FIELDS,
    pack_tree_digest,
)

BOUNDS = dict(minX=-5, minZ=-3, maxXExclusive=5, maxZExclusive=4)


def upgrade_verification_fixture(root, result_name="worker-result.json"):
    """Give an ordinary numeric fixture real retained preset/resource contracts."""
    result = bundle.read_json(root / result_name)
    settings = bundle.read_json(root / result["inputs"]["effectiveSettings"]["path"])[
        "settings"
    ]
    source = {key: deepcopy(settings[key]) for key in PROFILE_FIELDS}
    source.update(
        type="terrarium_expanded:ecoregion_tiles",
        max_mountain_y=settings["requested_max_mountain_y"],
        biome_integration=settings["requested_biome_integration"],
    )
    preset = {
        "dimensions": {
            "minecraft:overworld": {
                "type": "minecraft:overworld",
                "generator": {
                    "type": "minecraft:noise",
                    "settings": "terrarium_expanded:earth_overworld",
                    "biome_source": source,
                },
            }
        }
    }
    preset_path = root / result["inputs"]["preset"]["path"]
    write_json(preset_path, preset)
    inventory_path = root / result["inputs"]["inventory"]["path"]
    inventory = bundle.read_json(inventory_path)
    dimension = {"min_y": -64, "height": 384, "logical_height": 384}
    noise = {
        "noise": {"min_y": -64, "height": 384},
        "default_block": {"Name": "minecraft:stone"},
        "default_fluid": {"Name": "minecraft:water"},
    }
    resources = []
    for name, value in ((DIMENSION_RESOURCE, dimension), (NOISE_RESOURCE, noise)):
        path = root / "inputs/resources" / name.lstrip("/")
        write_json(path, value)
        resources.append(dict(reference(root, path), resource=name))
    inventory.update(
        minecraftVersion="1.21.1",
        requestedIntegration=settings["requested_biome_integration"],
        effectiveIntegration="vanilla",
        packOrder=[
            dict(
                id="server-earth",
                origin="player-preset",
                sha256=bundle.digest(preset_path),
            )
        ],
        resources=resources,
    )
    write_json(inventory_path, inventory)
    result["inputs"]["preset"] = reference(root, preset_path)
    result["inputs"]["inventory"] = reference(root, inventory_path)
    preview.atomic_json(root / "worker-result.json", result)


def make_verification_parent(root, project=PROJECT_ROOT):
    """Publish a complete input-bearing preview; source preset can disappear."""
    root = Path(root)
    scenario_path = root.parent / (root.name + "-original-scenario.json")
    scenario = bundle.read_json(
        project / "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json"
    )
    scenario["seed"] = "9007199254740993"
    scenario["settings"] = {
        "worldPreset": "terrarium_expanded:earth",
        "presetFile": "historical-preset-no-longer-present.json",
    }
    write_json(scenario_path, scenario)

    def runner(path):
        request = bundle.read_json(path)
        make_fixture(root, request)
        upgrade_verification_fixture(root)
        return 0

    with (
        patch.object(
            preview,
            "code_identity",
            return_value={"status": "unavailable", "reason": "synthetic test"},
        ),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        preview.execute_preview(
            root,
            scenario=scenario_path,
            project=project,
            bounds=BOUNDS,
            spacing=4,
            layers="none",
            runner=runner,
        )
    return root


def republish_inputs(root, name, mutate):
    """Reseal an intentional fixture edit at all its immutable parents."""
    index = bundle.read_json(root / "preview.json")
    result = bundle.read_json(root / "worker-result.json")
    path = root / result["inputs"][name]["path"]
    value = bundle.read_json(path)
    mutate(value)
    write_json(path, value)
    result["inputs"][name] = reference(root, path)
    write_json(root / "worker-result.json", result)
    index["inputs"] = result["inputs"]
    index["workerResult"] = reference(root, root / "worker-result.json")
    write_json(root / "preview.json", index)


class VerificationInputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.parent = make_verification_parent(self.root / "preview")

    def prepare(self, bounds=None, **options):
        return prepare_verification_inputs(
            self.parent, bounds or BOUNDS, project=PROJECT_ROOT, **options
        )

    def test_derives_from_retained_inputs_and_keeps_sparse_missing_samples_unmatched(
        self,
    ):
        before = {
            p.relative_to(self.parent): bundle.digest(p)
            for p in self.parent.rglob("*")
            if p.is_file()
        }
        prepared = self.prepare()
        self.assertEqual("9007199254740993", prepared["scenario"]["seed"])
        self.assertEqual([], prepared["scenario"]["captures"])
        self.assertEqual([], prepared["scenario"]["expectations"])
        self.assertEqual(
            "resolved-preset.json", prepared["scenario"]["settings"]["presetFile"]
        )
        self.assertEqual(
            dict(scoredColumns=70, interiorChunks=4, requestedChunks=36),
            prepared["cost"],
        )
        self.assertEqual(
            dict(
                blocksPerPixel=4,
                observedSamples=6,
                matchedSamples=5,
                unmatchedColumns=65,
            ),
            prepared["previewCoverage"],
        )
        self.assertFalse(prepared["sourceIdentity"]["reconstructsBytes"])
        self.assertEqual(
            before,
            {
                p.relative_to(self.parent): bundle.digest(p)
                for p in self.parent.rglob("*")
                if p.is_file()
            },
        )

    def test_negative_chunk_floor_division_and_declared_halo(self):
        prepared = self.prepare(
            dict(minX=-3, minZ=-1, maxXExclusive=0, maxZExclusive=1), halo_chunks=0
        )
        self.assertEqual(2, prepared["cost"]["requestedChunks"])
        self.assertEqual(6, prepared["cost"]["scoredColumns"])

    def test_bounds_empty_outside_oversized_and_invalid_halo_are_rejected(self):
        for bounds in (
            dict(BOUNDS, minX=-6),
            dict(BOUNDS, maxXExclusive=513),
            dict(BOUNDS, maxZExclusive=-3),
            dict(BOUNDS, minX=False),
        ):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                self.prepare(bounds)
        for halo in (-1, 9, True):
            with self.subTest(halo=halo), self.assertRaises(ValueError):
                self.prepare(halo_chunks=halo)

    def test_missing_pack_identity_is_rejected(self):
        republish_inputs(self.parent, "inventory", lambda value: value.pop("packOrder"))
        with self.assertRaisesRegex(ValueError, "pack inventory"):
            self.prepare()

    def test_wrong_pack_hash_and_order_are_rejected(self):
        republish_inputs(
            self.parent,
            "inventory",
            lambda value: value["packOrder"][0].update(sha256="0" * 64),
        )
        with self.assertRaisesRegex(ValueError, "pack bytes"):
            self.prepare()

    def test_unsupported_runtime_and_inconsistent_preset_are_rejected(self):
        republish_inputs(
            self.parent,
            "inventory",
            lambda value: value.update(minecraftVersion="1.21.11"),
        )
        with self.assertRaisesRegex(ValueError, "runtime profile"):
            self.prepare()
        # The unrelated runtime error cannot mask this independent preset check.
        other = make_verification_parent(self.root / "other")
        republish_inputs(
            other,
            "preset",
            lambda value: value["dimensions"]["minecraft:overworld"]["generator"][
                "biome_source"
            ].update(zoom=9),
        )
        with self.assertRaisesRegex(ValueError, "effective setting differ"):
            prepare_verification_inputs(other, BOUNDS, project=PROJECT_ROOT)

    def test_linked_input_corruption_is_rejected(self):
        path = self.parent / "inputs/resources" / DIMENSION_RESOURCE.lstrip("/")
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.prepare()

    def test_verified_runtime_inputs_are_returned_for_owned_copy_only(self):
        path = self.parent / "runtime-data/config/terrarium-expanded.properties"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"shared-tile-threads=4\n")
        republish_inputs(
            self.parent,
            "inventory",
            lambda value: value["retainedRuntimeInputs"].append(
                reference(self.parent, path)
            ),
        )
        prepared = self.prepare()
        self.assertEqual(
            [
                dict(
                    source=path,
                    path="config/terrarium-expanded.properties",
                    sha256=bundle.digest(path),
                )
            ],
            prepared["runtimeInputs"],
        )

    def test_original_parent_configuration_bytes_are_pinned_for_offline_audit(self):
        prepared = self.prepare()
        retained = {value["path"]: value for value in prepared["retainedInputs"]}
        for name in (
            "parent/preview.json",
            "parent/plan.json",
            "parent/request.json",
            "parent/worker-result.json",
            "parent/inputs/scenario.json",
            "parent/inputs/resolved-preset.json",
            "parent/inputs/effective-settings.json",
            "parent/inputs/inventory.json",
        ):
            self.assertIn(name, retained)
            self.assertEqual(
                bundle.digest(retained[name]["source"]), retained[name]["sha256"]
            )
        self.assertFalse(
            any(value["path"].endswith(".bin.gz") for value in retained.values())
        )

    def test_missing_effective_setting_is_unavailable_not_a_default(self):
        republish_inputs(
            self.parent,
            "effectiveSettings",
            lambda value: value["settings"].pop("sea_level"),
        )
        with self.assertRaisesRegex(ValueError, "sea_level"):
            self.prepare()

    def test_retained_resource_bytes_must_support_the_declared_vertical_range(self):
        inventory = bundle.read_json(self.parent / "inputs/inventory.json")
        noise_reference = next(
            value
            for value in inventory["resources"]
            if value["resource"] == NOISE_RESOURCE
        )
        path = self.parent / noise_reference["path"]
        noise = bundle.read_json(path)
        noise["noise"]["height"] = 256
        write_json(path, noise)

        def update(value):
            for resource in value["resources"]:
                if resource["resource"] == NOISE_RESOURCE:
                    resource["sha256"] = bundle.digest(path)

        republish_inputs(self.parent, "inventory", update)
        with self.assertRaisesRegex(ValueError, "dimension/noise bytes"):
            self.prepare()

    def test_original_ordered_packs_cannot_be_reinterpreted(self):
        # Scenario references are pinned by the plan and request as well as the
        # worker. Instead of editing that tree, provide the changed profile at
        # the narrow derivation boundary after the normal reader verifies it.
        from visualtest.verification.runtime.input_profiles import _pack_order

        scenario = bundle.read_json(self.parent / "inputs/scenario.json")
        scenario["datapackOrder"] = ["unexpected"]
        inventory = bundle.read_json(self.parent / "inputs/inventory.json")
        with self.assertRaisesRegex(ValueError, "pack priority"):
            _pack_order(
                scenario, inventory, inventory["packOrder"][0]["sha256"], PROJECT_ROOT
            )

    def test_pack_tree_digest_matches_the_documented_java_byte_policy(self):
        directory = self.root / "pack"
        write_json(directory / "z.json", {"z": True})
        write_json(directory / "nested/a.json", {"a": 1})
        expected = hashlib.sha256()
        for name in ("nested/a.json", "z.json"):
            path = directory / name
            expected.update(
                name.encode()
                + b"\0"
                + hashlib.sha256(path.read_bytes()).hexdigest().encode()
                + b"\n"
            )
        self.assertEqual(expected.hexdigest(), pack_tree_digest(directory))

    def test_partial_regional_footprint_derives_settings_without_inventing_samples(
        self,
    ):
        from visualtest.tests.support.regional import bounds

        scenario = self.root / "regional-scenario.json"
        document = bundle.read_json(
            PROJECT_ROOT
            / "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json"
        )
        document["settings"] = {
            "worldPreset": "terrarium_expanded:earth",
            "base": "server-earth",
            "presetOverrides": {"zoom": 10, "biome_integration": "vanilla"},
        }
        write_json(scenario, document)
        output = self.root / "regional"
        identity = {"status": "complete", "sourceTreeSha256": "a" * 64}

        def runner(path):
            request = bundle.read_json(path)
            for task in request["tasks"]:
                task_path = Path(task["request"])
                # The live collector must only see the final resource hashes.
                staged = "fixture-staged-result.json"
                completed = complete_task(task_path, result_name=staged)
                upgrade_verification_fixture(Path(completed["output"]), staged)
            return 0

        selected = bounds(-5, -3, 27, 4)
        with (
            patch.object(regional_identity, "code_identity", return_value=identity),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            regional.plan_regional_preview(
                output,
                scenario=scenario,
                project=PROJECT_ROOT,
                block_bounds=selected,
                spacing=4,
                tile_blocks=16,
                layers="none",
            )
            self.assertEqual(
                0,
                regional.execute_regional_preview(
                    output, project=PROJECT_ROOT, runner=runner, max_tiles=1
                ),
            )
        prepared = prepare_verification_inputs(
            output, bounds(18, -3, 27, 4), project=PROJECT_ROOT
        )
        self.assertEqual("preview-regional", prepared["parent"]["kind"])
        self.assertEqual(0, prepared["previewCoverage"]["matchedSamples"])
        self.assertEqual(63, prepared["previewCoverage"]["unmatchedColumns"])


if __name__ == "__main__":
    unittest.main()
