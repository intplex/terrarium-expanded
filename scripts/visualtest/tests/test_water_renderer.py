"""Water-map acceptance against retained numeric fields and real aligned PNGs."""

import gzip
import json
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
from preview_bundle import TYPES, VerifiedPlane, digest  # noqa: E402
from relief import height_color, water_color  # noqa: E402
from survey_png import _decode  # noqa: E402
import test_relief  # noqa: E402
from water_renderer import TYPE_COLORS, WaterRenderer  # noqa: E402
from water_report import water_html  # noqa: E402

bounds = test_relief.bounds


class WaterRendererTests(unittest.TestCase):
    # Reuse the tested lossless fixture writer, without inheriting its tests.
    setUp = test_relief.ReliefTests.setUp
    tile = test_relief.ReliefTests.tile

    def plane(self, tile, name, values):
        primitive = "int32" if name.endswith("Y") else "uint8"
        size, packing = TYPES[primitive]
        path = next(iter(tile.planes.values())).path.parent / (name + ".bin.gz")
        path.write_bytes(
            gzip.compress(
                b"".join(struct.pack(packing, value) for value in values), mtime=0
            )
        )
        metadata = {
            "type": primitive,
            "shape": [tile.receipt["grid"]["height"], tile.receipt["grid"]["width"]],
            "decodedLength": size * len(values),
            "sha256": digest(path),
        }
        if not name.endswith("Valid"):
            metadata["validity"] = (
                name + "Valid"
                if name in ("inlandWaterY", "mappedWaterSurfaceY")
                else "columnValid"
            )
        tile.planes[name] = VerifiedPlane(path, metadata, len(values))

    def water_tile(self, columns, sea=63, spacing=1):
        tile = self.tile(
            bounds(-5, -3, -5 + len(columns) * spacing, -2),
            spacing,
            surface=lambda x, z: columns[(x + 5) // spacing].get("bed", 40),
        )
        tile.settings["sea_level"] = sea
        defaults = {
            "oceanMask": 0,
            "inlandWaterInterior": 0,
            "waterBodyKind": 0,
            "inlandWaterEnabled": 1,
            "waterDataComplete": 1,
            "sourceWaterDataAvailable": 1,
            "sourceWaterPixelKnown": 1,
            "inlandWaterY": None,
            "mappedWaterSurfaceY": None,
        }
        for name, default in defaults.items():
            values = [column.get(name, default) for column in columns]
            self.plane(
                tile,
                name,
                [value if value is not None else 123456789 for value in values],
            )
            if name.endswith("Y"):
                self.plane(
                    tile,
                    name + "Valid",
                    [
                        column.get(name + "Valid", 2 if value is None else 1)
                        for column, value in zip(columns, values)
                    ],
                )
        return tile

    def render(self, tile, layer="water", suffix=""):
        directory = self.root / (layer + suffix)
        result = WaterRenderer(layer).render(tile, directory)
        document = json.loads((directory / (layer + ".json")).read_text())
        width, height, pixels = _decode(result.image.read_bytes())
        self.assertEqual(
            (tile.receipt["grid"]["width"], tile.receipt["grid"]["height"]),
            (width, height),
        )
        coverage = document["coverage"]
        self.assertEqual(
            coverage["plannedSamples"],
            sum(
                coverage[name]
                for name in ("validSamples", "unobservedSamples", "inapplicableSamples")
            ),
        )
        return result, document, pixels

    def test_sea_threshold_and_nondefault_sea_use_accepted_mask(self):
        for sea in (63, 81):
            tile = self.water_tile(
                [
                    {"bed": sea - 1, "oceanMask": 1},
                    {"bed": sea - 2, "oceanMask": 1, "mappedWaterSurfaceY": sea - 1},
                    {"bed": 0},  # A low dry depression cannot imply ocean.
                    {"bed": 20, "oceanMask": 1, "mappedWaterSurfaceY": sea - 1},
                ],
                sea=sea,
            )
            _, doc, pixels = self.render(tile, suffix=str(sea))
            self.assertEqual(
                ["dry", "ocean", "dry", "ocean"], doc["values"]["waterType"]
            )
            self.assertEqual(
                [None, sea - 1, None, sea - 1], doc["values"]["eligibleWaterSurfaceY"]
            )
            self.assertEqual(
                1, doc["coverage"]["oceanClassifiedWithoutEligibleWaterBandSamples"]
            )
            self.assertEqual(
                {"dry": 2, "ocean": 2, "LAKE": 0, "RIVER": 0, "unresolved": 0},
                doc["coverage"]["waterTypeSampleCounts"],
            )
            self.assertEqual(bytes(TYPE_COLORS["ocean"]) + b"\xff", pixels[4:8])
            _, bathy, _ = self.render(tile, "bathymetry", str(sea))
            self.assertEqual(
                [None, 1, None, sea - 21], bathy["values"]["oceanDepthBlocks"]
            )

    def test_inland_kind_resolved_head_support_and_overlap_stay_separate(self):
        tile = self.water_tile(
            [
                {
                    "inlandWaterInterior": 1
                },  # Could be suppressed; no reason is recorded.
                {"waterBodyKind": 1, "inlandWaterY": 75, "mappedWaterSurfaceY": 75},
                {"waterBodyKind": 2, "inlandWaterY": 60, "mappedWaterSurfaceY": 60},
                {"sourceWaterPixelKnown": 0},
                {
                    "oceanMask": 1,
                    "inlandWaterInterior": 1,
                    "waterBodyKind": 1,
                    "inlandWaterY": 75,
                    "mappedWaterSurfaceY": 75,
                },
                {
                    "bed": 75,
                    "waterBodyKind": 1,
                    "inlandWaterY": 75,
                    "mappedWaterSurfaceY": 75,
                },
                {
                    "inlandWaterEnabled": 0,
                    "waterDataComplete": 0,
                    "sourceWaterDataAvailable": 0,
                    "sourceWaterPixelKnown": 0,
                },
            ]
        )
        _, doc, _ = self.render(tile)
        self.assertEqual(
            ["dry", "LAKE", "RIVER", "unresolved", "LAKE", "dry", "dry"],
            doc["values"]["waterType"],
        )
        self.assertEqual(1, doc["coverage"]["sourceWaterPixelUnknownSamples"])
        self.assertEqual(1, doc["coverage"]["interiorWithoutResolvedInlandHeadSamples"])
        self.assertEqual(1, doc["coverage"]["inlandHeadWithoutEligibleBandSamples"])
        self.assertEqual(1, doc["coverage"]["inlandWaterDisabledSamples"])
        self.assertEqual(1, doc["coverage"]["oceanAndInlandInteriorSamples"])
        self.assertEqual(1, doc["coverage"]["uncertainSamples"])
        _, bathy, pixels = self.render(tile, "bathymetry")
        self.assertEqual(
            [None, None, None, None, 22, None, None],
            bathy["values"]["oceanDepthBlocks"],
        )
        self.assertEqual(62, bathy["values"]["eligibleOceanSurfaceY"][4])
        self.assertEqual(75, bathy["values"]["eligibleWaterSurfaceY"][4])
        self.assertEqual(bytes(water_color(22)) + b"\xff", pixels[16:20])

    def test_invalid_candidates_record_exact_status_and_do_not_fabricate_water(self):
        tile = self.water_tile(
            [
                {"oceanMask": 1, "mappedWaterSurfaceY": 61},
                {"oceanMask": 1},
                {
                    "oceanMask": 1,
                    "waterBodyKind": 1,
                    "inlandWaterY": 320,
                    "mappedWaterSurfaceY": 320,
                },
                {"waterBodyKind": 1, "inlandWaterY": 320, "mappedWaterSurfaceY": 320},
            ]
        )
        _, doc, _ = self.render(tile)
        self.assertEqual(
            [
                "inconsistent-candidate",
                "missing-candidate",
                "out-of-build-range",
                "out-of-build-range",
            ],
            doc["values"]["waterDecisionStatus"],
        )
        self.assertEqual([None] * 4, doc["values"]["eligibleWaterSurfaceY"])
        self.assertEqual(
            ["unresolved", "unresolved", "dry", "dry"], doc["values"]["waterType"]
        )
        self.assertEqual(2, doc["coverage"]["outOfBuildRangeWaterHeadSamples"])
        _, bathy, _ = self.render(tile, "bathymetry")
        self.assertEqual([22, 22, 22, None], bathy["values"]["oceanDepthBlocks"])

    def test_layer_specific_missing_dependencies_partition_coverage(self):
        tile = self.water_tile(
            [
                {"oceanMask": 1, "mappedWaterSurfaceYValid": 0},
                {"waterBodyKind": 1, "inlandWaterYValid": 0, "mappedWaterSurfaceY": 75},
                {},
            ]
        )
        _, bathy, _ = self.render(tile, "bathymetry")
        self.assertEqual(
            (1, 0, 2),
            tuple(
                bathy["coverage"][name]
                for name in ("validSamples", "unobservedSamples", "inapplicableSamples")
            ),
        )
        _, head, _ = self.render(tile, "water-height")
        self.assertEqual(
            (0, 2, 1),
            tuple(
                head["coverage"][name]
                for name in ("validSamples", "unobservedSamples", "inapplicableSamples")
            ),
        )

    def test_missing_source_support_retains_mask_and_visible_uncertainty(self):
        tile = self.water_tile([{}, {"oceanMask": 1, "mappedWaterSurfaceY": 62}])
        del tile.planes["sourceWaterDataAvailable"]
        del tile.planes["sourceWaterPixelKnown"]
        result, doc, _ = self.render(tile, "coastline")
        self.assertEqual([0, 1], doc["values"]["oceanMask"])
        self.assertEqual(2, result.coverage["uncertainSamples"])
        _, _, overlay = _decode(
            result.image.with_name("coastline-uncertainty.png").read_bytes()
        )
        self.assertEqual(bytes.fromhex("d946b8a0") * 2, overlay)
        page = result.image.with_suffix(".html").read_text(encoding="utf-8")
        self.assertIn('id="show-uncertainty" checked', page)
        self.assertIn("between the two sample coordinates", page)
        self.assertIn("RIVER includes unresolved or oversized", page)

    def test_seam_boundaries_match_one_tile_and_never_outline_missing_or_frame(self):
        spacing = 4
        tiles = [
            self.water_tile(
                [{}, {"oceanMask": 1, "mappedWaterSurfaceY": 62}], spacing=spacing
            )
        ]
        one = tiles[0]
        left = self.water_tile([{}], spacing=spacing)
        right = self.water_tile(
            [{"oceanMask": 1, "mappedWaterSurfaceY": 62}], spacing=spacing
        )
        right.receipt["blockBounds"] = bounds(-1, -3, 3, -2)
        right.receipt["grid"]["anchorX"] = -1
        renderer = WaterRenderer("coastline")
        a = renderer.render(one, self.root / "one")
        b = renderer.render_tiles([left, right], self.root / "seam")
        self.assertEqual(a.image.read_bytes(), b.image.read_bytes())
        self.assertEqual(a.coverage, b.coverage)
        doc = json.loads((b.image.with_suffix(".json")).read_text())
        self.assertEqual([1, None], doc["values"]["coastlineEastEdge"])
        self.assertEqual([None, None], doc["values"]["coastlineSouthEdge"])
        self.assertEqual([-3, 1], doc["xCoordinates"])
        region = bounds(-5, -3, 7, -2)
        gap = renderer.render_tiles([left], self.root / "gap", region)
        doc = json.loads(gap.image.with_suffix(".json").read_text())
        self.assertEqual([None] * 3, doc["values"]["coastlineEastEdge"])
        self.assertEqual(0, gap.coverage["coastlineEdgePairs"])
        self.assertEqual(2, gap.coverage["oceanClassificationMissingSamples"])

    def test_fixed_head_scale_raw_alignment_and_one_value_legend(self):
        tile = self.water_tile(
            [{"waterBodyKind": 1, "inlandWaterY": 75, "mappedWaterSurfaceY": 75}]
        )
        _, doc, pixels = self.render(tile, "water-height")
        self.assertEqual(bytes(height_color(75, -64, 320)) + b"\xff", pixels)
        self.assertEqual(
            (-64, 319),
            (
                doc["legend"]["heightScale"]["minY"],
                doc["legend"]["heightScale"]["maxY"],
            ),
        )
        tile.settings.update(min_y=75, height=1)
        # The changed range makes the bed ineligible, but scale still has one stop.
        _, narrow, _ = self.render(tile, "water-height", "narrow")
        self.assertEqual(
            [{"y": 75, "color": "#000000"}], narrow["legend"]["heightScale"]["stops"]
        )

    def test_report_escapes_data_and_rejects_invalid_layers(self):
        tile = self.water_tile([{}])
        _, doc, _ = self.render(tile)
        doc["legend"]["title"] = '</script><img src=x onerror="bad">'
        page = water_html(doc)
        self.assertNotIn("<img src=x", page)
        self.assertIn("rows.join('\\n')", page)
        self.assertNotIn("rows.join('\n')", page)
        self.assertIn("\\u003c/script\\u003e", page)
        for name in ("quality", "not-a-layer"):
            with self.assertRaisesRegex(ValueError, "Unknown water"):
                WaterRenderer(name)
        doc["layer"] = "height"
        with self.assertRaisesRegex(ValueError, "Unknown water report"):
            water_html(doc)


if __name__ == "__main__":
    unittest.main()
