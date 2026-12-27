"""Relief acceptance cases use actual sample coordinates and stored validity."""

import gzip
import json
import math
import struct
import tempfile
import unittest
from pathlib import Path

import visualtest.maps.relief as relief
import visualtest.previews.bundle as bundle
from visualtest.maps.survey_png import _decode


def bounds(x0, z0, x1, z1):
    return dict(minX=x0, minZ=z0, maxXExclusive=x1, maxZExclusive=z1)


class ReliefTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.tile_count = 0

    def tile(self, rectangle, spacing=1, surface=lambda x, z: 0, holes=()):
        """Build verified, lossless planes; invalid payloads are deliberately huge."""
        self.tile_count += 1
        directory = self.root / str(self.tile_count)
        directory.mkdir()
        width = (
            rectangle["maxXExclusive"] - rectangle["minX"] + spacing - 1
        ) // spacing
        height = (
            rectangle["maxZExclusive"] - rectangle["minZ"] + spacing - 1
        ) // spacing
        coordinates = [
            (
                min(
                    rectangle["maxXExclusive"] - 1,
                    rectangle["minX"] + u * spacing + spacing // 2,
                ),
                min(
                    rectangle["maxZExclusive"] - 1,
                    rectangle["minZ"] + v * spacing + spacing // 2,
                ),
            )
            for v in range(height)
            for u in range(width)
        ]
        ground = [
            surface(x, z) if (x, z) not in holes else 123456789 for x, z in coordinates
        ]
        validity = [int(coordinate not in holes) for coordinate in coordinates]
        count = len(coordinates)
        values = {
            "terrainY": [y + 7 for y in ground],
            "effectiveSolidTopY": ground,
            "oceanMask": [0] * count,
            "inlandWaterInterior": [0] * count,
            "waterBodyKind": [0] * count,
            "inlandWaterEnabled": [1] * count,
            "inlandWaterY": [123456789] * count,
            "mappedWaterSurfaceY": [123456789] * count,
            "waterDataComplete": [1] * count,
            "columnValid": validity,
            "inlandWaterYValid": [2 if valid else 0 for valid in validity],
            "mappedWaterSurfaceYValid": [2 if valid else 0 for valid in validity],
        }
        planes = {}
        for name, items in values.items():
            primitive = "int32" if name.endswith("Y") else "uint8"
            size, packing = bundle.TYPES[primitive]
            path = directory / (name + ".bin.gz")
            path.write_bytes(
                gzip.compress(
                    b"".join(struct.pack(packing, value) for value in items), mtime=0
                )
            )
            metadata = {
                "type": primitive,
                "shape": [height, width],
                "decodedLength": size * count,
                "sha256": bundle.digest(path),
            }
            if not name.endswith("Valid"):
                metadata["validity"] = (
                    name + "Valid"
                    if name in ("inlandWaterY", "mappedWaterSurfaceY")
                    else "columnValid"
                )
            planes[name] = bundle.VerifiedPlane(path, metadata, count)
        return bundle.VerifiedTile(
            {
                "id": f"relief-fixture-{self.tile_count}",
                "blockBounds": rectangle,
                "grid": {
                    "width": width,
                    "height": height,
                    "blocksPerPixel": spacing,
                    "anchorX": rectangle["minX"],
                    "anchorZ": rectangle["minZ"],
                    "sampleRule": "clamped-cell-centre-v1",
                    "rowOrder": "z-south-x-east",
                },
            },
            planes,
            {"min_y": -64, "height": 384, "max_mountain_y": 319, "sea_level": 63},
        )

    def replace_plane(self, tile, name, values):
        original = tile.planes[name]
        _, packing = bundle.TYPES[original.metadata["type"]]
        original.path.write_bytes(
            gzip.compress(
                b"".join(struct.pack(packing, value) for value in values), mtime=0
            )
        )
        tile.planes[name] = bundle.VerifiedPlane(
            original.path,
            {**original.metadata, "sha256": bundle.digest(original.path)},
            original.samples,
        )

    def test_hillshade_matches_shared_java_diagnostic_formula_fixture(self):
        fixture = json.loads(
            (Path(__file__).parent / "fixtures/relief-math-v1.json").read_text()
        )
        for sample in fixture["samples"]:
            with self.subTest(dx=sample["dx"], dz=sample["dz"]):
                self.assertAlmostEqual(
                    sample["shade"], relief.hillshade(sample["dx"], sample["dz"])
                )

    def raster(self, rectangle=None, **kwargs):
        rectangle = bounds(-2, -2, 3, 3) if rectangle is None else rectangle
        return relief.ReliefRaster.from_tiles([self.tile(rectangle, **kwargs)])

    def assert_gradient(self, raster, expected_x, expected_z):
        dx, dz = raster.gradients()
        self.assertEqual(raster.width * raster.height, len(dx))
        self.assertEqual(len(dx), len(dz))
        for east, south in zip(dx, dz):
            self.assertAlmostEqual(expected_x, east)
            self.assertAlmostEqual(expected_z, south)

    def test_flat_plane_has_zero_slope_and_expected_illumination(self):
        raster = self.raster(surface=lambda x, z: -31)
        self.assert_gradient(raster, 0, 0)
        dx, dz = raster.gradients()
        self.assertEqual(
            [0.0] * 25, [relief.slope_degrees(x, z) for x, z in zip(dx, dz)]
        )
        for value in [relief.hillshade(x, z) for x, z in zip(dx, dz)]:
            self.assertAlmostEqual(math.sqrt(0.5), value)

    def test_45_degree_east_ramp_including_true_outer_edges(self):
        raster = self.raster(surface=lambda x, z: x)
        self.assert_gradient(raster, 1, 0)
        for east, south in zip(*raster.gradients()):
            self.assertAlmostEqual(45, relief.slope_degrees(east, south))

    def test_northwest_illumination_distinguishes_opposing_slopes(self):
        toward_light = relief.hillshade(1, 1)
        away_from_light = relief.hillshade(-1, -1)
        self.assertGreater(toward_light, away_from_light)
        self.assertAlmostEqual((1 + math.sqrt(0.5)) / math.sqrt(3), toward_light)
        self.assertEqual(0, away_from_light)
        self.assertEqual(relief.slope_degrees(1, 1), relief.slope_degrees(-1, -1))

    def test_plateau_uses_opposite_samples_at_step(self):
        raster = self.raster(surface=lambda x, z: 10 if x >= 0 else 0)
        east, south = raster.gradients()
        self.assertEqual([0, 5, 5, 0, 0], east[:5])
        self.assertEqual([0] * 25, south)

    def test_effective_bed_is_used_and_pre_bed_height_retained(self):
        raster = self.raster(surface=lambda x, z: x - z - 20)
        self.assertEqual(-20, raster.heights[12])
        self.assertEqual(-13, raster.terrain_heights[12])
        self.assert_gradient(raster, 1, -1)
        self.assertTrue(all(value is None for value in raster.mapped_water_heights))

    def test_clipped_last_cell_uses_shorter_actual_neighbor_distance(self):
        raster = self.raster(
            bounds(-5, -3, 5, 4), spacing=4, surface=lambda x, z: 2 * x - 3 * z
        )
        self.assertEqual([-3, 1, 4], raster.x_coordinates)
        self.assertEqual([-1, 3], raster.z_coordinates)
        self.assert_gradient(raster, 2, -3)

    def test_internal_hole_disables_only_affected_derivatives(self):
        raster = self.raster(surface=lambda x, z: 2 * x + z, holes={(0, 0)})
        dx, dz = raster.gradients()
        self.assertIsNone(raster.heights[12])
        self.assertIsNone(raster.terrain_heights[12])
        self.assertIsNone(dx[12])
        self.assertIsNone(dz[12])
        self.assertIsNone(dx[11])
        self.assertIsNone(dx[13])
        self.assertEqual(1, dz[11])
        self.assertEqual(1, dz[13])
        self.assertIsNone(dz[7])
        self.assertIsNone(dz[17])
        self.assertEqual(2, dx[7])
        self.assertEqual(2, dx[17])
        self.assertEqual(2, dx[0])
        self.assertEqual(1, dz[0])

    def test_single_sample_axis_is_insufficient(self):
        for rectangle in (bounds(0, 0, 1, 5), bounds(0, 0, 5, 1), bounds(0, 0, 1, 1)):
            with self.subTest(bounds=rectangle):
                raster = self.raster(rectangle, surface=lambda x, z: x + z)
                dx, dz = raster.gradients()
                self.assertTrue(
                    all(value is None for value in (dx if raster.width == 1 else dz))
                )
                self.assertTrue(
                    all(relief.slope_degrees(x, z) is None for x, z in zip(dx, dz))
                )
                self.assertTrue(
                    all(relief.hillshade(x, z) is None for x, z in zip(dx, dz))
                )

    def test_one_and_four_tiles_match_gradients_and_relief_pixels_at_spacing_1_and_8(
        self,
    ):
        for spacing in (1, 8):
            for surface in (
                lambda x, z: 3 * x - 2 * z - 10,
                lambda x, z: abs(x - 8) + abs(z - 8),
            ):
                with self.subTest(spacing=spacing, surface=surface):
                    rectangle = bounds(-8, -8, 24, 24)
                    one = relief.ReliefRaster.from_tiles(
                        [self.tile(rectangle, spacing, surface)]
                    )
                    four = relief.ReliefRaster.from_tiles(
                        [
                            self.tile(bounds(x, z, x + 16, z + 16), spacing, surface)
                            for z in (-8, 8)
                            for x in (-8, 8)
                        ]
                    )
                    self.assertEqual(one.heights, four.heights)
                    self.assertEqual(one.gradients(), four.gradients())
                    for raster in (one, four):
                        dx, dz = raster.gradients()
                        pixels = [
                            (
                                round(255 * relief.hillshade(x, z)),
                                round(255 * relief.slope_degrees(x, z) / 90),
                            )
                            for x, z in zip(dx, dz)
                        ]
                        if raster is one:
                            expected = pixels
                        else:
                            self.assertEqual(expected, pixels)

    def test_affine_gradient_is_spacing_independent(self):
        for spacing in (1, 8):
            self.assert_gradient(
                self.raster(
                    bounds(-5, -9, 25, 21),
                    spacing=spacing,
                    surface=lambda x, z: -3 * x + 4 * z + 20,
                ),
                -3,
                4,
            )

    def test_missing_tile_is_internal_gap_and_rebuild_restores_seam(self):
        region = bounds(0, 0, 9, 3)
        left = self.tile(bounds(0, 0, 3, 3), surface=lambda x, z: x + 2 * z)
        right = self.tile(bounds(6, 0, 9, 3), surface=lambda x, z: x + 2 * z)
        incomplete = relief.ReliefRaster.from_tiles([left, right], region)
        dx, dz = incomplete.gradients()
        self.assertIsNone(dx[2])
        self.assertIsNone(dx[6])
        self.assertEqual(2, dz[2])
        self.assertIsNone(incomplete.heights[4])
        self.assertEqual(1, dx[0])
        middle = self.tile(bounds(3, 0, 6, 3), surface=lambda x, z: x + 2 * z)
        complete = relief.ReliefRaster.from_tiles([left, middle, right], region)
        self.assert_gradient(complete, 1, 2)
        self.assertIsNone(incomplete.heights[4])

    def test_incomplete_sample_at_true_outer_edge_does_not_invent_one_sided_slope(self):
        raster = self.raster(holes={(-1, -2)})
        dx, dz = raster.gradients()
        self.assertIsNone(dx[0])
        self.assertEqual(0, dz[0])

    def test_palette_changes_cannot_mutate_numeric_fields(self):
        tile = self.tile(
            bounds(-2, -2, 3, 3), surface=lambda x, z: -30 + 10 * x + 5 * z
        )
        raster = relief.ReliefRaster.from_tiles([tile])
        before = {
            name: list(plane.iter_values()) for name, plane in tile.planes.items()
        }
        gradients = raster.gradients()
        for profile in ((-64, 320, 63), (-8, 0, -4), (5, 6, 5)):
            stops = relief.elevation_stops(*profile)
            for y in raster.heights:
                relief.elevation_color(y, stops)
                relief.height_color(y, profile[0], profile[1])
        self.assertEqual(
            before,
            {name: list(plane.iter_values()) for name, plane in tile.planes.items()},
        )
        self.assertEqual(gradients, raster.gradients())

    def test_mapped_water_predicate_matches_ocean_and_inland_band_thresholds(self):
        candidate = relief.mapped_water_surface
        self.assertIsNone(candidate(62, True, False, 0, None, 62, 63, -64, 320))
        self.assertEqual(62, candidate(61, True, False, 0, None, 62, 63, -64, 320))
        self.assertIsNone(candidate(61, False, False, 0, None, None, 63, -64, 320))
        self.assertEqual(80, candidate(79, True, False, 0, None, 80, 81, -64, 320))
        # Interior classification cannot create a band without an applicable head.
        self.assertIsNone(candidate(40, False, True, 1, None, None, 63, -64, 320))
        # Production inland band eligibility uses kind, head and bed, not interior.
        for kind in (1, 2):
            self.assertEqual(
                75, candidate(40, False, False, kind, 75, 75, 63, -64, 320)
            )
        self.assertIsNone(candidate(75, False, True, 1, 75, 75, 63, -64, 320))
        self.assertIsNone(candidate(40, False, True, 0, 75, 75, 63, -64, 320))
        self.assertEqual(75, candidate(40, True, True, 1, 75, 75, 63, -64, 320))

    def test_mapped_water_rejects_inconsistent_stored_head_and_out_of_range_band(self):
        candidate = relief.mapped_water_surface
        self.assertIsNone(candidate(40, True, False, 0, None, 61, 63, -64, 320))
        self.assertIsNone(candidate(40, False, True, 1, 320, 320, 63, -64, 320))
        # Production ocean eligibility only needs ocean classification and bed < sea-1.
        self.assertEqual(62, candidate(-65, True, False, 0, None, 62, 63, -64, 320))
        # Inland band support additionally requires its solid bed in build range.
        self.assertIsNone(candidate(-65, False, True, 1, 75, 75, 63, -64, 320))
        # An unusable higher inland candidate must not turn into an invented ocean head.
        self.assertIsNone(candidate(40, True, True, 1, 320, 320, 63, -64, 320))
        self.assertIsNone(candidate(40, True, False, 0, None, 320, 321, -64, 320))
        self.assertIsNone(candidate(None, True, False, 0, None, 62, 63, -64, 320))
        self.assertIsNone(
            candidate(40, False, True, 1, 75, 75, 63, -64, 320, inland_enabled=False)
        )

    def test_water_decisions_keep_ocean_inland_and_combined_heads_separate(self):
        decision = relief.mapped_water_decision(40, True, True, 1, 75, 75, 63, -64, 320)
        self.assertEqual(62, decision.ocean_candidate)
        self.assertEqual(75, decision.inland_candidate)
        self.assertEqual(75, decision.combined_candidate)
        self.assertEqual(62, decision.eligible_ocean_surface)
        self.assertEqual(75, decision.eligible_inland_surface)
        self.assertEqual(75, decision.eligible_surface)
        self.assertEqual("eligible", decision.status)
        # A higher invalid inland candidate does not erase the independent
        # ocean-only depth or fabricate a usable combined water head.
        decision = relief.mapped_water_decision(
            40, True, True, 1, 320, 320, 63, -64, 320
        )
        self.assertEqual(62, decision.eligible_ocean_surface)
        self.assertIsNone(decision.eligible_inland_surface)
        self.assertIsNone(decision.eligible_surface)
        self.assertEqual(320, decision.combined_candidate)
        self.assertEqual("out-of-build-range", decision.status)

    def test_corrected_channel_uses_accepted_ocean_mask_despite_identical_beds(self):
        # A source correction can change the accepted coast while preserving
        # the bed and NONE inland kind. No correction provenance is inferred.
        channel = relief.mapped_water_decision(
            0, True, False, 0, None, 62, 63, -64, 320
        )
        depression = relief.mapped_water_decision(
            0, False, False, 0, None, None, 63, -64, 320
        )
        self.assertEqual(62, channel.eligible_ocean_surface)
        self.assertEqual(62, channel.eligible_surface)
        self.assertIsNone(depression.ocean_candidate)
        self.assertIsNone(depression.eligible_surface)
        self.assertEqual("dry", depression.status)

    def test_water_decision_status_never_infers_a_recovery_action(self):
        cases = (
            # observed shallow ocean classification without a water band
            ((62, True, False, 0, None, None), "dry"),
            # interior eligibility alone supplies neither a head nor a band
            ((40, False, True, 0, None, None), "dry"),
            ((40, False, True, 1, 75, None), "missing-candidate"),
            ((40, True, False, 0, None, 61), "inconsistent-candidate"),
            ((80, False, True, 1, 75, 75), "ineligible-band"),
            ((40, False, True, 1, -65, -65), "out-of-build-range"),
            ((None, True, False, 0, None, 62), "unobserved"),
            # A known inland head cannot certify an unknown combined candidate.
            ((40, None, True, 1, 75, 75), "unobserved"),
        )
        for values, expected in cases:
            with self.subTest(values=values):
                decision = relief.mapped_water_decision(*values, 63, -64, 320)
                self.assertEqual(expected, decision.status)
                self.assertIsNone(decision.eligible_surface)

    def test_water_decision_thresholds_follow_nondefault_and_negative_sea_levels(self):
        for sea in (-63, 0, 63, 81):
            with self.subTest(sea_level=sea):
                shallow = relief.mapped_water_decision(
                    sea - 1, True, False, 0, None, None, sea, -128, 320
                )
                self.assertIsNone(shallow.ocean_candidate)
                self.assertEqual("dry", shallow.status)
                one_block = relief.mapped_water_decision(
                    sea - 2, True, False, 0, None, sea - 1, sea, -128, 320
                )
                self.assertEqual(sea - 1, one_block.eligible_ocean_surface)
                self.assertEqual(sea - 1, one_block.eligible_surface)
                self.assertEqual(1, one_block.eligible_ocean_surface - (sea - 2))

    def test_profile_palettes_are_fixed_and_support_negative_narrow_ranges(self):
        for minimum, maximum, sea_level in ((-64, 320, 63), (-8, 0, -4), (5, 6, 5)):
            with self.subTest(profile=(minimum, maximum, sea_level)):
                first = relief.elevation_stops(minimum, maximum, sea_level)
                self.assertEqual(
                    first, relief.elevation_stops(minimum, maximum, sea_level)
                )
                stops_y = [stop["y"] for stop in first]
                self.assertEqual(sorted(set(stops_y)), stops_y)
                for y in (minimum, maximum - 1):
                    gray = relief.height_color(y, minimum, maximum)
                    self.assertEqual(gray[0], gray[1])
                    self.assertEqual(gray[1], gray[2])
                    self.assertTrue(
                        all(
                            0 <= component <= 255
                            for component in relief.elevation_color(y, first)
                        )
                    )

    def test_topography_keeps_base_color_when_relief_is_insufficient(self):
        from visualtest.maps.relief_renderer import ReliefRenderer

        tile = self.tile(bounds(0, 0, 1, 3), surface=lambda x, z: z - 10)
        result = ReliefRenderer("topography").render(tile, self.root / "unshaded")
        width, height, pixels = _decode(result.image.read_bytes())
        self.assertEqual((1, 3), (width, height))
        stops = relief.elevation_stops(-64, 320, 63)
        expected = b"".join(
            bytes(relief.elevation_color(y, stops)) + b"\xff" for y in (-10, -9, -8)
        )
        self.assertEqual(expected, pixels)
        self.assertEqual(3, result.coverage["validSamples"])
        self.assertEqual(0, result.coverage["reliefValidSamples"])
        self.assertEqual(3, result.coverage["reliefMissingSamples"])
        page = result.image.with_suffix(".html").read_text(encoding="utf-8")
        self.assertIn(r"rows.join('\n')", page)
        self.assertNotIn("rows.join('\n')", page)

    def test_actual_pngs_match_for_one_and_four_adjoining_tiles(self):
        from visualtest.maps.relief_renderer import ReliefRenderer

        for spacing in (1, 8):
            with self.subTest(spacing=spacing):
                rectangle = bounds(-8, -8, 25, 23)

                def surface(x, z):
                    return 2 * x - z + 20

                one = [self.tile(rectangle, spacing, surface)]
                four = [
                    self.tile(bounds(x0, z0, x1, z1), spacing, surface)
                    for z0, z1 in ((-8, 8), (8, 23))
                    for x0, x1 in ((-8, 8), (8, 25))
                ]
                for layer in ("topography", "height", "hillshade", "slope"):
                    renderer = ReliefRenderer(layer)
                    a = renderer.render_tiles(one, self.root / f"one-{spacing}-{layer}")
                    b = renderer.render_tiles(
                        four, self.root / f"four-{spacing}-{layer}"
                    )
                    self.assertEqual(a.image.read_bytes(), b.image.read_bytes())
                    self.assertEqual(a.coverage, b.coverage)

    def test_topography_uses_water_depth_palette_without_bed_hillshade(self):
        from visualtest.maps.relief_renderer import ReliefRenderer

        tile = self.tile(bounds(-2, -2, 3, 3), surface=lambda x, z: 40 + 4 * x + z)
        self.replace_plane(tile, "oceanMask", [1] * 25)
        self.replace_plane(tile, "mappedWaterSurfaceY", [62] * 25)
        self.replace_plane(tile, "mappedWaterSurfaceYValid", [1] * 25)
        result = ReliefRenderer("topography").render(tile, self.root / "water")
        width, height, pixels = _decode(result.image.read_bytes())
        self.assertEqual((5, 5), (width, height))
        expected = b"".join(
            bytes(relief.water_color(62 - ground)) + b"\xff"
            for ground in tile.planes["effectiveSolidTopY"].iter_values()
        )
        self.assertEqual(expected, pixels)

    def test_topography_missing_ground_transparent_and_height_retains_raw_alignment(
        self,
    ):
        from visualtest.maps.relief_renderer import ReliefRenderer

        tile = self.tile(
            bounds(-2, -2, 3, 3), surface=lambda x, z: x + z, holes={(0, 0)}
        )
        for name in ("topography", "height", "slope", "hillshade"):
            with self.subTest(layer=name):
                result = ReliefRenderer(name).render(tile, self.root / name)
                width, height, pixels = _decode(result.image.read_bytes())
                self.assertEqual((5, 5), (width, height))
                self.assertEqual(bytes(4), pixels[12 * 4 : 13 * 4])
                if name in ("topography", "height"):
                    self.assertEqual(24, result.coverage["validSamples"])
        result = ReliefRenderer("height").render(tile, self.root / "height-again")
        _, _, pixels = _decode(result.image.read_bytes())
        self.assertEqual(bytes(relief.height_color(-4, -64, 320)) + b"\xff", pixels[:4])


if __name__ == "__main__":
    unittest.main()
