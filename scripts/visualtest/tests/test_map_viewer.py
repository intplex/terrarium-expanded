"""Offline viewer acceptance: verified cells, bounded packs and aligned images."""

import contextlib
import io
import json
import tempfile
import unittest
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

import visualtest.maps.map_viewer as map_viewer
import visualtest.previews.bundle as bundle
import visualtest.previews.controller as preview
import visualtest.tests.test_preview_render as preview_fixtures
import visualtest.tests.test_regional_render as regional_fixtures
import visualtest.tests.test_relief as relief_fixtures
from visualtest.maps.map_presentation import map_cards
from visualtest.maps.preview_layers import (
    render_layers,
    render_regional_layers,
)
from visualtest.maps.survey_png import _decode
from visualtest.tests.test_preview import effective_fixture, make_fixture


class Document(HTMLParser):
    """Collect real asset links and inline data without executing report scripts."""

    def __init__(self, text):
        super().__init__()
        self.links = []
        self.image_sources = []
        self.ids = set()
        self.inline_manifest = ""
        self.in_manifest = False
        self.feed(text)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        self.links.extend(
            attributes[key] for key in ("href", "src") if key in attributes
        )
        if tag in ("img", "image"):
            self.image_sources.extend(
                attributes[key] for key in ("href", "src") if key in attributes
            )
        self.ids.add(attributes.get("id"))
        self.in_manifest = attributes.get("id") == "terrain-viewer-manifest"

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_manifest = False

    def handle_data(self, data):
        if self.in_manifest:
            self.inline_manifest += data


class MapViewerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="viewer acceptance ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "offline rendered report"
        self.output.mkdir()

    def fixture(self):
        _, reference = make_fixture(self.root / "numeric source")
        tile = bundle.verify_tile(self.root / "numeric source", reference)
        return replace(tile, settings=effective_fixture())

    def relief_fixture(self):
        fixture = relief_fixtures.ReliefTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        return fixture

    def regional_fixture(self):
        fixture = regional_fixtures.RegionalRenderTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        return fixture

    def export(self, tiles, *, layers=None, bounds=None, grid=None, **options):
        # Relief-math fixtures omit producer statistics; populate the verified
        # receipt invariants before using those planes as viewer input.
        tiles = [
            replace(
                tile,
                receipt={
                    **tile.receipt,
                    "statistics": {
                        "plannedSamples": tile.planes["terrainY"].samples,
                        "validSamples": sum(
                            code == 1
                            for code in tile.planes["columnValid"].iter_values()
                        ),
                    },
                },
            )
            if "statistics" not in tile.receipt
            else tile
            for tile in tiles
        ]
        tile = tiles[0] if tiles else None
        bounds = (
            bounds
            or tile.receipt.get(
                "globalGrid", {"blockBounds": tile.receipt["blockBounds"]}
            )["blockBounds"]
        )
        grid = grid or tile.receipt.get("globalGrid", tile.receipt["grid"])
        if layers is None:
            rendered = render_regional_layers(
                tiles,
                self.output / "images",
                ("topography",),
                bounds,
                map_details="none",
            )
            layers = preview._layer_records(rendered, self.output)
        reference = map_viewer.write_viewer(
            self.output,
            "viewer-fixture",
            tiles,
            layers,
            bounds=bounds,
            grid=grid,
            **options,
        )
        path = self.output / reference["path"]
        self.assertEqual(bundle.digest(path), reference["sha256"])
        return bundle.read_json(path, max_bytes=16 * 1024 * 1024), reference

    def data(self, record):
        script = (self.output / record["path"]).read_text(encoding="utf-8")
        self.assertNotIn("</script", script.lower())
        start = script.index("(") + 1
        decoder = json.JSONDecoder()
        identifier, used = decoder.raw_decode(script[start:].lstrip())
        rest = script[start:].lstrip()[used:].lstrip()
        self.assertTrue(rest.startswith(","))
        payload, used = decoder.raw_decode(rest[1:].lstrip())
        self.assertEqual(");", rest[1:].lstrip()[used:].strip())
        self.assertEqual(record["id"], identifier)
        self.assertEqual(record["window"], payload["window"])
        return payload

    def cell(self, manifest, column, row):
        matches = [
            record
            for record in manifest["dataTiles"]
            if record["window"][0] <= column < sum(record["window"][::2])
            and record["window"][1] <= row < sum(record["window"][1::2])
        ]
        self.assertLessEqual(len(matches), 1, "A retained cell has one owner")
        if not matches:
            return None, None
        payload = self.data(matches[0])
        x0, z0, width, _ = payload["window"]
        return payload["fields"], (row - z0) * width + column - x0

    def raster_pixel(self, layer, column, row, level_number=0):
        level = next(
            value for value in layer["levels"] if value["level"] == level_number
        )
        size = level["tileSize"]
        path = level["template"].format(
            level=level_number, column=column // size, row=row // size
        )
        width, height, pixels = _decode((self.output / path).read_bytes())
        x, z = column % size, row % size
        self.assertLess(x, width)
        self.assertLess(z, height)
        offset = (z * width + x) * 4
        return pixels[offset : offset + 4]

    def test_numeric_packs_match_binary_values_and_all_validity_codes(self):
        tile = self.fixture()
        manifest, _ = self.export([tile])
        self.assertEqual(10, manifest["zoom"])
        self.assertEqual(tile.receipt["grid"]["width"], manifest["grid"]["width"])
        for name, plane in tile.planes.items():
            validity_name = plane.metadata.get("validity")
            if validity_name is None:
                continue
            values = list(plane.iter_values())
            validity = list(tile.planes[validity_name].iter_values())
            for index, (value, code) in enumerate(zip(values, validity)):
                fields, local = self.cell(manifest, index % 3, index // 3)
                self.assertEqual(code, fields[name]["validity"][local], name)
                self.assertEqual(
                    value if code == 1 else 0, fields[name]["values"][local], name
                )
        fields, index = self.cell(manifest, 1, 0)
        self.assertEqual(2, fields["mappedWaterSurfaceY"]["validity"][index])
        fields, index = self.cell(manifest, 2, 1)
        self.assertEqual(0, fields["terrainY"]["validity"][index])

    def test_negative_coordinates_and_clipped_last_cell_use_global_centres(self):
        fixture = self.relief_fixture()
        rectangle = relief_fixtures.bounds(-5, -3, 5, 4)
        tile = fixture.tile(rectangle, spacing=4, surface=lambda x, z: 2 * x - 3 * z)
        manifest, _ = self.export([tile])
        spacing = manifest["grid"]["blocksPerPixel"]
        recovered = []
        for row in range(manifest["grid"]["height"]):
            for column in range(manifest["grid"]["width"]):
                x = min(
                    rectangle["maxXExclusive"] - 1,
                    rectangle["minX"] + column * spacing + spacing // 2,
                )
                z = min(
                    rectangle["maxZExclusive"] - 1,
                    rectangle["minZ"] + row * spacing + spacing // 2,
                )
                recovered.append((x, z))
                fields, index = self.cell(manifest, column, row)
                self.assertEqual(
                    2 * x - 3 * z, fields["effectiveSolidTopY"]["values"][index]
                )
        self.assertEqual(list(tile.sample_coordinates()), recovered)
        self.assertEqual([(-3, -1), (1, -1), (4, -1)], recovered[:3])
        self.assertEqual((4, 3), recovered[-1])

    def test_mapped_water_values_distinguish_eligible_dry_and_unresolved(self):
        manifest, _ = self.export([self.fixture()])
        fields, index = self.cell(manifest, 2, 0)
        self.assertEqual(20, fields["displayedWaterSurfaceY"]["values"][index])
        self.assertEqual(11, fields["mappedDepth"]["values"][index])
        kinds = fields["mappedWaterType"]
        self.assertEqual("lake", kinds["dictionary"][kinds["values"][index]])
        self.assertEqual(1, kinds["validity"][index])
        fields, index = self.cell(manifest, 1, 0)
        self.assertEqual(2, fields["displayedWaterSurfaceY"]["validity"][index])
        kinds = fields["mappedWaterType"]
        self.assertEqual("dry", kinds["dictionary"][kinds["values"][index]])
        self.assertEqual(1, kinds["validity"][index])
        # This fixture retains an ocean candidate inconsistent with the verified
        # sea level. It cannot establish a dry observation in the common viewer.
        fields, index = self.cell(manifest, 0, 0)
        self.assertEqual(0, fields["mappedWaterType"]["validity"][index])
        fields, index = self.cell(manifest, 2, 1)
        self.assertEqual(0, fields["mappedWaterType"]["validity"][index])

    def test_native_tiles_keep_exact_edges_and_overviews_average_native_land_support(
        self,
    ):
        fixture = self.relief_fixture()
        tile = fixture.tile(
            relief_fixtures.bounds(-150, -1, 150, 1),
            surface=lambda x, z: x + z,
        )
        manifest, _ = self.export([tile])
        layer = manifest["layers"][0]
        width, height, pixels = _decode((self.output / layer["image"]).read_bytes())
        self.assertEqual((300, 2), (width, height))
        for x, z in ((0, 0), (255, 0), (256, 0), (299, 1)):
            with self.subTest(column=x, row=z):
                index = (z * width + x) * 4
                self.assertEqual(
                    pixels[index : index + 4], self.raster_pixel(layer, x, z)
                )
        for level in layer["levels"]:
            factor = 2 ** level["level"]
            self.assertEqual((width + factor - 1) // factor, level["width"])
            self.assertEqual((height + factor - 1) // factor, level["height"])
            x, z = level["width"] - 1, level["height"] - 1
            sources = [
                (v * width + u) * 4
                for v in range(z * factor, min(height, (z + 1) * factor))
                for u in range(x * factor, min(width, (x + 1) * factor))
            ]
            expected = bytes(
                (sum(pixels[offset + channel] for offset in sources) * 2 + len(sources))
                // (2 * len(sources))
                for channel in range(4)
            )
            self.assertEqual(
                expected,
                self.raster_pixel(layer, x, z, level["level"]),
            )

    def test_semantic_pyramid_reaches_one_pixel_without_shrinking_static_overview(self):
        fixture = self.relief_fixture()
        tile = fixture.tile(relief_fixtures.bounds(-150, -1, 150, 1))
        rendered = render_regional_layers(
            [tile],
            self.output / "images",
            ("topography",),
            tile.receipt["blockBounds"],
            map_details="none",
        )
        layers = preview._layer_records(rendered, self.output)
        manifest, _ = self.export([tile], layers=layers)
        self.assertEqual(
            (1, 1),
            (
                manifest["layers"][0]["levels"][-1]["width"],
                manifest["layers"][0]["levels"][-1]["height"],
            ),
        )
        width, height, _ = _decode(
            (self.output / layers["topography"]["overview"]).read_bytes()
        )
        self.assertEqual((150, 1), (width, height))
        self.assertIn("averaged", map_cards(layers))

    def test_static_minimum_spacing_does_not_thin_native_images_or_numeric_grid(self):
        tile = self.fixture()
        rendered = render_layers(
            tile, self.output / "images", ("topography",), map_details="none"
        )
        layers = preview._layer_records(rendered, self.output)
        native = rendered["topography"].image.read_bytes()
        manifest, _ = self.export([tile], layers=layers, overview_minimum_spacing=64)
        width, height, _ = _decode(
            (self.output / layers["topography"]["overview"]).read_bytes()
        )
        self.assertEqual((1, 1), (width, height))
        self.assertEqual(tile.receipt["grid"], manifest["grid"])
        self.assertEqual(native, rendered["topography"].image.read_bytes())
        self.assertEqual(
            tile.receipt["grid"]["width"], manifest["layers"][0]["levels"][0]["width"]
        )

    def test_water_majority_uses_numeric_model_classes_and_preserves_native_samples(
        self,
    ):
        from unittest.mock import patch

        from visualtest.maps.water_policy import TYPE_COLORS

        fixture = self.relief_fixture()
        tile = fixture.tile(relief_fixtures.bounds(0, 0, 2, 2))
        fixture.replace_plane(tile, "oceanMask", [1, 0, 0, 0])
        fixture.replace_plane(tile, "mappedWaterSurfaceY", [62, 123, 123, 123])
        fixture.replace_plane(tile, "mappedWaterSurfaceYValid", [1, 2, 2, 2])
        rendered = render_regional_layers(
            [tile],
            self.output / "images",
            ("topography", "water"),
            tile.receipt["blockBounds"],
            map_details="none",
            uncertainty_overlay=False,
        )
        with patch.object(map_viewer, "_fields", wraps=map_viewer._fields) as fields:
            manifest, _ = self.export(
                [tile], layers=preview._layer_records(rendered, self.output)
            )
        self.assertEqual(1, fields.call_count)
        water = next(layer for layer in manifest["layers"] if layer["id"] == "water")
        self.assertEqual(
            bytes(TYPE_COLORS["ocean"]) + b"\xff", self.raster_pixel(water, 0, 0)
        )
        self.assertEqual(
            bytes(TYPE_COLORS["dry"]) + b"\xff", self.raster_pixel(water, 0, 0, 1)
        )
        fields, index = self.cell(manifest, 0, 0)
        self.assertEqual(1, fields["mappedWaterType"]["values"][index])
        self.assertEqual(1, fields["mappedWaterType"]["validity"][index])

    def test_viewer_assets_keep_utf8_navigation_labels(self):
        self.export([self.fixture()])
        script = (self.output / "viewer/map-viewer.js").read_text(encoding="utf-8")
        self.assertIn("N ↑", script)
        self.assertIn("scroll or use + / − to zoom", script)
        self.assertIn(" · Earth zoom", script)

    def test_numeric_chunks_have_fixed_bounds_and_no_duplicate_cells(self):
        fixture = self.relief_fixture()
        tile = fixture.tile(relief_fixtures.bounds(-150, -70, 150, 70))
        manifest, _ = self.export([tile])
        self.assertGreater(len(manifest["dataTiles"]), 1)
        seen = set()
        for record in manifest["dataTiles"]:
            x0, z0, width, height = record["window"]
            self.assertLessEqual(width, 128)
            self.assertLessEqual(height, 128)
            self.assertLessEqual(
                (self.output / record["path"]).stat().st_size, 4 * 1024 * 1024
            )
            payload = self.data(record)
            for field in payload["fields"].values():
                self.assertEqual(width * height, len(field["values"]))
                self.assertEqual(width * height, len(field["validity"]))
            cells = {
                (x, z) for z in range(z0, z0 + height) for x in range(x0, x0 + width)
            }
            self.assertFalse(seen & cells)
            seen.update(cells)
        self.assertEqual(300 * 140, len(seen))
        self.assertLessEqual(manifest["limits"]["dataCacheEntries"], 8)
        self.assertLessEqual(manifest["limits"]["imageCacheEntries"], 64)

    def test_partial_regional_ownership_retains_holes_at_tile_boundary(self):
        fixture = self.regional_fixture()
        tiles = [
            fixture.tile(f"tile-{i}", owner, 4)
            for i, owner in enumerate(fixture.owners[:2])
        ]
        grid = tiles[0].receipt["globalGrid"]
        manifest, _ = self.export(tiles, bounds=fixture.bounds, grid=grid)
        seen = set()
        for tile in tiles:
            window = tile.receipt["sampleWindow"]
            width = tile.receipt["grid"]["width"]
            for index, height in enumerate(tile.planes["terrainY"].iter_values()):
                column = window["minColumn"] + index % width
                row = window["minRow"] + index // width
                fields, local = self.cell(manifest, column, row)
                self.assertEqual(height, fields["terrainY"]["values"][local])
                seen.add((column, row))
        self.assertEqual(sum(t.planes["terrainY"].samples for t in tiles), len(seen))
        self.assertEqual((None, None), self.cell(manifest, 0, grid["height"] - 1))
        self.assertEqual(
            b"\0\0\0\0", self.raster_pixel(manifest["layers"][0], 0, grid["height"] - 1)
        )

    def test_missing_coverage_is_transparent_while_valid_ocean_is_visible(self):
        tile = self.fixture()
        manifest, _ = self.export([tile])
        layer = manifest["layers"][0]
        self.assertEqual(255, self.raster_pixel(layer, 0, 0)[3])
        self.assertEqual(0, self.raster_pixel(layer, 2, 1)[3])

    def test_empty_region_has_no_fabricated_numeric_or_raster_tiles(self):
        rectangle = relief_fixtures.bounds(-5, -3, 5, 4)
        grid = dict(width=3, height=2, blocksPerPixel=4)
        manifest, reference = self.export([], layers={}, bounds=rectangle, grid=grid)
        self.assertEqual([], manifest["dataTiles"])
        self.assertEqual([], manifest["layers"])
        self.assertEqual(0, manifest["coverage"]["validSamples"])
        self.assertEqual(6, manifest["coverage"]["plannedSamples"])
        markup = map_viewer.viewer_markup(self.output, reference)
        self.assertIn("terrain-viewer", markup)

    def test_legends_and_machine_metadata_match_native_layer_products(self):
        tile = self.fixture()
        native = render_layers(
            tile,
            self.output / "images",
            ("height", "water", "quality"),
            map_details="none",
        )
        layers = preview._layer_records(native, self.output)
        manifest, _ = self.export([tile], layers=layers)
        self.assertEqual(list(layers), [layer["id"] for layer in manifest["layers"]])
        for layer in manifest["layers"]:
            self.assertEqual(layers[layer["id"]]["legend"], layer["legend"])
            self.assertEqual(layers[layer["id"]]["coverage"], layer["coverage"])
            self.assertTrue((self.output / unquote(layer["metadata"])).is_file())

    def test_embedded_manifest_escapes_labels_and_loads_only_packaged_assets(self):
        label = '</script><script src="https://invalid.test/remote.js">&\u2028\u2029'
        tile = self.fixture()
        manifest, reference = self.export([tile], title=label)
        markup = map_viewer.viewer_markup(self.output, reference)
        self.assertNotIn(label, markup)
        document = Document(markup)
        self.assertEqual(manifest, json.loads(document.inline_manifest))
        self.assertIn("terrain-viewer", document.ids)
        self.assertTrue(document.links)
        for link in document.links:
            self.assertFalse(urlparse(link).scheme, link)
            self.assertFalse(link.startswith("//"), link)
            self.assertTrue((self.output / unquote(link)).is_file(), link)

    def test_inspect_command_uses_explicit_numeric_parent_and_remains_offline(self):
        numeric_root = self.root / "numeric parent with ' apostrophe"
        numeric_root.mkdir()
        preview_fixtures.write_json(
            numeric_root / "plan.json", {"kind": "preview-plan"}
        )
        manifest, _ = self.export([self.fixture()], evidence_root=numeric_root)
        self.assertEqual(
            {"path": str(numeric_root.resolve())}, manifest["inspectBundle"]
        )

    def test_inspect_command_is_absent_without_explicit_parent(self):
        manifest, _ = self.export([self.fixture()])
        self.assertNotIn("inspectBundle", manifest)

    def test_export_rejects_changed_numeric_plane(self):
        tile = self.fixture()
        path = tile.planes["terrainY"].path
        content = path.read_bytes()
        path.write_bytes(content[:-2])
        with self.assertRaises(ValueError):
            self.export([tile], layers={})

    def test_viewer_refuses_duplicate_owners_and_incompatible_projection(self):
        tile = self.fixture()
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.export([tile, tile], layers={})
        changed = replace(tile, settings={**tile.settings, "zoom": 11})
        with self.assertRaisesRegex(ValueError, "incompatible Earth projections"):
            self.export([tile, changed], layers={})

    def test_viewer_refuses_misaligned_grid_dimensions(self):
        tile = self.fixture()
        grid = {**tile.receipt["grid"], "width": 4}
        with self.assertRaisesRegex(ValueError, "grid differs from bounds"):
            self.export([tile], layers={}, grid=grid)

    def test_static_fallback_displays_bounded_images_and_links_encoded_native_files(
        self,
    ):
        layer = {
            "image": "images/path # space.png",
            "overview": "viewer/overview #.png",
            "overviewOverlay": "viewer/overlay #.png",
            "legend": {
                "title": "Safe <map>",
                "data": "path # legend.json",
                "uncertaintyOverlay": {"image": "native # overlay.png"},
            },
            "coverage": {"plannedSamples": 6, "validSamples": 5},
        }
        for options in (
            {},
            {"grid": {"width": 3, "height": 2}, "window": [0, 0, 3, 2]},
        ):
            with self.subTest(options=options):
                contents = map_cards({"example": layer}, **options)
                document = Document(contents)
                self.assertEqual(
                    ["viewer/overview%20%23.png", "viewer/overlay%20%23.png"],
                    document.image_sources,
                )
                self.assertIn("images/path%20%23%20space.png", document.links)
                self.assertIn("images/path%20%23%20legend.json", document.links)
                self.assertNotIn("Safe <map>", contents)
                if options:
                    self.assertIn('preserveAspectRatio="none"', contents)

    def test_static_legends_use_each_renderers_actual_palette(self):
        tile = self.fixture()
        layers = preview._layer_records(
            render_layers(
                tile,
                self.output / "images",
                ("height", "coastline"),
                map_details="none",
            ),
            self.output,
        )
        height = map_cards({"height": layers["height"]})
        self.assertIn("background:#000000", height)
        self.assertIn("background:#ffffff", height)
        self.assertNotIn("background:#176ca6", height)
        coast = map_cards({"coastline": layers["coastline"]})
        self.assertIn("background:#e3d7bc", coast)
        self.assertIn("background:#2477ac", coast)
        self.assertNotIn("background:#d9caac", coast)

    def test_single_tile_offline_render_pins_parent_and_keeps_static_links(self):
        fixture = preview_fixtures.PreviewRenderCliTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.produce(layers="all")
        before = fixture.tree_hashes(fixture.source)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                preview.execute_render(
                    fixture.source,
                    self.output / "report with spaces",
                    "all",
                    map_details="none",
                ),
            )
        output = self.output / "report with spaces"
        result = bundle.read_json(output / "render.json")
        self.assertIn("viewer", result)
        self.assertFalse(result["worldCreated"])
        self.assertEqual(
            bundle.digest(fixture.source / "preview.json"),
            result["parent"]["indexSha256"],
        )
        self.assertEqual(before, fixture.tree_hashes(fixture.source))
        document = Document((output / "report.html").read_text(encoding="utf-8"))
        self.assertIn("terrain-viewer", document.ids)
        self.assertEqual(
            "preview-map-viewer", json.loads(document.inline_manifest)["kind"]
        )
        self.assertIn("images/topography.png", document.links)
        self.assertIn("images/biomes.json", document.links)
        for link in document.links:
            self.assertFalse(urlparse(link).scheme, link)
            self.assertTrue((output / unquote(link)).is_file(), link)

    def test_partial_regional_offline_render_preserves_coverage_and_data_owners(self):
        fixture = self.regional_fixture()
        index = fixture.partial_region()
        output = self.output / "partial regional report"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                regional_fixtures.regional.execute_regional_render(
                    fixture.root, output, "biomes", map_details="none"
                ),
            )
        result = bundle.read_json(output / "render.json")
        manifest = bundle.read_json(output / result["viewer"]["path"])
        self.assertEqual(index["coverage"], result["coverage"])
        self.assertEqual(index["coverage"], manifest["coverage"])
        self.assertEqual(
            index["coverage"]["completedSamples"],
            sum(r["window"][2] * r["window"][3] for r in manifest["dataTiles"]),
        )


if __name__ == "__main__":
    unittest.main()
