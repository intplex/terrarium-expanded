"""Fluid-cell adjacency and observed cave sight-line selection."""

import unittest

from visualtest.analysis.investigation import capture, cave_geometry, presentation
from visualtest.tests.support.investigation import bundle, water


class CaveInvestigationTests(unittest.TestCase):
    def test_water_interval_vertical_join_preserves_source_counts(self):
        b = bundle()
        b["columns"][4]["fluidIntervals"] = [water(1, 3), water(3, 5, False)]
        components = cave_geometry.fluid_components(b)
        self.assertEqual(1, len(components))
        self.assertEqual(4, components[0]["waterVoxels"])
        self.assertEqual(2, components[0]["sourceWaterVoxels"])
        self.assertEqual(2, components[0]["flowingWaterVoxels"])
        self.assertFalse(components[0]["touchesDiagnosticEdge"])
        self.assertIn("dry-passage", components[0]["boundaryInterpretation"])

    def test_horizontal_diagonal_intervals_do_not_connect(self):
        b = bundle()
        b["columns"][3]["fluidIntervals"] = [water(1, 3)]
        b["columns"][4]["fluidIntervals"] = [water(3, 5)]
        self.assertEqual(2, len(cave_geometry.fluid_components(b)))
        b["columns"][4]["fluidIntervals"] = [water(2, 5)]
        self.assertEqual(1, len(cave_geometry.fluid_components(b)))

    def test_boundary_components_are_unresolved(self):
        b = bundle()
        b["columns"][0]["fluidIntervals"] = [water(1, 3)]
        c = cave_geometry.fluid_components(b)[0]
        self.assertTrue(c["touchesDiagnosticEdge"])
        self.assertIn("unresolved", c["boundaryInterpretation"])

    def test_source_ceiling_is_separate_from_generated_water(self):
        b = bundle()
        b["columns"][4]["fluidIntervals"] = [water(2, 7)]
        b["sources"] = [{"permittedWaterCeilingY": 5} for _ in b["columns"]]
        c = cave_geometry.fluid_components(b)[0]
        self.assertEqual(1, c["ceilingExceedanceCount"])
        self.assertEqual(6, c["ceilingExceedanceLeads"][0]["waterMaxY"])

    def test_surface_connection_is_measured_water_path(self):
        b = bundle()
        b["columns"][3]["waterTopY"] = 4
        b["columns"][3]["fluidIntervals"] = [water(2, 5)]
        b["columns"][4]["fluidIntervals"] = [water(2, 3)]
        self.assertTrue(
            cave_geometry.fluid_components(b)[0][
                "sharesCellAdjacencyWithSelectedSurfaceWater"
            ]
        )

    def test_waterlogged_bridge_is_only_cell_adjacency(self):
        b = bundle()
        for i in (3, 4, 5):
            b["columns"][i]["fluidIntervals"] = [water(2, 4, waterlogged=i == 4)]
        c = cave_geometry.fluid_components(b)[0]
        self.assertEqual(2, c["waterloggedVoxels"])
        self.assertIn("cannot prove a hydraulic path", c["connectivityMeaning"])
        self.assertNotIn("connectedToSelectedSurfaceWater", c)

    def test_cave_summary_limits_boundary_and_hydraulic_interpretation(self):
        summary = presentation.measured_summary(
            "cave",
            {
                "waterComponentCount": 211,
                "undergroundWaterComponentCount": 205,
                "undergroundWaterIntervalCount": 999,
                "diagnosticEdgeComponentCount": 17,
            },
        )
        self.assertIn("211 water-bearing-cell", summary)
        self.assertIn("205 with 999 buried-water", summary)
        self.assertIn("17 component(s) touch diagnostic edges", summary)
        self.assertIn("does not prove a hydraulic path", summary)

    def test_cave_request_aims_at_buried_target_y(self):
        b = bundle()
        b["columns"][0]["waterTopY"] = 62
        request = capture.request_for(b, "review-1", b["columns"][0], -31.5)
        self.assertIn("target (-1,-31.5,-1)", request["reason"])
        self.assertAlmostEqual(-31.5, request["position"]["y"] + 1.62)
        self.assertEqual(0, request["pitch"])
        self.assertEqual({"nightVision": True}, request["presentation"])

    def test_boundary_camera_prefers_room_air_and_faces_separate_measured_water(self):
        b = bundle(15, 15)
        mask = bytearray([1] * 225)
        for v in range(4, 10):
            for u in range(4, 10):
                mask[v * 15 + u] = 0
        target_index = 6 * 15 + 10
        mask[target_index] = 2
        b["columns"][target_index]["fluidIntervals"] = [water(0, 1)]
        mask[16] = 2  # Isolated water must not become the preferred camera cell.
        b["columns"][16]["fluidIntervals"] = [water(0, 1)]
        selected = cave_geometry.select_cave_boundary(b, mask, 0)
        self.assertGreaterEqual(selected["localAirCells5x5"], 20)
        self.assertGreaterEqual(selected["distanceBlocks"], 2)
        self.assertLessEqual(selected["distanceBlocks"], 6)
        self.assertNotEqual(selected["cameraEye"], selected["target"])
        p = selected["cameraPixelBlock"]
        self.assertEqual(0, mask[p["v"] * 15 + p["u"]])
        request = capture.request_for(
            b, "cave-boundary", b["columns"][target_index], 0.5, selected["cameraEye"]
        )
        self.assertAlmostEqual(0.5, request["position"]["y"] + 1.62)
        self.assertEqual(0, request["pitch"])
        self.assertEqual(-90, request["yaw"])
        self.assertEqual(selected["cameraEye"]["x"], request["position"]["x"])
        self.assertIn("separate measured target", request["reason"])
        b["columns"][target_index]["fluidIntervals"][0]["waterlogged"] = True
        self.assertIsNone(cave_geometry.select_cave_boundary(b, mask, 0))

    def test_full_height_section_finds_air_eye_above_water_and_rejects_solid_roof(self):
        b = bundle(15, 15)
        policy = {"sectionMinY": -4, "sectionMaxYExclusive": 12, "sectionZ": 6}
        mask = bytearray([1] * (15 * 16))
        for row in range(4, 10):
            for u in range(4, 10):
                mask[row * 15 + u] = 0
        water_row, u = 10, 6
        mask[water_row * 15 + u] = 2
        target_column = b["columns"][(6 - b["bounds"]["minZ"]) * 15 + u]
        target_column["fluidIntervals"] = [water(1, 2)]
        selected = cave_geometry.select_section_boundary(b, mask, policy)
        self.assertEqual("vertical-section", selected["viewSource"])
        self.assertGreaterEqual(selected["localAirCells5x5"], 20)
        self.assertEqual(1.5, selected["target"]["y"])
        self.assertGreater(selected["cameraEye"]["y"], selected["target"]["y"])
        request = capture.request_for(
            b,
            "section-boundary",
            target_column,
            selected["target"]["y"],
            selected["cameraEye"],
        )
        self.assertEqual(90, request["pitch"])
        self.assertAlmostEqual(
            selected["cameraEye"]["y"], request["position"]["y"] + 1.62
        )
        mask[(water_row - 1) * 15 + u] = 1
        self.assertIsNone(cave_geometry.select_section_boundary(b, mask, policy))

    def test_air_chamber_fallback_maximizes_room_without_inventing_water_boundary(self):
        b = bundle(15, 15)
        mask = bytearray([1] * 225)
        for v in range(3, 12):
            for u in range(3, 12):
                mask[v * 15 + u] = 0
        selected = cave_geometry.select_air_chamber(b, mask, 0)
        self.assertEqual(25, selected["localAirCells5x5"])
        self.assertEqual("air-chamber-context", selected["viewKind"])
        self.assertIn("no air/water boundary", selected["linePolicy"])
        p = selected["targetPixelBlock"]
        request = capture.request_for(
            b,
            "chamber-context",
            b["columns"][p["v"] * 15 + p["u"]],
            selected["target"]["y"],
            selected["cameraEye"],
        )
        self.assertEqual(0, request["pitch"])
        self.assertNotEqual(selected["cameraEye"], selected["target"])
