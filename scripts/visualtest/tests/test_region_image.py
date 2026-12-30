"""Block-accurate offline image exports over verified preview evidence."""

import contextlib
import io
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np

from visualtest.commands.entrypoint import main
from visualtest.maps.map_viewer import _read_rgba
from visualtest.maps.region_image import export_images
from visualtest.maps.water_policy import TYPE_COLORS
from visualtest.previews.bundle import digest, read_json
from visualtest.tests import test_preview_compare as comparison
from visualtest.tests.check_map_viewer_browser import ManifestParser
from visualtest.tests.support.regional import RegionalCase, bounds
from visualtest.tests.test_inspect_cli import retained_preview


def pixels(path, width, height):
    return np.frombuffer(_read_rgba(Path(path), width, height), dtype=np.uint8).reshape(
        height, width, 4
    )


class RegionImageTests(RegionalCase):
    def test_native_and_magnified_crops_match_viewer_across_seams(self):
        names = ("topography", "water", "slope", "hillshade", "quality")
        self.plan(tile_blocks=16, layers=",".join(names))
        self.assertEqual(0, self.execute(max_tiles=20))
        frozen = digest(self.output / "preview.json")
        with (
            patch("visualtest.runtime.process.gradle") as launch,
            contextlib.redirect_stdout(io.StringIO()) as stream,
        ):
            code = main(
                [
                    "image",
                    str(self.output),
                    "--block-bounds",
                    "-8",
                    "-16",
                    "19",
                    "21",
                    "--layers",
                    ",".join(names),
                    "--scale",
                    "3",
                    "--output",
                    str(self.root / "new images"),
                ]
            )
        self.assertEqual(0, code)
        launch.assert_not_called()
        result = json.loads(stream.getvalue())
        self.assertEqual(frozen, digest(self.output / "preview.json"))
        self.assertEqual(frozen, result["parent"]["indexSha256"])
        self.assertEqual(bounds(-8, -11, 19, 21), result["blockBounds"])
        self.assertEqual(bounds(-8, -16, 19, 21), result["requestedBlockBounds"])
        self.assertEqual((81, 96), (result["width"], result["height"]))
        self.assertEqual(27 * 32, result["coverage"]["validColumns"])
        document = read_json(Path(result["manifest"]))
        report = Path(result["report"])
        self.assertEqual(document["report"], report.name)
        viewer = json.loads(ManifestParser(report.read_text("utf-8")).text)
        self.assertTrue(viewer["imageOnly"])
        self.assertEqual([], viewer["dataTiles"])
        self.assertEqual(document["blockBounds"], viewer["blockBounds"])
        self.assertEqual(dict(width=27, height=32, blocksPerPixel=1), viewer["grid"])
        self.assertEqual(list(names), [item["id"] for item in viewer["layers"]])
        for layer in viewer["layers"]:
            level = layer["levels"][0]
            self.assertEqual(3, level["pixelScale"])
            self.assertEqual(layer["image"], level["template"])
            self.assertTrue((report.parent / level["template"]).is_file())
        for name in names:
            path = self.output / f"tiled/images/{name}/level-0/0-0.png"
            expected = pixels(path, 48, 48)[:32, 9:36].repeat(3, 0).repeat(3, 1)
            actual = Path(result["images"][name])
            self.assertEqual(digest(actual), document["layers"][name]["sha256"])
            np.testing.assert_array_equal(
                expected, pixels(actual, 81, 96), err_msg=name
            )
        self.assertEqual([], list((self.root / "new images").rglob("*.js")))

    def test_cropped_aggregation_uses_native_colors_and_clips_edge_cells(self):
        self.plan(tile_blocks=16, layers="none")
        self.assertEqual(0, self.execute(max_tiles=20))
        region = (-11, -6, 20, 27)
        native = export_images(self.output, self.root / "native", block_bounds=region)
        smaller = export_images(
            self.output, self.root / "small", block_bounds=region, minimum_spacing=8
        )
        full = pixels(native["images"]["topography"], 31, 33)
        small = pixels(smaller["images"]["topography"], 4, 5)
        viewer = json.loads(
            ManifestParser(Path(smaller["report"]).read_text("utf-8")).text
        )
        self.assertEqual(dict(width=4, height=5, blocksPerPixel=8), viewer["grid"])
        self.assertEqual(31 * 33, viewer["coverage"]["plannedSamples"])
        for z in range(5):
            for x in range(4):
                cell = full[z * 8 : z * 8 + 8, x * 8 : x * 8 + 8]
                np.testing.assert_array_equal(
                    np.floor(cell.mean(axis=(0, 1)) + 0.5), small[z, x]
                )

    def test_partial_plan_keeps_holes_and_ineligible_derivatives(self):
        self.plan(block_bounds=bounds(-16, 0, 16, 16), tile_blocks=16, layers="none")
        self.assertEqual(0, self.execute(max_tiles=1))
        result = export_images(
            self.output,
            self.root / "partial",
            "height,quality,slope",
            block_bounds=(-2, 5, 2, 6),
        )
        self.assertEqual("partial", result["parent"]["status"])
        self.assertEqual(2, result["coverage"]["unfinishedColumns"])
        self.assertEqual(2, result["coverage"]["validColumns"])
        for name in ("height", "quality", "slope"):
            expected = [255, 0, 0, 0] if name == "slope" else [255, 255, 0, 0]
            self.assertEqual(
                expected, pixels(result["images"][name], 4, 1)[0, :, 3].tolist()
            )
        with self.assertRaisesRegex(ValueError, "No completed"):
            export_images(self.output, self.root / "empty", block_bounds=(0, 5, 3, 6))

    def test_projection_and_numeric_verification_are_local_to_the_window(self):
        self.plan(block_bounds=bounds(-16, -16, 48, 16), tile_blocks=16, layers="none")
        self.assertEqual(0, self.execute(max_tiles=20))
        index = read_json(self.output / "preview.json")
        far = (self.output / index["tiles"][-1]["request"]["path"]).parent
        plane = next(far.rglob("terrainY.bin.gz"))
        plane.write_bytes(b"bad")
        result = export_images(
            self.output,
            self.root / "near",
            geographic_bounds=(-0.001, -0.001, 0.001, 0.001),
        )
        self.assertEqual(bounds(-1, -1, 1, 1), result["blockBounds"])
        with self.assertRaisesRegex(ValueError, "digest|SHA-256|hash"):
            export_images(self.output, self.root / "far", block_bounds=(34, 5, 36, 7))
        self.assertFalse((self.root / "far").exists())

    def test_single_scene_majority_water_tie_and_reversed_biome_dictionary(self):
        fixture = comparison.PreviewCompareTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        source = fixture.produce("single", comparison.BEFORE, reverse_dictionary=True)
        result = export_images(
            source,
            self.root / "single",
            "all",
            block_bounds=(-2, -1, 3, 0),
            minimum_spacing=2,
        )
        self.assertEqual("9007199254740993", result["seed"])
        self.assertEqual(
            [list(TYPE_COLORS["dry"]) + [255]] * 3,
            pixels(result["images"]["water"], 3, 1)[0].tolist(),
        )
        manifest = read_json(Path(result["manifest"]))
        self.assertEqual(
            5,
            sum(
                s["samples"] for s in manifest["layers"]["biomes"]["legend"]["swatches"]
            ),
        )
        cropped = export_images(
            source,
            self.root / "lake",
            "water",
            block_bounds=(-1, -1, 1, 0),
            minimum_spacing=2,
        )
        self.assertEqual(
            list(TYPE_COLORS["ocean"]) + [255],
            pixels(cropped["images"]["water"], 1, 1)[0, 0].tolist(),
        )

    def test_preserves_parent_and_fails_closed_for_invalid_requests(self):
        self.plan(layers="none", block_bounds=bounds(0, 0, 80, 80))
        self.assertEqual(0, self.execute())
        out = self.root / "unpublished"
        for options in (
            dict(layers="biomes"),
            dict(layers="none"),
            dict(scale=17),
            dict(scale=16),
            dict(block_bounds=(0, 0, 0, 1)),
            dict(block_bounds=(-5, 3, -2, 7)),
            dict(geographic_bounds=(177, -5, -175, 5)),
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                export_images(self.output, out, **options)
        self.assertFalse(out.exists())
        with self.assertRaisesRegex(ValueError, "separate"):
            export_images(self.output, self.output / "new")
        with self.assertRaisesRegex(ValueError, "coarse"):
            export_images(retained_preview(self.root), out)
        out.mkdir()
        with self.assertRaises(FileExistsError):
            export_images(self.output, out)

    def test_relief_alone_reads_the_neighboring_tile_and_pins_its_receipt(self):
        self.plan(block_bounds=bounds(-16, 0, 16, 16), tile_blocks=16, layers="none")
        self.assertEqual(0, self.execute(max_tiles=2))
        region = (-1, 2, 0, 7)
        relief = export_images(
            self.output, self.root / "seam", "slope", block_bounds=region
        )
        self.assertEqual(5, relief["coverage"]["validColumns"])
        self.assertEqual(2, len(read_json(Path(relief["manifest"]))["tileReceipts"]))
        self.assertTrue(pixels(relief["images"]["slope"], 1, 5)[..., 3].all())
        index = read_json(self.output / "preview.json")
        east = (self.output / index["tiles"][-1]["request"]["path"]).parent
        next(east.rglob("effectiveSolidTopY.bin.gz")).write_bytes(b"bad")
        height = export_images(
            self.output, self.root / "height", "height", block_bounds=region
        )
        self.assertEqual(1, len(read_json(Path(height["manifest"]))["tileReceipts"]))
        with self.assertRaisesRegex(ValueError, "digest|SHA-256|hash"):
            export_images(
                self.output, self.root / "failed", "slope", block_bounds=region
            )

    def test_parent_changes_prevent_publishing_a_manifest(self):
        self.plan(layers="none")
        self.assertEqual(0, self.execute())
        out = self.root / "changed"
        from visualtest.maps.raster_png import write_new

        def changed(*args):
            write_new(*args)
            with (self.output / "preview.json").open("ab") as stream:
                stream.write(b" ")

        with patch("visualtest.maps.region_image.write_new", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "Parent index changed"):
                export_images(self.output, out)
        self.assertFalse((out / "image.json").exists())
