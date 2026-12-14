"""Exact PNG filter/color tests for bounded derived survey previews."""

import hashlib
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

SPEC = importlib.util.spec_from_file_location(
    "visualtest_survey_png", Path(__file__).resolve().parents[1] / "lib/survey_png.py"
)
png = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(png)


def chunk(kind, payload):
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def image(width, height, raw, color=6, filters=None, extras=(), depth=8, interlace=0):
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    stride, prior, encoded = width * channels, bytes(width * channels), bytearray()
    for y in range(height):
        row = raw[y * stride : (y + 1) * stride]
        method = filters[y] if filters else 0
        encoded.append(method)
        for i, value in enumerate(row):
            a, b, c = (
                row[i - channels] if i >= channels else 0,
                prior[i],
                prior[i - channels] if i >= channels else 0,
            )
            if method == 4:
                estimate = a + b - c
                distances = [abs(estimate - candidate) for candidate in (a, b, c)]
                prediction = (a, b, c)[distances.index(min(distances))]
            else:
                prediction = (0, a, b, (a + b) // 2)[method] if method < 4 else 0
            encoded.append((value - prediction) % 256)
        prior = row
    header = struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, interlace)
    return (
        png.SIGNATURE
        + chunk(b"IHDR", header)
        + b"".join(chunk(k, v) for k, v in extras)
        + chunk(b"IDAT", zlib.compress(encoded))
        + chunk(b"IEND", b"")
    )


def output_pixels(path):
    data, offset, compressed = path.read_bytes(), 8, bytearray()
    while offset < len(data):
        length = struct.unpack_from(">I", data, offset)[0]
        kind, payload = (
            data[offset + 4 : offset + 8],
            data[offset + 8 : offset + 8 + length],
        )
        if kind == b"IHDR":
            width, height, depth, color, *_ = struct.unpack(">IIBBBBB", payload)
            assert (depth, color) == (8, 6)
        if kind == b"IDAT":
            compressed.extend(payload)
        offset += length + 12
    rows, pixels, stride = zlib.decompress(compressed), bytearray(), width * 4 + 1
    for y in range(height):
        assert rows[y * stride] == 0
        pixels.extend(rows[y * stride + 1 : (y + 1) * stride])
    return width, height, bytes(pixels)


class SurveyPngTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source, self.destination = (
            self.root / "original.png",
            self.root / "derived/preview.png",
        )

    def make(self, data, **kwargs):
        self.source.write_bytes(data)
        return png.thumbnail_png(self.source, self.destination, **kwargs)

    def test_regional_grid_is_identical_across_negative_tile_boundaries(self):
        def bounds(a, b):
            return {"minX": a, "minZ": -2, "maxXExclusive": b, "maxZExclusive": 2}

        def source(name, a, b):
            path = self.root / name
            pixels = b"".join(
                bytes((x + 5, z + 2, 99, 255))
                for z in range(-2, 2)
                for x in range(a, b)
            )
            path.write_bytes(image(b - a, 4, pixels))
            return {"path": path, "bounds": bounds(a, b)}

        whole = source("whole.png", -5, 5)
        parts = [source("left.png", -5, 0), source("right.png", 0, 5)]
        png.regional_png([whole], bounds(-5, 5), self.destination, blocks_per_pixel=2)
        expected = output_pixels(self.destination)
        png.regional_png(parts, bounds(-5, 5), self.destination, blocks_per_pixel=2)
        self.assertEqual(expected, output_pixels(self.destination))
        self.assertEqual((5, 2), expected[:2])
        self.assertEqual(bytes((1, 1, 99, 255)), expected[2][:4])
        self.assertEqual(bytes((5, 1, 99, 255)), expected[2][8:12])
        result = png.regional_png(
            parts[:1], bounds(-5, 5), self.destination, blocks_per_pixel=2
        )
        pixels = output_pixels(self.destination)[2]
        self.assertEqual(
            bytes(12), pixels[8:20], "Unobserved east half must stay transparent"
        )
        self.assertEqual(1, result["sourceTiles"])

    def test_regional_png_rejects_overlap_transparency_and_unbounded_allocation(self):
        bounds = {"minX": 0, "minZ": 0, "maxXExclusive": 2, "maxZExclusive": 1}
        self.source.write_bytes(image(2, 1, bytes((1, 2, 3, 255)) * 2))
        entry = {"path": self.source, "bounds": bounds}
        with self.assertRaisesRegex(ValueError, "overlap"):
            png.regional_png(
                [entry, entry], bounds, self.destination, blocks_per_pixel=1
            )
        self.source.write_bytes(image(2, 1, bytes((1, 2, 3, 0)) * 2))
        with self.assertRaisesRegex(ValueError, "opaque"):
            png.regional_png([entry], bounds, self.destination, blocks_per_pixel=1)
        with self.assertRaisesRegex(ValueError, "16,777,216"):
            png.regional_png(
                [],
                {**bounds, "maxXExclusive": 65536, "maxZExclusive": 65536},
                self.destination,
                blocks_per_pixel=1,
            )

    def test_all_five_row_filters_preserve_exact_rgba(self):
        raw = bytes((i * 31 + i // 7) % 256 for i in range(4 * 7 * 5))
        for method in range(5):
            with self.subTest(method=method):
                self.make(image(7, 5, raw, filters=[method] * 5))
                self.assertEqual((7, 5, raw), output_pixels(self.destination))

    def test_mixed_filters_preserve_previous_row_and_alpha(self):
        raw = bytes((i * 137 + i // 3) % 256 for i in range(4 * 5 * 5))
        self.make(image(5, 5, raw, filters=[0, 1, 2, 3, 4]))
        self.assertEqual(raw, output_pixels(self.destination)[2])

    def test_decoded_cache_is_byte_keyed_immutable_and_bounded_to_two_images(self):
        png._decode.cache_clear()
        original = image(1, 1, bytes((1, 2, 3, 255)))
        first = png._decode(original)
        self.assertIsInstance(first[2], bytes)
        self.assertIs(first, png._decode(bytes(original)))
        for value in (4, 5):
            png._decode(image(1, 1, bytes((value, 2, 3, 255))))
        self.assertEqual(2, png._decode.cache_info().currsize)
        misses = png._decode.cache_info().misses
        self.assertEqual(first, png._decode(original))
        self.assertEqual(misses + 1, png._decode.cache_info().misses)

    def test_rgb_and_transparency_samples(self):
        self.make(
            image(
                2,
                1,
                bytes([1, 2, 3, 4, 5, 6]),
                color=2,
                extras=[(b"tRNS", struct.pack(">HHH", 1, 2, 3))],
            )
        )
        self.assertEqual(
            bytes([1, 2, 3, 0, 4, 5, 6, 255]), output_pixels(self.destination)[2]
        )

    def test_palette_and_short_alpha_table(self):
        self.make(
            image(
                3,
                1,
                bytes([0, 1, 2]),
                color=3,
                extras=[
                    (b"PLTE", bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])),
                    (b"tRNS", bytes([0, 127])),
                ],
            )
        )
        self.assertEqual(
            bytes([255, 0, 0, 0, 0, 255, 0, 127, 0, 0, 255, 255]),
            output_pixels(self.destination)[2],
        )

    def test_grey_and_grey_alpha(self):
        self.make(
            image(
                2,
                1,
                bytes([17, 99]),
                color=0,
                extras=[(b"tRNS", struct.pack(">H", 17))],
            )
        )
        self.assertEqual(
            bytes([17, 17, 17, 0, 99, 99, 99, 255]), output_pixels(self.destination)[2]
        )
        self.make(image(2, 1, bytes([30, 11, 60, 128]), color=4))
        self.assertEqual(
            bytes([30, 30, 30, 11, 60, 60, 60, 128]), output_pixels(self.destination)[2]
        )

    def test_nearest_sample_preserves_aspect_without_upscaling(self):
        raw = bytes(
            channel
            for index in range(8)
            for channel in (index, 2 * index, 3 * index, 255)
        )
        metadata = self.make(image(4, 2, raw), max_edge=2)
        self.assertEqual(
            (2, 1), (metadata["thumbnailWidth"], metadata["thumbnailHeight"])
        )
        self.assertEqual(
            raw[5 * 4 : 6 * 4] + raw[7 * 4 : 8 * 4], output_pixels(self.destination)[2]
        )
        self.make(image(4, 2, raw), max_edge=64)
        self.assertEqual((4, 2), output_pixels(self.destination)[:2])

    def test_source_identity_and_bytes_are_preserved(self):
        original = image(2, 2, bytes(range(16)))
        result = self.make(original)
        self.assertEqual(original, self.source.read_bytes())
        self.assertEqual(hashlib.sha256(original).hexdigest(), result["sourceSha256"])
        self.assertEqual(
            hashlib.sha256(self.destination.read_bytes()).hexdigest(),
            result["thumbnailSha256"],
        )
        first = self.destination.read_bytes()
        png.thumbnail_png(self.source, self.destination)
        self.assertEqual(first, self.destination.read_bytes())
        self.assertEqual([], list(self.destination.parent.glob("*.tmp")))

    def test_source_cannot_be_overwritten(self):
        original = image(1, 1, bytes([1, 2, 3, 4]))
        self.source.write_bytes(original)
        with self.assertRaises(ValueError):
            png.thumbnail_png(self.source, self.source)
        self.assertEqual(original, self.source.read_bytes())

    def test_crc_and_truncation_fail_without_replacing_previous_preview(self):
        original = image(1, 1, bytes([1, 2, 3, 4]))
        self.make(original)
        previous = self.destination.read_bytes()
        damaged = bytearray(original)
        damaged[-5] ^= 1
        for data in (bytes(damaged), original[:-1], original[:15], b"not a PNG"):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                self.make(data)
            self.assertEqual(previous, self.destination.read_bytes())

    def test_unsupported_bit_depth_interlace_animation_and_dimensions(self):
        for data in (
            image(1, 1, bytes([0]), color=0, depth=16),
            image(1, 1, bytes([0]), color=0, interlace=1),
            image(1, 1, bytes([0]), color=0, extras=[(b"acTL", bytes(8))]),
            image(513, 1, bytes(513), color=0),
        ):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                self.make(data)

    def test_invalid_filter_palette_index_and_critical_chunk(self):
        header = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
        bad_filter = (
            png.SIGNATURE
            + header
            + chunk(b"IDAT", zlib.compress(bytes([5, 20])))
            + chunk(b"IEND", b"")
        )
        for data in (
            bad_filter,
            image(1, 1, bytes([2]), color=3, extras=[(b"PLTE", bytes([10, 20, 30]))]),
            image(1, 1, bytes([0]), color=0, extras=[(b"ABCD", b"")]),
        ):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                self.make(data)

    def test_decoded_size_bomb_and_trailing_bytes_are_rejected(self):
        header = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
        for stream in (
            zlib.compress(bytes(100_000)),
            zlib.compress(b"\0"),
            zlib.compress(b"\0\1") + b"extra",
        ):
            data = png.SIGNATURE + header + chunk(b"IDAT", stream) + chunk(b"IEND", b"")
            with self.subTest(size=len(stream)), self.assertRaises(ValueError):
                self.make(data)
        with self.assertRaises(ValueError):
            self.make(image(1, 1, bytes([1]), color=0) + b"extra")

    def test_input_and_preview_edge_budgets(self):
        with self.assertRaises(ValueError):
            self.make(png.SIGNATURE + bytes(png.MAX_INPUT_BYTES))
        self.source.write_bytes(image(1, 1, bytes([1]), color=0))
        for edge in (0, True, 513, 2.5):
            with self.subTest(edge=edge), self.assertRaises(ValueError):
                png.thumbnail_png(self.source, self.destination, max_edge=edge)


if __name__ == "__main__":
    unittest.main()
