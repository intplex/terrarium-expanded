"""Construct measured camera requests and validate linked capture receipts."""

import math
from pathlib import Path

from .bundle import read_json, sha256


def request_for(bundle, finding_id, column, target_y=None, camera_eye=None):
    """Build a feet-based camera request whose 9x9 footprint stays in the halo."""
    if column is None:
        return None
    underground = target_y is not None
    if underground:
        # The measured point is the center of an actual buried water/air cell.
        # Requests place player feet; put the spectator eye inside that cell.
        y = (camera_eye["y"] if camera_eye else target_y) - 1.62
    else:
        heights = [
            column.get(k)
            for k in ("visibleY", "groundY", "waterTopY")
            if column.get(k) is not None
        ]
        if not heights:
            return None
        y = max(heights) + 12
    camera_x, camera_z = column["x"] + 0.5, column["z"] + 0.5
    if camera_eye:
        camera_x, camera_z = camera_eye["x"], camera_eye["z"]
    region = bundle["manifest"].get("region", {})
    halo = region.get("halo")
    if halo:
        min_cx, max_cx = halo["minX"] // 16 + 4, (halo["maxXExclusive"] - 1) // 16 - 4
        min_cz, max_cz = halo["minZ"] // 16 + 4, (halo["maxZExclusive"] - 1) // 16 - 4
        if min_cx > max_cx or min_cz > max_cz:
            return None
        camera_x = max(min_cx * 16 + 0.5, min(camera_x, max_cx * 16 + 15.5))
        camera_z = max(min_cz * 16 + 0.5, min(camera_z, max_cz * 16 + 15.5))
    if not underground:
        target_y = column.get("waterTopY")
        if target_y is None:
            target_y = column.get("groundY")
        if target_y is None:
            target_y = y
    dx, dz = column["x"] + 0.5 - camera_x, column["z"] + 0.5 - camera_z
    yaw = math.degrees(math.atan2(-dx, dz)) if dx or dz else 180
    # Requested Y is player feet; standing spectator camera is 1.62 blocks above it.
    eye_y = camera_eye["y"] if camera_eye else target_y if underground else y + 1.62
    pitch = math.degrees(math.atan2(eye_y - target_y, math.hypot(dx, dz)))
    request = {
        "schemaVersion": 1,
        "requestId": finding_id,
        "parentRunId": bundle["manifest"]["runId"],
        "captureId": finding_id,
        "dimension": "minecraft:overworld",
        "position": {"x": camera_x, "y": y, "z": camera_z},
        "yaw": yaw,
        "pitch": pitch,
        "width": 1280,
        "height": 720,
        "reason": (
            f"Inspect measured target ({column['x']},{target_y},{column['z']}) "
            f"at north-up pixel ({column['x'] - bundle['bounds']['minX']},"
            f"{column['z'] - bundle['bounds']['minZ']}); camera clamped to retain "
            "the declared four-chunk footprint"
        ),
    }
    if underground:
        request["presentation"] = {"nightVision": True}
        request["reason"] += (
            "; target Y is cell center, requested Y is player feet, spectator eye "
            "offset=1.62; night vision is a recorded presentation control"
        )
    if camera_eye:
        request["reason"] += (
            f"; measured AIR camera eye=({camera_eye['x']},{camera_eye['y']},"
            f"{camera_eye['z']}) faces a separate measured target; intervening "
            f"diagnostic cells were AIR at snapshot tick {bundle['snapshotTick']}, "
            "later fluid state may differ"
        )
    return request


def link_receipt(bundle, receipt_path, expected_request):
    """Require a passed, verified image of the exact proposed parent and pose."""
    path = Path(receipt_path).resolve(strict=True)
    if not path.is_relative_to(bundle["root"] / "capture-sessions"):
        raise ValueError(
            "Receipt must belong to this parent's capture-sessions directory"
        )
    receipt = read_json(path)
    if (
        receipt["parentRunId"] != bundle["manifest"]["runId"]
        or receipt["status"] != "passed"
        or not receipt.get("terminal")
        or not receipt.get("imageWriteComplete")
    ):
        raise ValueError("Receipt is unsuccessful or belongs to another parent")
    if (
        path.name != "receipt.json"
        or path.parent.parent != bundle["root"] / "capture-sessions"
        or path.parent.name != receipt["captureSessionId"]
    ):
        raise ValueError("Receipt identity differs from its owning capture session")
    if expected_request is None:
        raise ValueError(
            "This finding has no measured coordinate/request to correlate with a "
            "capture"
        )
    requested, actual = receipt["requested"], receipt["actual"]
    if (
        requested["requestId"] != receipt["requestId"]
        or requested["captureId"] != receipt["captureId"]
    ):
        raise ValueError("Receipt request/capture correlation differs")
    if requested.get("presentation", {}) != expected_request.get("presentation", {}):
        raise ValueError(
            "Capture presentation differs from the selected finding request"
        )
    if (
        expected_request.get("presentation", {}).get("nightVision")
        and "nightVision" in actual
        and actual["nightVision"] is not True
    ):
        raise ValueError(
            "Actual night vision does not match the selected finding presentation"
        )
    for key in ("dimension", "width", "height"):
        if (
            requested[key] != expected_request[key]
            or actual[key] != expected_request[key]
        ):
            raise ValueError(
                "Capture dimension/resolution differs from the selected finding request"
            )
    for axis in ("x", "y", "z"):
        expected = expected_request["position"][axis]
        if not math.isclose(
            requested["position"][axis], expected, rel_tol=0, abs_tol=1e-6
        ) or not math.isclose(
            actual["position"][axis], expected, rel_tol=0, abs_tol=0.01
        ):
            raise ValueError(
                "Capture pose differs from the selected measured finding coordinate"
            )
    for angle in ("yaw", "pitch"):
        if (
            not math.isfinite(requested[angle])
            or not math.isfinite(actual[angle])
            or abs(math.remainder(requested[angle] - expected_request[angle], 360))
            > 0.01
            or abs(math.remainder(actual[angle] - expected_request[angle], 360)) > 0.01
        ):
            raise ValueError(
                "Capture orientation differs from the selected measured finding target"
            )
    image = (bundle["root"] / receipt["imagePath"]).resolve(strict=True)
    if not image.is_relative_to(path.parent) or sha256(image) != receipt["sha256"]:
        raise ValueError(
            "Capture image escaped its session or differs from receipt hash"
        )
    return {
        "path": path.relative_to(bundle["root"]).as_posix(),
        "sha256": sha256(path),
        "requestId": receipt["requestId"],
        "captureSessionId": receipt["captureSessionId"],
        "captureId": receipt["captureId"],
        "status": receipt["status"],
        "usefulness": receipt.get("usefulness"),
        "renderedCamera": receipt.get("renderedCamera"),
        "actual": receipt.get("actual"),
        "imagePath": receipt["imagePath"],
        "imageSha256": receipt["sha256"],
    }
