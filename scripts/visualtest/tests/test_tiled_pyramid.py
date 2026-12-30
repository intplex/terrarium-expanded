"""Exact native sums survive clipping, sparse support and owner replacement."""

import tempfile
import unittest
from pathlib import Path

import numpy as np

from visualtest.maps.tiled.pyramid import (
    class_counts,
    maximum_level,
    reduce_delta,
    tile_rgba,
    update_owner,
)
from visualtest.maps.tiled.store import TileStore
from visualtest.maps.water_policy import TYPE_COLORS


class TiledPyramidTests(unittest.TestCase):
    def test_signed_children_sum_at_global_parent_positions(self):
        for x, y, width, height in (
            (0, 0, 6, 4),
            (1, 0, 7, 3),
            (0, 3, 2, 4),
            (5, 7, 1, 1),
        ):
            with self.subTest(window=(x, y, width, height)):
                values = np.arange(width * height, dtype=np.int64).reshape(
                    height, width, 1
                )
                values = (values - 7) * (1 << 32)
                expected = np.zeros(
                    ((y % 2 + height + 1) // 2, (x % 2 + width + 1) // 2, 1),
                    dtype=np.int64,
                )
                for row in range(height):
                    for column in range(width):
                        expected[
                            (y + row) // 2 - y // 2, (x + column) // 2 - x // 2
                        ] += values[row, column]
                values.flags.writeable = False
                left, top, sums = reduce_delta(x, y, values)
                self.assertEqual((x // 2, y // 2), (left, top))
                np.testing.assert_array_equal(expected, sums)

    def store(self, name):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = TileStore(
            Path(directory.name) / (name + ".sqlite3"), {"planDigest": "test"}
        )
        self.addCleanup(store.close)
        return store

    def test_clipped_owner_updates_equal_one_globally_anchored_raster(self):
        pixels = np.random.default_rng(17).integers(0, 256, (35, 37, 4), dtype=np.uint8)
        pixels[..., 3] = 255
        full, split = self.store("full"), self.store("split")
        update_owner(full, "topography", (0, 0, 37, 35), pixels, 37, 35)
        for x0, x1 in ((0, 13), (13, 37)):
            for y0, y1 in ((0, 17), (17, 35)):
                update_owner(
                    split,
                    "topography",
                    (x0, y0, x1 - x0, y1 - y0),
                    pixels[y0:y1, x0:x1],
                    37,
                    35,
                )
        self.assertEqual(full.array_keys(), split.array_keys())
        for kind, level, x, y, shape in full.array_keys():
            np.testing.assert_array_equal(
                full.array(kind, level, x, y, shape),
                split.array(kind, level, x, y, shape),
            )
        top = full.array("topography", maximum_level(37, 35), 0, 0, (1, 1, 4))
        expected = pixels.astype(np.int64)
        expected[..., :3] *= expected[..., 3:4]
        np.testing.assert_array_equal(top[0, 0], expected.sum(axis=(0, 1)))

    def test_replacement_delta_does_not_count_a_completed_owner_twice(self):
        store = self.store("replace")
        pixels = np.full((17, 19, 4), 99, dtype=np.uint8)
        pixels[..., 3] = 255
        update_owner(store, "topography", (0, 0, 19, 17), pixels, 19, 17)
        pixels[0, 0, :3] = 5
        update_owner(store, "topography", (0, 0, 19, 17), pixels, 19, 17)
        final = store.array("topography", maximum_level(19, 17), 0, 0, (1, 1, 4))
        expected = pixels.astype(np.int64)
        expected[..., :3] *= expected[..., 3:4]
        np.testing.assert_array_equal(final[0, 0], expected.sum(axis=(0, 1)))

    def test_cross_tile_odd_replacements_match_a_fresh_pyramid_at_every_level(self):
        random = np.random.default_rng(104)
        rgba = random.integers(0, 256, (267, 271, 4), dtype=np.uint8)
        overlay = np.concatenate(
            (rgba, random.integers(0, 2, (267, 271, 1), dtype=np.uint8)), axis=-1
        )
        counts = class_counts(
            random.choice(np.asarray([0, 1, 2, 3, 255], dtype=np.uint8), (267, 271))
        )
        for kind, pixels in (
            ("topography", rgba),
            ("water-uncertainty", overlay),
            ("water", counts),
        ):
            with self.subTest(kind=kind):
                incremental, fresh = (
                    self.store(kind + "-incremental"),
                    self.store(kind + "-fresh"),
                )
                update_owner(incremental, kind, (0, 0, 271, 267), pixels, 271, 267)
                changed = pixels.copy()
                changed[251:267, 249:271] = 0
                update_owner(
                    incremental,
                    kind,
                    (249, 251, 22, 16),
                    changed[251:267, 249:271],
                    271,
                    267,
                )
                for x0, x1 in ((0, 17), (17, 260), (260, 271)):
                    for y0, y1 in ((0, 13), (13, 256), (256, 267)):
                        update_owner(
                            fresh,
                            kind,
                            (x0, y0, x1 - x0, y1 - y0),
                            changed[y0:y1, x0:x1],
                            271,
                            267,
                        )
                self.assertEqual(incremental.array_keys(), fresh.array_keys())
                for name, level, x, y, shape in incremental.array_keys():
                    np.testing.assert_array_equal(
                        incremental.array(name, level, x, y, shape),
                        fresh.array(name, level, x, y, shape),
                    )

    def test_water_uses_original_counts_with_strict_boundary_and_land_ties(self):
        for wet in (511, 512, 513):
            with self.subTest(wet=wet):
                classes = np.zeros((32, 32), dtype=np.uint8)
                classes.ravel()[:wet] = 2
                store = self.store(str(wet))
                update_owner(
                    store, "water", (0, 0, 32, 32), class_counts(classes), 32, 32
                )
                values = store.array("water", 5, 0, 0, (1, 1, 4))
                rgba = tile_rgba("water", 5, 0, 0, values, 32, 32)
                self.assertEqual(
                    TYPE_COLORS["LAKE" if wet > 512 else "dry"], tuple(rgba[0, 0, :3])
                )

    def test_clipped_edge_and_sampled_support_use_different_denominators(self):
        counts = np.asarray([[[1, 0, 2, 0]]], dtype=np.int64)
        self.assertEqual(
            (*TYPE_COLORS["LAKE"], 255),
            tuple(tile_rgba("water", 2, 0, 0, counts, 3, 1)[0, 0]),
        )
        self.assertEqual(0, tile_rgba("water", 2, 0, 0, counts, 4, 1)[0, 0, 3])
        self.assertEqual(
            255, tile_rgba("water", 2, 0, 0, counts, 4, 1, sampled=True)[0, 0, 3]
        )

    def test_continuous_topography_keeps_mixed_rgb_and_sample_opacity(self):
        sums = np.asarray([[[65025, 0, 65025, 510]]], dtype=np.int64)
        self.assertEqual(
            (128, 0, 128, 128),
            tuple(tile_rgba("topography", 1, 0, 0, sums, 2, 2)[0, 0]),
        )
        self.assertEqual(
            (128, 0, 128, 255),
            tuple(tile_rgba("topography", 1, 0, 0, sums, 2, 2, sampled=True)[0, 0]),
        )

    def test_overlay_premultiplication_keeps_native_alpha_and_sample_support(self):
        store = self.store("overlay")
        pixels = np.zeros((2, 2, 5), dtype=np.uint8)
        pixels[0, 0] = (217, 70, 184, 160, 1)
        pixels[0, 1, 4] = 1
        update_owner(store, "water-uncertainty", (0, 0, 2, 2), pixels, 2, 2)
        native = store.array("water-uncertainty", 0, 0, 0, (2, 2, 5))
        self.assertEqual(
            (217, 70, 184, 160),
            tuple(tile_rgba("water-uncertainty", 0, 0, 0, native, 2, 2)[0, 0]),
        )
        sums = store.array("water-uncertainty", 1, 0, 0, (1, 1, 5))
        self.assertEqual(
            (217, 70, 184, 40),
            tuple(tile_rgba("water-uncertainty", 1, 0, 0, sums, 2, 2)[0, 0]),
        )
        self.assertEqual(
            (217, 70, 184, 80),
            tuple(
                tile_rgba("water-uncertainty", 1, 0, 0, sums, 2, 2, sampled=True)[0, 0]
            ),
        )

    def test_sealed_cache_reclaims_free_pages_and_shrinks_its_actual_file(self):
        store = self.store("reclaim")
        random = np.random.default_rng(93)
        for column in range(12):
            values = random.integers(0, 65536, (256, 256, 4), dtype=np.uint16)
            store.put_array("topography", 0, column, 0, values)
            store.clean_array("topography", 0, column, 0)
        store.db.commit()
        original = store.path.stat().st_size
        self.assertGreater(original, 5 * 1024 * 1024)
        store.seal()
        self.assertEqual(0, store.db.execute("PRAGMA freelist_count").fetchone()[0])
        self.assertLess(store.path.stat().st_size, original // 10)
        self.assertEqual(12, len(store.array_keys()))
        self.assertEqual("true", store.get_metadata("sealed"))
