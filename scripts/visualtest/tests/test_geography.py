"""Synthetic geographic classification and measurement contracts, not terrain baselines."""

import copy
import importlib.util
import json
import math
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree

SPEC = importlib.util.spec_from_file_location(
    "visualtest_geography", Path(__file__).resolve().parents[1] / "lib/geography.py"
)
geography = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(geography)


def bundle(root, width=5, depth=4, min_x=-3, min_z=-2):
    return {
        "root": Path(root),
        "width": width,
        "depth": depth,
        "bounds": {
            "minX": min_x,
            "minZ": min_z,
            "maxXExclusive": min_x + width,
            "maxZExclusive": min_z + depth,
        },
        "manifest": {
            "runId": "synthetic<&>",
            "region": {"zoom": 8},
            "world": {"earth_profile": {"seaLevel": 63}},
        },
        "sources": None,
        "columns": [
            {
                "x": x,
                "z": z,
                "groundY": 10 if x < -1 else 14,
                "waterTopY": None,
                "iceY": None,
                "surfaceWater": "dry-ground",
                "biomeId": "minecraft:plains",
            }
            for z in range(min_z, min_z + depth)
            for x in range(min_x, min_x + width)
        ],
    }


def rectangle(west, south, east, north):
    return [[west, south], [east, south], [east, north], [west, north], [west, south]]


def reference(path, polygons=None, **metadata):
    meta = {
        "name": "Synthetic land",
        "source": "synthetic test fixture",
        "version": "1",
        "uncertaintyMeters": 50,
        "coverageBounds": [-10, -10, 10, 10],
        **metadata,
    }
    document = {
        "type": "FeatureCollection",
        "visualtestReference": meta,
        "features": [
            {
                "type": "Feature",
                "properties": {},
                "geometry": {
                    "type": "MultiPolygon",
                    "coordinates": polygons
                    if polygons is not None
                    else [[rectangle(-5, -5, -0.0008, 5)]],
                },
            }
        ],
    }
    Path(path).write_text(json.dumps(document), encoding="utf-8")
    return Path(path)


class GeographyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_exact_negative_coordinate_step_and_threshold_boundaries(self):
        b = bundle(self.root)
        out = geography.analyze_geography(b, min_step=4, min_run=4)
        self.assertEqual(1, out["metrics"]["longDiscontinuityRuns"])
        lead = out["discontinuities"][0]
        self.assertEqual(
            ("x", -1, -2, 2),
            (lead["axis"], lead["boundary"], lead["runStart"], lead["runEndExclusive"]),
        )
        self.assertEqual(4, lead["lengthBlocks"])
        self.assertFalse(lead["chunkAligned"])
        self.assertEqual(
            0,
            geography.analyze_geography(b, min_step=5, min_run=4)["metrics"][
                "groundStepAtLeastThresholdPairs"
            ],
        )
        self.assertEqual(
            0,
            geography.analyze_geography(b, min_step=4, min_run=5)["metrics"][
                "longDiscontinuityRuns"
            ],
        )
        self.assertEqual("not-enabled", out["shoreline"]["status"])
        self.assertIsNone(out["metrics"]["dryOffshoreColumns"])

    def test_unknown_ground_splits_run_and_is_never_elevation_zero(self):
        b = bundle(self.root)
        b["columns"][7]["unknownGround"] = True
        b["columns"][7]["groundY"] = 999
        b["columns"][12]["groundY"] = None
        out = geography.analyze_geography(b, min_step=4, min_run=3)
        self.assertEqual(2, out["metrics"]["unknownGroundColumns"])
        self.assertEqual(4, out["metrics"]["maximumGroundStep"])
        self.assertEqual(0, out["metrics"]["longDiscontinuityRuns"])

    def test_structure_bbox_masks_both_shared_edge_endpoints(self):
        b = bundle(self.root)
        (self.root / "data").mkdir()
        (self.root / "data/structures.json").write_text(
            json.dumps(
                {
                    "starts": [
                        {
                            "id": "minecraft:shipwreck",
                            "bounds": {
                                "minX": -1,
                                "maxXInclusive": -1,
                                "minZ": -1,
                                "maxZInclusive": -1,
                                "maxYInclusive": -30,
                            },
                        }
                    ]
                }
            )
        )
        out = geography.analyze_geography(b, min_step=4, min_run=3)
        self.assertEqual(1, out["metrics"]["structureMaskedColumns"])
        self.assertEqual(0, out["metrics"]["longDiscontinuityRuns"])
        self.assertEqual("measured", out["structureExclusion"]["status"])

    def test_mapped_plateau_requires_known_profile_and_is_not_raw_zero(self):
        b = bundle(self.root)
        b["sources"] = [{"effectiveSolidTopY": 62}] * len(b["columns"])
        b["columns"][0]["waterTopY"] = 62
        out = geography.analyze_geography(b)
        self.assertEqual(20, out["metrics"]["mappedSeaLevelPlateauColumns"])
        self.assertEqual(19, out["metrics"]["mappedSeaLevelPlateauDryColumns"])
        self.assertNotIn("rawZeroColumns", out["metrics"])
        del b["manifest"]["world"]
        self.assertIsNone(
            geography.analyze_geography(b)["metrics"]["mappedSeaLevelPlateauColumns"]
        )

    def test_land_shore_uncertainty_and_dry_offshore_are_distinct(self):
        b = bundle(self.root, width=7, depth=1, min_z=0)
        out = geography.analyze_geography(
            b, shoreline=reference(self.root / "land.json"), shoreline_buffer_meters=100
        )
        self.assertEqual(
            ["land"] * 3 + ["uncertain"] + ["offshore"] * 3, out["shorelineClasses"]
        )
        self.assertEqual(3, out["metrics"]["dryOffshoreColumns"])
        self.assertEqual(1, out["metrics"]["dryOffshoreFraction"])
        self.assertEqual(1, out["metrics"]["uncertainReferenceColumns"])
        self.assertEqual(64, len(out["shoreline"]["reference"]["sha256"]))

    def test_ice_unknown_and_masks_are_not_counted_as_dry_offshore(self):
        b = bundle(self.root, width=7, depth=1, min_z=0)
        b["columns"][4]["iceY"] = 63
        b["columns"][5]["unknownGround"] = True
        out = geography.analyze_geography(
            b, shoreline=reference(self.root / "land.json"), shoreline_buffer_meters=100
        )
        self.assertEqual(2, out["metrics"]["referenceOffshoreColumns"])
        self.assertEqual(1, out["metrics"]["dryOffshoreColumns"])
        self.assertEqual(0.5, out["metrics"]["dryOffshoreFraction"])

    def test_polygon_holes_are_water_context_not_offshore_ocean(self):
        b = bundle(self.root, width=1, depth=1, min_x=0, min_z=0)
        path = reference(
            self.root / "land.json",
            [[rectangle(-5, -5, 5, 5), rectangle(-1, -1, 1, 1)]],
        )
        out = geography.analyze_geography(
            b, shoreline=path, shoreline_buffer_meters=100
        )
        self.assertEqual(["reference-water-hole"], out["shorelineClasses"])
        self.assertEqual(0, out["metrics"]["referenceOffshoreColumns"])
        self.assertIsNone(out["metrics"]["dryOffshoreFraction"])
        self.assertEqual(
            "land", geography._membership([[[-5, 5], [-1, 1]], [[-0.1, 0.1]]], 0)
        )

    def test_missing_zoom_does_not_invent_geographic_classification(self):
        b = bundle(self.root)
        del b["manifest"]["region"]["zoom"]
        out = geography.analyze_geography(
            b, shoreline=reference(self.root / "land.json")
        )
        self.assertEqual("unavailable", out["shoreline"]["status"])
        self.assertIsNone(out["metrics"]["dryOffshoreColumns"])

    def test_partial_coverage_is_unknown_and_its_edge_is_buffered(self):
        b = bundle(self.root, width=7, depth=1, min_z=0)
        path = reference(
            self.root / "land.json", coverageBounds=[-0.01, -0.01, 0.01, 0.01]
        )
        out = geography.analyze_geography(
            b, shoreline=path, shoreline_buffer_meters=100
        )
        self.assertEqual(4, out["shorelineClasses"].count("outside-coverage"))
        self.assertEqual(1, out["metrics"]["referenceOffshoreColumns"])

    def test_distance_guard_keeps_near_threshold_points_uncertain(self):
        b = bundle(self.root, width=1, depth=1, min_x=0, min_z=0)
        for distance, expected in ((110, "uncertain"), (130, "offshore")):
            edge = -math.degrees(distance / geography.EARTH_RADIUS_METERS)
            path = reference(self.root / "land.json", [[rectangle(-5, -5, edge, 5)]])
            out = geography.analyze_geography(
                b, shoreline=path, shoreline_buffer_meters=100
            )
            self.assertEqual([expected], out["shorelineClasses"])
            self.assertEqual(20, out["shoreline"]["distanceModelGuardMeters"])

    def test_out_of_projection_is_unavailable_without_overflow(self):
        b = bundle(self.root, width=1, depth=1, min_z=10**12)
        out = geography.analyze_geography(
            b, shoreline=reference(self.root / "land.json")
        )
        self.assertEqual("unavailable", out["shoreline"]["status"])
        self.assertIsNone(out["metrics"]["dryOffshoreColumns"])

    def test_antimeridian_proximity_is_uncertain_on_either_side(self):
        for x, land in (
            (32767, rectangle(-180, -1, -179.99, 1)),
            (-32767, rectangle(179.99, -1, 180, 1)),
        ):
            with self.subTest(x=x):
                b = bundle(self.root, width=1, depth=1, min_x=x, min_z=0)
                path = reference(
                    self.root / "dateline.json",
                    [[land]],
                    coverageBounds=[-180, -90, 180, 90],
                )
                out = geography.analyze_geography(
                    b, shoreline=path, shoreline_buffer_meters=1000
                )
                self.assertEqual(["uncertain"], out["shorelineClasses"])
                self.assertEqual(0, out["metrics"]["referenceOffshoreColumns"])
                self.assertIsNone(out["metrics"]["dryOffshoreFraction"])

    def test_antimeridian_guard_does_not_hide_distant_offshore_columns(self):
        b = bundle(self.root, width=1, depth=1, min_x=32765, min_z=0)
        path = reference(
            self.root / "dateline.json",
            [[rectangle(-180, -1, -179.99, 1)]],
            coverageBounds=[-180, -90, 180, 90],
        )
        out = geography.analyze_geography(
            b, shoreline=path, shoreline_buffer_meters=1000
        )
        self.assertEqual(["offshore"], out["shorelineClasses"])
        self.assertEqual(1, out["metrics"]["referenceOffshoreColumns"])

    def test_column_order_bounds_and_source_coverage_are_checked(self):
        b = bundle(self.root)
        b["columns"].reverse()
        with self.assertRaisesRegex(ValueError, "coordinate sequence"):
            geography.analyze_geography(b)
        b["columns"].reverse()
        b["sources"] = [{}]
        with self.assertRaisesRegex(ValueError, "every scored column"):
            geography.analyze_geography(b)

    def test_reference_metadata_and_safe_buffers_are_required(self):
        b = bundle(self.root)
        path = reference(self.root / "land.json")
        with self.assertRaisesRegex(ValueError, "uncertaintyMeters"):
            geography.analyze_geography(b, shoreline=path, shoreline_buffer_meters=49)
        doc = json.loads(path.read_text())
        del doc["visualtestReference"]["version"]
        path.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "version"):
            geography.analyze_geography(b, shoreline=path)

    def test_bad_geometry_and_nonfinite_parameters_are_rejected(self):
        b = bundle(self.root)
        for changes in (
            {"min_step": 0},
            {"min_run": True},
            {"shoreline_buffer_meters": float("nan")},
        ):
            with self.assertRaises(ValueError):
                geography.analyze_geography(b, **changes)
        path = reference(
            self.root / "land.json", [[[[179, -1], [-179, -1], [-179, 1], [179, -1]]]]
        )
        with self.assertRaisesRegex(ValueError, "antimeridian"):
            geography.analyze_geography(b, shoreline=path)

    def test_svg_is_self_contained_and_has_exact_coordinate_transect(self):
        b = bundle(self.root)
        before = copy.deepcopy(b)
        analysis = geography.analyze_geography(b, min_step=4, min_run=4)
        rendered = geography.geography_svg(b, analysis)
        root = ElementTree.fromstring(rendered)
        self.assertEqual(3, len(root.findall(".//{http://www.w3.org/2000/svg}image")))
        self.assertIn("data:image/png;base64,", rendered)
        self.assertIn("synthetic&lt;&amp;&gt;", rendered)
        self.assertEqual("x", analysis["transect"]["axis"])
        self.assertEqual(-1, analysis["transect"]["fixedCoordinate"])
        self.assertEqual(
            (-3, 1),
            (
                analysis["transect"]["samples"][0]["x"],
                analysis["transect"]["samples"][-1]["x"],
            ),
        )
        self.assertEqual(before, b)

    def test_south_facing_step_chooses_perpendicular_z_transect(self):
        b = bundle(self.root)
        for col in b["columns"]:
            col["groundY"] = 10 if col["z"] < 0 else 15
        analysis = geography.analyze_geography(b, min_step=5, min_run=5)
        self.assertEqual(
            ("z", 0),
            (
                analysis["discontinuities"][0]["axis"],
                analysis["discontinuities"][0]["boundary"],
            ),
        )
        self.assertEqual("z", analysis["transect"]["axis"])
        self.assertEqual(4, len(analysis["transect"]["samples"]))


if __name__ == "__main__":
    unittest.main()
