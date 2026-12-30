"""Vectorized map decisions match the retained scalar production policy."""

import unittest

import numpy as np

from visualtest.maps.relief import mapped_water_decision
from visualtest.maps.tiled.fields import STATUS, numeric_fields


class TiledFieldsTests(unittest.TestCase):
    def test_vectorized_water_heads_and_statuses_match_scalar_boundary_cases(self):
        rng = np.random.default_rng(71)
        shape = (13, 17)
        settings = dict(min_y=-64, height=384, sea_level=63)
        arrays = {"columnValid": np.ones(shape, dtype=np.uint8)}
        arrays["effectiveSolidTopY"] = rng.choice(
            [-100, -64, 0, 61, 62, 63, 319, 320], shape
        ).astype(np.int32)
        arrays["terrainY"] = arrays["effectiveSolidTopY"].copy()
        arrays["oceanMask"] = rng.integers(0, 2, shape, dtype=np.uint8)
        arrays["waterBodyKind"] = rng.integers(0, 3, shape, dtype=np.uint8)
        arrays["inlandWaterEnabled"] = rng.integers(0, 2, shape, dtype=np.uint8)
        arrays["inlandWaterY"] = rng.choice(
            [-100, -64, 0, 61, 62, 63, 319, 320], shape
        ).astype(np.int32)
        arrays["inlandWaterYValid"] = np.ones(shape, dtype=np.uint8)
        arrays["mappedWaterSurfaceY"] = np.zeros(shape, dtype=np.int32)
        arrays["mappedWaterSurfaceYValid"] = np.ones(shape, dtype=np.uint8)
        for y, x in np.ndindex(shape):
            decision = mapped_water_decision(
                int(arrays["effectiveSolidTopY"][y, x]),
                int(arrays["oceanMask"][y, x]),
                0,
                int(arrays["waterBodyKind"][y, x]),
                int(arrays["inlandWaterY"][y, x]),
                None,
                63,
                -64,
                320,
                inland_enabled=int(arrays["inlandWaterEnabled"][y, x]),
            )
            if decision.combined_candidate is None or (x + y) % 5 == 0:
                arrays["mappedWaterSurfaceYValid"][y, x] = 2
            else:
                arrays["mappedWaterSurfaceY"][y, x] = decision.combined_candidate + (
                    (x + y) % 3 == 0
                )
        arrays["columnValid"][0, 0] = 0
        metadata = {
            name: dict(
                validity=name + "Valid" if name + "Valid" in arrays else "columnValid"
            )
            for name in arrays
        }
        fields = numeric_fields(arrays, settings, metadata)
        for y, x in np.ndindex(shape):
            observed = arrays["columnValid"][y, x] == 1

            def value(name):
                return (
                    int(arrays[name][y, x])
                    if observed and arrays[metadata[name]["validity"]][y, x] == 1
                    else None
                )

            expected = mapped_water_decision(
                value("effectiveSolidTopY"),
                value("oceanMask"),
                None,
                value("waterBodyKind"),
                value("inlandWaterY"),
                value("mappedWaterSurfaceY"),
                63,
                -64,
                320,
                inland_enabled=value("inlandWaterEnabled"),
            )
            self.assertEqual(expected.status, STATUS[int(fields.status[y, x])])
            self.assertEqual(
                expected.eligible_surface,
                int(fields.heads[y, x]) if np.isfinite(fields.heads[y, x]) else None,
            )
