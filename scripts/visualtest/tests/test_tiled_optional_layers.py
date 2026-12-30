"""Dense optional layers preserve the existing per-column categorical policies."""

import unittest
from types import SimpleNamespace

import numpy as np

from visualtest.maps.biome_palette import biome_color
from visualtest.maps.quality_policy import COVERAGE_STOPS, _coverage_category
from visualtest.maps.tiled.optional_layers import (
    coverage_codes,
    optional_rgba,
    uncertainty_flags,
)
from visualtest.maps.water_policy import _uncertainty


class TiledOptionalLayersTests(unittest.TestCase):
    def source_arrays(self):
        columns = np.asarray([[1, 1, 1, 1, 0, 2], [1, 1, 1, 1, 1, 1]], dtype=np.uint8)
        arrays = {"columnValid": columns}
        for name in ("terrainY", "effectiveSolidTopY"):
            arrays[name] = np.full(columns.shape, 70, dtype=np.int32)
        for name in (
            "inlandWaterEnabled",
            "waterDataComplete",
            "sourceWaterDataAvailable",
            "sourceWaterPixelKnown",
        ):
            arrays[name] = np.ones(columns.shape, dtype=np.uint8)
        arrays["inlandWaterEnabled"][0, 1] = 0
        arrays["waterDataComplete"][0, 2] = 0
        arrays["sourceWaterPixelKnown"][0, 3] = 0
        arrays["sourceWaterDataAvailable"][1, 0] = 0
        arrays["enabledValid"] = columns.copy()
        arrays["enabledValid"][1, 1] = 0
        metadata = {"inlandWaterEnabled": {"validity": "enabledValid"}}
        return arrays, metadata

    def test_dense_quality_codes_and_rgba_match_the_established_column_policy(self):
        arrays, metadata = self.source_arrays()
        attributes = {
            "terrain_heights": "terrainY",
            "heights": "effectiveSolidTopY",
            "inland_water_enabled": "inlandWaterEnabled",
            "water_data_complete": "waterDataComplete",
            "source_water_data_available": "sourceWaterDataAvailable",
            "source_water_pixel_known": "sourceWaterPixelKnown",
        }
        values = {}
        for attribute, field in attributes.items():
            validity = arrays[
                metadata.get(field, {}).get("validity", "columnValid")
            ].ravel()
            values[attribute] = [
                int(value) if code == 1 else None
                for value, code in zip(arrays[field].ravel(), validity)
            ]
        raster = SimpleNamespace(**values)
        categories = [
            _coverage_category(raster, index, int(code))[0]
            for index, code in enumerate(arrays["columnValid"].ravel())
        ]
        labels = [stop["category"] for stop in COVERAGE_STOPS]
        self.assertEqual(
            categories,
            [labels[int(code)] for code in coverage_codes(arrays, metadata).ravel()],
        )
        rgba, _, coverage = optional_rgba("quality", arrays, {}, {}, metadata)
        expected = b"".join(
            bytes.fromhex(COVERAGE_STOPS[labels.index(category)]["color"][1:]) + b"\xff"
            for category in categories
        )
        self.assertEqual(expected, rgba.tobytes())
        self.assertEqual(12, coverage["plannedSamples"])
        self.assertEqual(1, coverage["categorySampleCounts"]["outside-coverage"])

    def test_disabled_water_does_not_require_water_support(self):
        arrays, metadata = self.source_arrays()
        arrays["inlandWaterEnabled"][:] = 0
        for name in (
            "waterDataComplete",
            "sourceWaterDataAvailable",
            "sourceWaterPixelKnown",
        ):
            arrays.pop(name)
        result = coverage_codes(arrays, metadata)
        self.assertEqual(0, int(result[0, 0]))
        self.assertEqual(1, int(result[1, 1]))

    def test_biome_dictionary_colors_and_missing_values_are_preserved(self):
        arrays = {
            "biomeId": np.asarray([[0, 1, 255, 255]], dtype=np.uint32),
            "biomeIdValid": np.asarray([[1, 1, 0, 2]], dtype=np.uint8),
        }
        names = ["minecraft:ocean", "minecraft:forest"]
        metadata = {"biomeId": {"validity": "biomeIdValid", "dictionary": names}}
        rgba, legend, coverage = optional_rgba("biomes", arrays, {}, {}, metadata)
        expected = b"".join(
            bytes.fromhex(biome_color(name)[1:]) + b"\xff" for name in names
        ) + bytes(8)
        self.assertEqual(expected, rgba.tobytes())
        self.assertEqual(2, coverage["validSamples"])
        self.assertEqual(1, coverage["missingSamples"])
        self.assertEqual(1, coverage["inapplicableSamples"])
        self.assertEqual(
            names,
            [
                entry["id"]
                for entry in sorted(
                    legend["swatches"], key=lambda value: names.index(value["id"])
                )
            ],
        )

    def test_empty_biome_dictionary_with_no_observations_stays_transparent(self):
        arrays = {
            "biomeId": np.zeros((2, 2), dtype=np.uint32),
            "biomeIdValid": np.zeros((2, 2), dtype=np.uint8),
        }
        rgba, _, coverage = optional_rgba(
            "biomes",
            arrays,
            {},
            {},
            {"biomeId": {"validity": "biomeIdValid", "dictionary": []}},
        )
        self.assertEqual(bytes(16), rgba.tobytes())
        self.assertEqual(0, coverage["validSamples"])

    def test_water_uncertainty_matches_scalar_policy_for_unknown_and_inapplicable_heads(
        self,
    ):
        arrays, metadata = self.source_arrays()
        arrays["oceanMask"] = np.zeros((2, 6), dtype=np.uint8)
        arrays["waterBodyKind"] = np.ones((2, 6), dtype=np.uint8)
        arrays["inlandWaterY"] = np.full((2, 6), 70, dtype=np.int32)
        arrays["mappedWaterSurfaceY"] = np.full((2, 6), 70, dtype=np.int32)
        arrays["headValid"] = np.asarray(
            [[1, 2, 0, 1, 0, 2], [1, 1, 1, 2, 0, 1]], dtype=np.uint8
        )
        metadata["mappedWaterSurfaceY"] = {"validity": "headValid"}
        metadata["inlandWaterY"] = {"validity": "headValid"}
        attributes = {
            "heights": "effectiveSolidTopY",
            "ocean_mask": "oceanMask",
            "inland_water_enabled": "inlandWaterEnabled",
            "water_body_kind": "waterBodyKind",
            "water_data_complete": "waterDataComplete",
            "source_water_data_available": "sourceWaterDataAvailable",
            "source_water_pixel_known": "sourceWaterPixelKnown",
        }
        values = {}
        for attribute, name in attributes.items():
            validity = arrays[
                metadata.get(name, {}).get("validity", "columnValid")
            ].ravel()
            values[attribute] = [
                int(value) if code == 1 else None
                for value, code in zip(arrays[name].ravel(), validity)
            ]
        values["validity"] = {
            name: arrays[metadata[name]["validity"]].ravel().tolist()
            for name in ("mappedWaterSurfaceY", "inlandWaterY")
        }
        raster = SimpleNamespace(**values)
        status = np.asarray([[0, 1, 2, 3, 4, 5], [6, 0, 1, 2, 3, 6]], dtype=np.uint8)
        expected = [
            _uncertainty(raster, i) | (4096 if code == 2 else 8192 if code == 3 else 0)
            for i, code in enumerate(status.ravel())
        ]
        self.assertEqual(
            expected, uncertainty_flags(arrays, metadata, status).ravel().tolist()
        )


if __name__ == "__main__":
    unittest.main()
