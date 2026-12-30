"""Signed numeric storage, directional maps and bounded local comparison assets."""

import gzip
import json
import struct
import tempfile
import unittest
from array import array
from pathlib import Path

import visualtest.maps.comparison_report as report
from visualtest.maps.survey_png import _decode
from visualtest.previews.bundle import digest
from visualtest.tests.test_map_viewer import Document


class ComparisonProductsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="comparison products ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "comparison"
        self.output.mkdir()
        self.grid = dict(
            width=5,
            height=1,
            blocksPerPixel=1,
            zoom=10,
            blockBounds=dict(minX=-3, maxXExclusive=2, minZ=7, maxZExclusive=8),
        )
        self.comparison = dict(
            id="fixture",
            classification="controlled",
            fields=dict(
                oceanMask=dict(
                    transitions=[dict(before="land", after="ocean", count=1)]
                )
            ),
        )
        self.planes = dict(
            terrainY=dict(values=array("q", [-2, 0, 1, 5, 999])),
            oceanMask=dict(
                kind="categorical",
                values=array("I", [0, 1, 2, 1, 999]),
                dictionary=["land → ocean", "land → land", "ocean → land"],
                unchangedCodes=[1],
            ),
        )
        self.validity = dict(
            terrainY=bytearray([1, 1, 1, 1, 0]), oceanMask=bytearray([1, 1, 1, 1, 0])
        )

    def write(self):
        return report.write_comparison_products(
            self.output, self.comparison, self.grid, self.planes, self.validity
        )

    def read(self, relative):
        return json.loads((self.output / relative).read_text(encoding="utf-8"))

    def test_planes_are_lossless_and_invalid_payload_canonicalized(self):
        products = self.write()
        receipt = self.read(products["planes"]["path"])["fields"]["terrainY"]
        self.assertEqual("int64", receipt["primitive"])
        self.assertEqual(40, receipt["decodedBytes"])
        self.assertEqual(
            [-2, 0, 1, 5, 0],
            list(
                struct.unpack(
                    "<5q", gzip.decompress((self.output / receipt["path"]).read_bytes())
                )
            ),
        )
        self.assertEqual(
            bytes([1, 1, 1, 1, 0]),
            gzip.decompress((self.output / receipt["validity"]["path"]).read_bytes()),
        )
        self.assertEqual(digest(self.output / receipt["path"]), receipt["sha256"])

    def test_signed_scale_is_symmetric_and_missing_is_transparent(self):
        products = self.write()
        layer = products["layers"]["terrain-y"]
        self.assertEqual([-5, 5], layer["legend"]["symmetricRange"])
        width, height, pixels = _decode((self.output / layer["image"]).read_bytes())
        self.assertEqual((5, 1), (width, height))
        self.assertEqual(bytes([247, 247, 247, 255]), pixels[4:8])
        self.assertEqual(bytes([178, 24, 43, 255]), pixels[12:16])
        self.assertEqual(bytes(4), pixels[16:20])
        self.assertGreater(pixels[2], pixels[0], "Negative deltas are blue")

    def test_transition_overlay_excludes_unchanged_without_losing_validity(self):
        products = self.write()
        layer = products["layers"]["ocean-mask"]
        _, _, full = _decode((self.output / layer["image"]).read_bytes())
        _, _, changed = _decode(
            (self.output / layer["changeOverlay"]["path"]).read_bytes()
        )
        self.assertEqual([255, 255, 255, 255, 0], list(full[3::4]))
        self.assertEqual([255, 0, 255, 0, 0], list(changed[3::4]))
        csv = (self.output / products["transitions"]["oceanMask"]["path"]).read_text()
        self.assertEqual("before,after,count\nland,ocean,1\n", csv)

    def test_report_includes_all_linked_viewer_assets(self):
        self.write()
        document = Document((self.output / "report.html").read_text(encoding="utf-8"))
        self.assertIn("viewer/map-viewer-raster.js", document.links)
        for link in document.links:
            if link.startswith("viewer/"):
                self.assertTrue((self.output / link).is_file(), link)

    def test_viewer_chunks_preserve_exact_delta_values_and_escape_dictionary(self):
        attack = '</script><script src="https://invalid.test">'
        self.planes["oceanMask"]["dictionary"][0] = attack
        products = self.write()
        manifest = self.read(products["viewer"]["path"])
        self.assertEqual(str(self.output.resolve()), manifest["inspectBundle"]["path"])
        self.assertIn(
            ["terrainY", "terrainY delta (after − before)"], manifest["fieldLabels"]
        )
        tile = manifest["dataTiles"][0]
        script = (self.output / tile["path"]).read_text()
        self.assertNotIn("</script", script)
        decoder = json.JSONDecoder()
        _, offset = decoder.raw_decode(script[script.index("(") + 1 :])
        payload = json.loads(script[script.index("(") + 1 + offset :].lstrip(",")[:-3])
        self.assertEqual([-2, 0, 1, 5, 0], payload["fields"]["terrainY"]["values"])
        self.assertEqual(attack, payload["fields"]["oceanMask"]["dictionary"][0])
        self.assertNotIn(attack, (self.output / "report.html").read_text())
        self.assertLessEqual(tile["window"][2], 128)

    def test_extreme_int32_difference_does_not_overflow(self):
        self.planes["terrainY"]["values"][0] = (1 << 32) - 1
        self.write()
        raw = gzip.decompress((self.output / "planes/terrain-y.bin.gz").read_bytes())
        self.assertEqual((1 << 32) - 1, struct.unpack_from("<q", raw)[0])

    def test_empty_categorical_pairs_remain_unobserved(self):
        self.planes["oceanMask"]["dictionary"] = []
        self.planes["oceanMask"]["unchangedCodes"] = []
        self.validity["oceanMask"] = bytearray(5)
        products = self.write()
        self.assertEqual(
            0, products["layers"]["ocean-mask"]["coverage"]["validSamples"]
        )

    def test_rejects_invalid_grid_without_creating_products(self):
        self.grid["width"] = 6
        with self.assertRaisesRegex(ValueError, "grid differs"):
            self.write()
        self.assertEqual([], list(self.output.iterdir()))


if __name__ == "__main__":
    unittest.main()
