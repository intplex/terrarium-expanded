"""Reduced water colors depend on original support, never on RGB guesses."""

import unittest

from visualtest.maps.raster_pyramid import UNKNOWN, raster_levels

PALETTE = {0: (20, 90, 30), 1: (10, 40, 200), 2: (10, 180, 150), 3: (120, 20, 190)}


def levels(mask, width, height, *, pixels=None, **options):
    if pixels is None:
        pixels = b"".join(
            bytes(PALETTE.get(kind, (0, 0, 0)))
            + (b"\0" if kind == UNKNOWN else b"\xff")
            for kind in mask
        )
    return list(
        raster_levels(
            pixels,
            width,
            height,
            max_edge=1,
            semantic_mask=bytes(mask),
            palette=PALETTE,
            **options,
        )
    )


class RasterPyramidTests(unittest.TestCase):
    def test_one_water_sample_cannot_color_a_land_majority_at_any_corner(self):
        for corner in range(4):
            mask = [0] * 4
            mask[corner] = 1
            result = levels(mask, 2, 2)
            self.assertEqual(bytes(PALETTE[0]) + b"\xff", result[-1].pixels)
            self.assertEqual(
                b"".join(bytes(PALETTE[kind]) + b"\xff" for kind in mask),
                result[0].pixels,
            )

    def test_strict_majority_and_tie_land(self):
        self.assertEqual(
            bytes(PALETTE[0]) + b"\xff", levels([1, 1, 0, 0], 2, 2)[-1].pixels
        )
        self.assertEqual(
            bytes(PALETTE[1]) + b"\xff", levels([1, 1, 1, 0], 2, 2)[-1].pixels
        )

    def test_parent_uses_native_weights_instead_of_child_majority_votes(self):
        mask = [1, 1, 1, 1, 1, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0]
        result = levels(mask, 4, 4)
        self.assertEqual(3, len(result))
        self.assertEqual(bytes(PALETTE[1]) + b"\xff", result[-1].pixels)
        child_colors = [bytes(result[1].pixels[i : i + 3]) for i in range(0, 16, 4)]
        self.assertEqual(1, child_colors.count(bytes(PALETTE[1])))

    def test_clipped_edge_cell_areas_override_an_unweighted_sample_vote(self):
        # NW wet cell covers16 blocks; the three clipped land cells cover9.
        result = levels([1, 0, 0, 0], 2, 2, column_widths=[4, 1], row_heights=[4, 1])
        self.assertEqual(bytes(PALETTE[1]) + b"\xff", result[-1].pixels)

    def test_unknown_support_stays_transparent_at_all_coarse_levels(self):
        result = levels([1, 1, 1, UNKNOWN] + [1] * 12, 4, 4)
        self.assertEqual(b"\0\0\0\0", result[1].pixels[4:8])
        self.assertEqual(b"\0\0\0\0", result[-1].pixels)

    def test_categorical_wet_color_is_weighted_subtype_mode(self):
        result = levels([3, 2, 2, 0], 2, 2)
        self.assertEqual(bytes(PALETTE[2]) + b"\xff", result[-1].pixels)

    def test_semantic_classes_do_not_depend_on_native_rgb_color(self):
        identical_blue = (bytes(PALETTE[1]) + b"\xff") * 4
        result = levels([1, 0, 0, 0], 2, 2, pixels=identical_blue)
        self.assertEqual(identical_blue, result[0].pixels)
        self.assertEqual(bytes(PALETTE[0]) + b"\xff", result[-1].pixels)

    def test_continuous_color_averages_only_the_winning_semantic_class(self):
        pixels = bytes((0, 0, 255, 255, 0, 60, 0, 255, 0, 90, 0, 255, 0, 120, 0, 255))
        result = list(
            raster_levels(pixels, 2, 2, max_edge=1, semantic_mask=bytes((1, 0, 0, 0)))
        )
        self.assertEqual(bytes((0, 90, 0, 255)), result[-1].pixels)

    def test_odd_dimensions_do_not_create_missing_padding_votes(self):
        result = levels([1] * 15, 3, 5)
        self.assertEqual(
            [(3, 5), (2, 3), (1, 2), (1, 1)], [(r.width, r.height) for r in result]
        )
        self.assertEqual(bytes(PALETTE[1]) + b"\xff", result[-1].pixels)


if __name__ == "__main__":
    unittest.main()
