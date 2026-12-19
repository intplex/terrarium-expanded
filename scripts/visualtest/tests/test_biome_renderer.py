"""Biome maps retain names, coverage and palette identity without a producer."""

import gzip
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

SCRIPT_ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(SCRIPT_ROOT / "lib"))
import biome_palette  # noqa: E402
from biome_renderer import SurfaceBiomeRenderer  # noqa: E402
import preview_bundle as bundle  # noqa: E402
import preview_layers  # noqa: E402
from survey_png import _decode  # noqa: E402


class BiomeRendererTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def tile(self, dictionary, indexes=None, validity=None):
        indexes = [0, 1, 0, 1, 4294967295, 4294967295] if indexes is None else indexes
        validity = [1, 1, 1, 1, 0, 2] if validity is None else validity
        planes = {}
        for name, kind, values in (
            ("biomeId", "uint32", indexes),
            ("biomeIdValid", "uint8", validity),
        ):
            path = self.root / (name + ".bin.gz")
            path.write_bytes(
                gzip.compress(
                    b"".join(
                        struct.pack("<I" if kind == "uint32" else "<B", value)
                        for value in values
                    ),
                    mtime=0,
                )
            )
            metadata = {
                "type": kind,
                "dictionary": dictionary,
                "validity": "biomeIdValid",
                "sha256": bundle.digest(path),
            }
            planes[name] = bundle.VerifiedPlane(path, metadata, len(values))
        return bundle.VerifiedTile(
            {
                "id": "biome-fixture",
                "grid": {"width": 3, "height": 2, "blocksPerPixel": 4},
                "blockBounds": {
                    "minX": -5,
                    "minZ": -3,
                    "maxXExclusive": 5,
                    "maxZExclusive": 4,
                },
            },
            planes,
        )

    def test_palette_matches_shared_java_golden_values(self):
        fixture = json.loads(
            (SCRIPT_ROOT / "tests/fixtures/biome-palette-v1.json").read_text()
        )
        self.assertEqual(fixture["version"], biome_palette.VERSION)
        for identifier, color in fixture["colors"].items():
            with self.subTest(identifier=identifier):
                self.assertEqual(color, biome_palette.biome_color(identifier))

    def test_north_up_rgba_counts_searchable_ids_and_unknown_transparency(self):
        tile = self.tile(["minecraft:river", "minecraft:frozen_river"])
        result = SurfaceBiomeRenderer().render(tile, self.root / "images")
        width, height, pixels = _decode(result.image.read_bytes())
        self.assertEqual((3, 2), (width, height))
        expected = [
            bytes.fromhex(biome_palette.biome_color(name)[1:]) + b"\xff"
            for name in ("minecraft:river", "minecraft:frozen_river")
        ]
        self.assertEqual(
            b"".join([expected[0], expected[1], expected[0], expected[1], bytes(8)]),
            pixels,
        )
        self.assertEqual(
            {
                "plannedSamples": 6,
                "validSamples": 4,
                "missingSamples": 1,
                "inapplicableSamples": 1,
                "units": "retained samples",
            },
            result.coverage,
        )
        self.assertEqual("Surface biome source", result.legend["title"])
        self.assertEqual(
            ["minecraft:frozen_river", "minecraft:river"],
            [row["id"] for row in result.legend["swatches"]],
        )
        self.assertEqual([2, 2], [row["samples"] for row in result.legend["swatches"]])
        html = (self.root / "images/biomes.html").read_text()
        self.assertIn('type="search"', html)
        self.assertIn("Math.floor(x/4)", html)
        self.assertIn("4 / 6 valid retained samples", html)
        data = json.loads((self.root / "images/biomes.json").read_text())
        self.assertEqual(
            tile.planes["biomeId"].metadata["dictionary"], data["dictionary"]
        )
        self.assertEqual(tile.receipt["grid"], data["grid"])

    def test_render_only_pass_and_dictionary_order_preserve_decoded_names(self):
        first = self.tile(["minecraft:river", "minecraft:frozen_river"])
        a = SurfaceBiomeRenderer().render(first, self.root / "a")
        second = self.tile(
            ["minecraft:frozen_river", "minecraft:river"], [1, 0, 1, 0, 999, 999]
        )
        b = SurfaceBiomeRenderer().render(second, self.root / "b")
        self.assertEqual(a.image.read_bytes(), b.image.read_bytes())
        self.assertEqual(a.legend["swatches"], b.legend["swatches"])
        self.assertEqual(a.coverage, b.coverage)
        # Re-rendering read-only numeric inputs into another output is stable.
        c = SurfaceBiomeRenderer().render(second, self.root / "c")
        self.assertEqual(b.image.read_bytes(), c.image.read_bytes())
        self.assertEqual(b.legend, c.legend)

    def test_missing_plane_explains_requirement_and_never_creates_outputs(self):
        tile = bundle.VerifiedTile({"id": "numeric-only"}, {})
        with self.assertRaisesRegex(ValueError, "stored biomeId plane"):
            SurfaceBiomeRenderer().render(tile, self.root / "absent")
        self.assertFalse((self.root / "absent").exists())

    def test_layer_registered_and_existing_outputs_protected(self):
        self.assertEqual(("biomes",), preview_layers.select_layers("biomes"))
        self.assertIn("biomes", preview_layers.select_layers("all"))
        tile = self.tile(["minecraft:river", "minecraft:frozen_river"])
        result = preview_layers.render_layers(tile, self.root / "images", ("biomes",))
        original = result["biomes"].image.read_bytes()
        with self.assertRaises(FileExistsError):
            preview_layers.render_layers(tile, self.root / "images", ("biomes",))
        self.assertEqual(original, result["biomes"].image.read_bytes())


if __name__ == "__main__":
    unittest.main()
