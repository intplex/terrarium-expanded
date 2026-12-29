"""Optimized integer packs remain byte-identical to the established JSON encoding."""

import unittest

import numpy as np

from visualtest.maps.map_viewer import script_json
from visualtest.maps.tiled.numeric_json import encode_numeric


class NumericJsonTests(unittest.TestCase):
    def test_uniform_and_variable_arrays_preserve_bytes_and_safe_metadata(self):
        payload = dict(id="data-0-0", window=[0, 0, 7, 1], fields={})
        for name, values in (
            ("negative", np.full((1, 7), -(1 << 31), dtype=np.int32)),
            ("unsigned", np.full((1, 7), (1 << 32) - 1, dtype=np.uint32)),
            ("variable", np.arange(7, dtype=np.int32).reshape(1, 7)),
        ):
            payload["fields"][name] = dict(
                dictionary=["雪", "</script>&"],
                units="block-y",
                values=values,
                validity=np.asarray([[0, 1, 2, 0, 1, 2, 1]], dtype=np.uint8),
            )
        expected = {
            **payload,
            "fields": {
                name: {
                    **field,
                    "values": field["values"].ravel().tolist(),
                    "validity": field["validity"].ravel().tolist(),
                }
                for name, field in payload["fields"].items()
            },
        }
        self.assertEqual(script_json(expected).encode("ascii"), encode_numeric(payload))
