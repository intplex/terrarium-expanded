"""Measured camera requests and exact retained capture correlation."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from visualtest.analysis.investigation import bundle as bundle_reader
from visualtest.analysis.investigation import capture
from visualtest.tests.support.investigation import bundle


class InvestigationCaptureTests(unittest.TestCase):
    def test_measured_pose_uses_absolute_negative_coordinate(self):
        b = bundle()
        p = capture.request_for(b, "review-1", b["columns"][0])
        self.assertEqual({"x": -0.5, "y": 22, "z": -0.5}, p["position"])
        self.assertEqual("example", p["parentRunId"])

    def test_camera_keeps_radius_four_inside_generated_halo(self):
        b = bundle(256, 256)
        b["manifest"]["region"]["halo"] = {
            "minX": -48,
            "minZ": -48,
            "maxXExclusive": 288,
            "maxZExclusive": 288,
        }
        p = capture.request_for(b, "review-1", b["columns"][0])
        self.assertGreaterEqual(p["position"]["x"] // 16 - 4, -3)
        self.assertGreaterEqual(p["position"]["z"] // 16 - 4, -3)
        self.assertIn("target (-1,10,-1)", p["reason"])

    def test_empty_ground_does_not_invent_camera_height(self):
        b = bundle()
        b["columns"][0].update(groundY=None, visibleY=None)
        self.assertIsNone(capture.request_for(b, "review-1", b["columns"][0]))

    def test_receipt_requires_same_measured_pose_and_actual_capture(self):
        b = bundle()
        expected = capture.request_for(b, "finding-2", b["columns"][0])
        with tempfile.TemporaryDirectory() as temp:
            b["root"] = Path(temp)
            directory = b["root"] / "capture-sessions/view-1"
            directory.mkdir(parents=True)
            image = directory / "view.png"
            image.write_bytes(b"test-image-bytes-hashed")
            requested = copy.deepcopy(expected)
            requested.update(requestId="view-1", captureId="view")
            actual = {
                key: copy.deepcopy(expected[key])
                for key in ("position", "yaw", "pitch", "dimension", "width", "height")
            }
            receipt = {
                "parentRunId": "example",
                "status": "passed",
                "terminal": True,
                "imageWriteComplete": True,
                "captureSessionId": "view-1",
                "requestId": "view-1",
                "captureId": "view",
                "requested": requested,
                "actual": actual,
                "imagePath": "capture-sessions/view-1/view.png",
                "sha256": bundle_reader.sha256(image),
            }
            path = directory / "receipt.json"
            path.write_text(json.dumps(receipt), encoding="utf-8")
            self.assertEqual(
                "view-1", capture.link_receipt(b, path, expected)["requestId"]
            )
            receipt["actual"]["position"]["x"] = 50
            path.write_text(json.dumps(receipt), encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError, "selected measured finding coordinate"
            ):
                capture.link_receipt(b, path, expected)
            receipt["actual"]["position"]["x"] = expected["position"]["x"]
            receipt["requested"]["position"]["z"] = expected["position"]["z"]
            expected["presentation"] = {"nightVision": True}
            path.write_text(json.dumps(receipt), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Capture presentation differs"):
                capture.link_receipt(b, path, expected)
            receipt["requested"]["presentation"] = {"nightVision": True}
            receipt["actual"]["nightVision"] = True
            path.write_text(json.dumps(receipt), encoding="utf-8")
            self.assertEqual(
                "view-1", capture.link_receipt(b, path, expected)["requestId"]
            )
            receipt["actual"]["nightVision"] = False
            path.write_text(json.dumps(receipt), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Actual night vision"):
                capture.link_receipt(b, path, expected)
            receipt["actual"]["nightVision"] = True
            receipt["actual"]["position"]["x"] = expected["position"]["x"]
            receipt["requested"]["position"]["z"] = 50
            path.write_text(json.dumps(receipt), encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError, "selected measured finding coordinate"
            ):
                capture.link_receipt(b, path, expected)
