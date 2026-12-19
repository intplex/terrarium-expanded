"""Lossless surface biome dictionary validation without a producer or game."""

import gzip
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
import preview_bundle as bundle  # noqa: E402
from test_preview import effective_fixture, make_fixture, reference, write_json  # noqa: E402


class BiomeBundleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.receipt, self.reference = make_fixture(self.root)
        self.dictionary = ["minecraft:ocean", "minecraft:plains"]
        self.add_biomes()

    def write_plane(self, name, values, primitive, **metadata):
        size, packing = bundle.TYPES[primitive]
        path = self.root / "tiles/0000/attempt-1" / f"{name}.bin.gz"
        path.write_bytes(
            gzip.compress(b"".join(struct.pack(packing, v) for v in values), mtime=0)
        )
        self.receipt["fields"][name] = {
            **reference(self.root, path),
            "type": primitive,
            "shape": [2, 3],
            "decodedLength": 6 * size,
            **metadata,
        }

    def add_biomes(self, values=None, validity=None):
        self.write_plane(
            "biomeId",
            values if values is not None else [0, 1, 0, 0xFFFFFFFF, 0xFFFFFFFF, 0],
            "uint32",
            units="registry-id-index",
            validity="biomeIdValid",
            dictionary=self.dictionary,
        )
        self.write_plane(
            "biomeIdValid",
            validity if validity is not None else [1, 1, 1, 0, 2, 0],
            "uint8",
            units="validity-code",
            role="validity",
            codes={"0": "unobserved", "1": "valid", "2": "inapplicable"},
        )
        self.receipt["biomeSampling"] = {
            "label": "Surface biome source",
            "policy": "surface-only-quart-v1",
            "quartCoordinates": "floorDiv(sampleX,4), floorDiv(sampleZ,4)",
            "sourceBlockCoordinates": "QuartPos.toBlock(quartX), QuartPos.toBlock(quartZ)",
            "quartY": 0,
            "undergroundDelegate": False,
        }

    def rewrite(self):
        path = self.root / self.reference["path"]
        write_json(path, self.receipt)
        self.reference = reference(self.root, path)

    def verify(self):
        self.rewrite()
        return bundle.verify_tile(self.root, self.reference)

    def decoded_ids(self, tile):
        plane = tile.planes["biomeId"]
        return [
            plane.metadata["dictionary"][value] if code == 1 else None
            for value, code in zip(
                plane.iter_values(),
                tile.planes["biomeIdValid"].iter_values(),
                strict=True,
            )
        ]

    def worker_fixture(self):
        inputs = self.root / "inputs"
        write_json(inputs / "scenario.json", {"seed": "9007199254740993"})
        write_json(inputs / "preset.json", {})
        request = {
            "schemaVersion": 1,
            "kind": "preview-request",
            "id": "surface-biome-worker-fixture",
            "blocksPerPixel": 4,
            "scenarioSha256": bundle.digest(inputs / "scenario.json"),
            "codeIdentity": {"status": "unavailable", "reason": "fixture"},
            "layers": ["biomes"],
        }
        write_json(
            inputs / "effective-settings.json",
            {
                "schemaVersion": 1,
                "kind": "preview-effective-settings",
                "id": request["id"],
                "settings": effective_fixture(),
            },
        )
        inventory = {
            "schemaVersion": 1,
            "kind": "preview-input-inventory",
            "id": request["id"],
            "codeIdentity": request["codeIdentity"],
            "resources": [],
            "retainedRuntimeInputs": [],
            "surfaceBiomes": {
                "registrySha256": "a" * 64,
                "resolvedMappingsSha256": "b" * 64,
            },
        }
        result = {
            "schemaVersion": 1,
            "kind": "preview-worker-result",
            "id": request["id"],
            "status": "complete",
            "inputs": {
                name: reference(self.root, inputs / path)
                for name, path in (
                    ("scenario", "scenario.json"),
                    ("preset", "preset.json"),
                    ("effectiveSettings", "effective-settings.json"),
                )
            },
            "wallTimeSeconds": 0.1,
            "components": {"surfaceBiomes": "complete"},
        }
        self.write_worker(result, inventory)
        return request, result, inventory

    def write_worker(self, result, inventory):
        self.rewrite()
        result["tile"] = self.reference
        inventory_path = self.root / "inputs/inventory.json"
        write_json(inventory_path, inventory)
        result["inputs"]["inventory"] = reference(self.root, inventory_path)
        write_json(self.root / "worker-result.json", result)

    def test_unsigned_indexes_and_ignored_payload_round_trip(self):
        tile = self.verify()
        self.assertEqual(
            [0, 1, 0, 0xFFFFFFFF, 0xFFFFFFFF, 0],
            list(tile.planes["biomeId"].iter_values()),
        )
        self.assertEqual(
            [
                "minecraft:ocean",
                "minecraft:plains",
                "minecraft:ocean",
                None,
                None,
                None,
            ],
            self.decoded_ids(tile),
        )

    def test_dictionary_order_does_not_change_decoded_ids(self):
        original = self.decoded_ids(self.verify())
        self.dictionary = list(reversed(self.dictionary))
        self.add_biomes([1, 0, 1, 0, 0, 0])
        self.assertEqual(original, self.decoded_ids(self.verify()))

    def test_legacy_tile_without_biomes_is_still_supported(self):
        del self.receipt["fields"]["biomeId"]
        del self.receipt["fields"]["biomeIdValid"]
        self.assertNotIn("biomeId", self.verify().planes)

    def test_dictionary_must_be_unique_and_fully_qualified(self):
        for dictionary in (
            None,
            {},
            ["minecraft:ocean", "minecraft:ocean"],
            ["ocean"],
            ["Minecraft:ocean"],
            ["minecraft:"],
            [":ocean"],
            ["minecraft:ocean:extra"],
            ["minecraft:ocean\n"],
            [12],
        ):
            self.receipt["fields"]["biomeId"]["dictionary"] = dictionary
            with self.subTest(dictionary=dictionary):
                with self.assertRaisesRegex(ValueError, "dictionary"):
                    self.verify()

    def test_out_of_range_observed_index_is_rejected(self):
        for value in (2, 0xFFFFFFFF):
            self.add_biomes([value, 1, 0, 0, 0, 0])
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "index is out of range"):
                    self.verify()

    def test_empty_dictionary_is_valid_only_without_observed_ids(self):
        self.dictionary = []
        self.add_biomes(validity=[0] * 6)
        self.assertEqual([None] * 6, self.decoded_ids(self.verify()))
        self.add_biomes(validity=[1, 0, 0, 0, 0, 0])
        with self.assertRaisesRegex(ValueError, "index is out of range"):
            self.verify()

    def test_biome_field_and_validity_must_be_paired(self):
        for missing in ("biomeId", "biomeIdValid"):
            field = self.receipt["fields"].pop(missing)
            with self.subTest(missing=missing):
                with self.assertRaisesRegex(ValueError, "together"):
                    self.verify()
            self.receipt["fields"][missing] = field

    def test_biome_primitive_validity_and_units_are_checked(self):
        field = self.receipt["fields"]["biomeId"]
        for key, value in (
            ("type", "int32"),
            ("type", "uint8"),
            ("validity", "columnValid"),
            ("units", "block-y"),
            ("role", "validity"),
        ):
            previous = dict(field)
            field[key] = value
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError):
                    self.verify()
            field.clear()
            field.update(previous)

    def test_surface_sampling_policy_is_required_and_exact(self):
        policy = self.receipt["biomeSampling"]
        for invalid in (None, {}, "surface-only-quart-v1"):
            self.receipt["biomeSampling"] = invalid
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, "sampling policy"):
                    self.verify()
        for missing in policy:
            self.receipt["biomeSampling"] = {
                key: value for key, value in policy.items() if key != missing
            }
            with self.subTest(missing=missing):
                with self.assertRaisesRegex(ValueError, "sampling policy"):
                    self.verify()
        for key, value in (
            ("label", "Observed generated-chunk biomes"),
            ("policy", "underground-delegate-v1"),
            ("quartCoordinates", "round(x/4), round(z/4)"),
            ("sourceBlockCoordinates", "sampleX, sampleZ"),
            ("quartY", False),
            ("quartY", 0.0),
            ("quartY", -16),
            ("undergroundDelegate", True),
            ("undergroundDelegate", 0),
        ):
            self.receipt["biomeSampling"] = {**policy, key: value}
            with self.subTest(key=key, value=value):
                with self.assertRaisesRegex(ValueError, "sampling policy"):
                    self.verify()

    def test_invalid_validity_code_is_rejected(self):
        self.add_biomes(validity=[1, 1, 1, 3, 0, 0])
        with self.assertRaisesRegex(ValueError, "enum or mask"):
            self.verify()

    def test_biome_plane_truncation_is_rejected_after_rehash(self):
        metadata = self.receipt["fields"]["biomeId"]
        path = self.root / metadata["path"]
        path.write_bytes(path.read_bytes()[:-4])
        metadata["sha256"] = bundle.digest(path)
        with self.assertRaisesRegex(ValueError, "Truncated"):
            self.verify()

    def test_optional_biome_statistics_are_recomputed_from_valid_ids(self):
        stats = self.receipt["statistics"]
        stats.update(
            biomeValidSamples=3,
            biomeMissingSamples=3,
            biomeSampleCounts={"minecraft:ocean": 2, "minecraft:plains": 1},
            biomeQuartCellsSampled=3,
        )
        self.verify()
        for key, incorrect in (
            ("biomeValidSamples", 4),
            ("biomeMissingSamples", 0),
            ("biomeQuartCellsSampled", 2),
            ("biomeSampleCounts", {"minecraft:ocean": 3}),
            ("biomeSampleCounts", {"minecraft:ocean": 2, "minecraft:plains": True}),
        ):
            previous = stats[key]
            stats[key] = incorrect
            with self.subTest(key=key, incorrect=incorrect):
                with self.assertRaisesRegex(ValueError, "biome"):
                    self.verify()
            stats[key] = previous

    def test_quart_cell_count_uses_floor_division_and_deduplicates_observed_cells(self):
        self.receipt["blockBounds"] = {
            "minX": -1,
            "minZ": -1,
            "maxXExclusive": 2,
            "maxZExclusive": 1,
        }
        self.receipt["grid"].update(blocksPerPixel=1, anchorX=-1, anchorZ=-1)
        self.receipt["statistics"]["biomeQuartCellsSampled"] = 2
        self.verify()
        for incorrect in (3, True):
            self.receipt["statistics"]["biomeQuartCellsSampled"] = incorrect
            with self.subTest(incorrect=incorrect):
                with self.assertRaisesRegex(ValueError, "biomeQuartCellsSampled"):
                    self.verify()

    def test_frozen_biome_layer_requires_corresponding_fields(self):
        request, result, inventory = self.worker_fixture()
        bundle.verify_worker_result(self.root, request)
        request["layers"] = []
        with self.assertRaisesRegex(ValueError, "frozen layers"):
            bundle.verify_worker_result(self.root, request)
        request["layers"] = ["biomes"]
        del self.receipt["fields"]["biomeId"]
        del self.receipt["fields"]["biomeIdValid"]
        self.write_worker(result, inventory)
        with self.assertRaisesRegex(ValueError, "frozen layers"):
            bundle.verify_worker_result(self.root, request)

    def test_frozen_layers_are_validated_without_breaking_legacy_requests(self):
        request, _, _ = self.worker_fixture()
        for layers in (None, "biomes", ["biomes", "biomes"], [False], [""]):
            request["layers"] = layers
            with self.subTest(layers=layers):
                with self.assertRaisesRegex(ValueError, "Frozen preview layers"):
                    bundle.verify_worker_result(self.root, request)
        del request["layers"]
        bundle.verify_worker_result(self.root, request)

    def test_requested_biomes_require_complete_component_and_inventory_identity(self):
        request, result, inventory = self.worker_fixture()
        for components in (None, {}, {"surfaceBiomes": "failed"}):
            result["components"] = components
            self.write_worker(result, inventory)
            with self.subTest(components=components):
                with self.assertRaisesRegex(ValueError, "component did not complete"):
                    bundle.verify_worker_result(self.root, request)
        result["components"] = {"surfaceBiomes": "complete"}
        valid_identity = inventory["surfaceBiomes"]
        for identity in (
            None,
            {},
            "unavailable",
            {"registrySha256": "a" * 64},
            {**valid_identity, "registrySha256": "A" * 64},
            {**valid_identity, "resolvedMappingsSha256": "not-a-digest"},
            {**valid_identity, "registrySha256": 10**63},
        ):
            inventory["surfaceBiomes"] = identity
            self.write_worker(result, inventory)
            with self.subTest(identity=identity):
                with self.assertRaisesRegex(
                    ValueError, "registry and mapping identity"
                ):
                    bundle.verify_worker_result(self.root, request)

    def test_published_plan_layers_must_equal_frozen_request(self):
        request, result, _ = self.worker_fixture()
        request_path = self.root / "request.json"
        write_json(request_path, request)
        plan_path = self.root / "plan.json"
        plan = {
            "schemaVersion": 1,
            "kind": "preview-plan",
            "id": request["id"],
            "request": reference(self.root, request_path),
            "scenario": result["inputs"]["scenario"],
            "seed": "9007199254740993",
            "blocksPerPixel": 4,
            "requestedBounds": None,
            "codeIdentity": request["codeIdentity"],
            "layers": ["biomes"],
        }
        write_json(plan_path, plan)
        index_path = self.root / "preview.json"
        index = {
            "schemaVersion": 1,
            "kind": "preview",
            "id": request["id"],
            "status": "complete",
            "plan": reference(self.root, plan_path),
            "workerResult": reference(self.root, self.root / "worker-result.json"),
            "tiles": [result["tile"]],
            "inputs": result["inputs"],
            "seed": plan["seed"],
            **{key: self.receipt[key] for key in ("blockBounds", "grid", "statistics")},
        }
        write_json(index_path, index)
        bundle.read_preview(self.root)
        plan["layers"] = []
        write_json(plan_path, plan)
        index["plan"] = reference(self.root, plan_path)
        write_json(index_path, index)
        with self.assertRaisesRegex(ValueError, "plan differs"):
            bundle.read_preview(self.root)


if __name__ == "__main__":
    unittest.main()
