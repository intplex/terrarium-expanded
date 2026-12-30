"""Measure fluid components and select observed cave sight lines."""

from collections import defaultdict

from .bundle import WATER, _forward_neighbors, point


def fluid_components(bundle):
    """Join water-bearing intervals through shared voxel faces.

    Touching intervals in one column share a vertical face. Neighboring columns
    need overlapping voxel heights. Flowing and waterlogged cells are included
    as adjacency only: collision shapes and hydraulic passages are unmeasured.
    """
    # Nodes retain column index, inclusive bottom, exclusive top, and raw interval.
    nodes, by_column = [], defaultdict(list)
    for i, column in enumerate(bundle["columns"]):
        for interval in column["fluidIntervals"]:
            if interval["fluidId"] in WATER:
                a, b = interval["minY"], interval["maxYExclusive"]
                if a >= b:
                    raise ValueError("Invalid fluid interval")
                n = len(nodes)
                nodes.append((i, a, b, interval))
                by_column[i].append(n)
    parent = list(range(len(nodes)))

    def find(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[b] = a

    width = bundle["width"]
    for i, group in by_column.items():
        for j, a in enumerate(group):
            for c in group[j + 1 :]:
                if max(nodes[a][1], nodes[c][1]) <= min(nodes[a][2], nodes[c][2]):
                    union(a, c)  # adjacent intervals at same X/Z share a vertical face
        for k in _forward_neighbors(i, width, len(bundle["columns"])):
            for a in group:
                for c in by_column.get(k, []):
                    if max(nodes[a][1], nodes[c][1]) < min(nodes[a][2], nodes[c][2]):
                        union(a, c)  # horizontal adjacency requires a common voxel Y
    groups = defaultdict(list)
    for n in range(len(nodes)):
        groups[find(n)].append(nodes[n])
    components = []
    for group in groups.values():
        column_ids = {n[0] for n in group}
        points = [bundle["columns"][i] for i in column_ids]
        edge = any(
            c["x"] in (bundle["bounds"]["minX"], bundle["bounds"]["maxXExclusive"] - 1)
            or c["z"]
            in (bundle["bounds"]["minZ"], bundle["bounds"]["maxZExclusive"] - 1)
            for c in points
        )
        connected = any(
            bundle["columns"][i]["waterTopY"] is not None
            and low <= bundle["columns"][i]["waterTopY"] < high
            for i, low, high, _ in group
        )
        underground = [
            (i, low, high, f)
            for i, low, high, f in group
            if bundle["columns"][i]["groundY"] is not None
            and low < bundle["columns"][i]["groundY"]
        ]
        violations = []
        if bundle["sources"]:
            for i, low, high, interval in underground:
                ceiling = bundle["sources"][i]["permittedWaterCeilingY"]
                if high - 1 > ceiling:
                    violations.append(
                        {
                            **point(bundle["columns"][i], bundle["bounds"]),
                            "waterMaxY": high - 1,
                            "ceilingY": ceiling,
                            "source": interval["source"],
                            "waterlogged": interval["waterlogged"],
                        }
                    )
        components.append(
            {
                "waterVoxels": sum(high - low for _, low, high, _ in group),
                "columns": len(points),
                "minY": min(n[1] for n in group),
                "maxYExclusive": max(n[2] for n in group),
                "touchesDiagnosticEdge": edge,
                "boundaryInterpretation": (
                    "unresolved beyond diagnostic bounds"
                    if edge
                    else "water-bearing-cell adjacency contained; dry-passage and "
                    "hydraulic connectivity unobserved"
                ),
                "sharesCellAdjacencyWithSelectedSurfaceWater": connected,
                "undergroundWaterIntervals": len(underground),
                "sourceWaterVoxels": sum(
                    high - low for _, low, high, f in group if f["source"]
                ),
                "flowingWaterVoxels": sum(
                    high - low for _, low, high, f in group if not f["source"]
                ),
                "waterloggedVoxels": sum(
                    high - low for _, low, high, f in group if f["waterlogged"]
                ),
                "countUnit": (
                    "Minecraft block cells containing water, not a measurement "
                    "of liquid volume"
                ),
                "connectivityMeaning": (
                    "Adjacency only: waterlogged collision shapes, source/flowing"
                    " type semantics, "
                    "fluid height and permitted propagated head are not resolved;"
                    " this cannot prove"
                    " a hydraulic path"
                ),
                "ceilingExceedanceLeads": violations[:32],
                "ceilingExceedanceCount": len(violations),
                "representative": {
                    **point(
                        bundle["columns"][
                            underground[0][0] if underground else group[0][0]
                        ],
                        bundle["bounds"],
                    ),
                    "y": underground[0][1] if underground else group[0][1],
                },
            }
        )
    return sorted(
        components,
        key=lambda c: (c["undergroundWaterIntervals"], c["waterVoxels"]),
        reverse=True,
    )


def select_cave_boundary(bundle, mask, y):
    """Find an AIR camera with a measured horizontal ray toward plain water."""
    ("Choose a measured air eye cell with an unobstructed cardinal ray to plain water.")
    width, depth, bounds = bundle["width"], bundle["depth"], bundle["bounds"]
    halo = bundle["manifest"].get("region", {}).get("halo")
    best = None
    for i, cell in enumerate(mask):
        column = bundle["columns"][i]
        if cell != 0 or column["groundY"] is None or y >= column["groundY"]:
            continue
        u, v = i % width, i // width
        if halo and (
            column["x"] // 16 - 4 < halo["minX"] // 16
            or column["x"] // 16 + 4 > (halo["maxXExclusive"] - 1) // 16
            or column["z"] // 16 - 4 < halo["minZ"] // 16
            or column["z"] // 16 + 4 > (halo["maxZExclusive"] - 1) // 16
        ):
            continue
        local_air = sum(
            mask[z * width + x] == 0
            for z in range(max(0, v - 2), min(depth, v + 3))
            for x in range(max(0, u - 2), min(width, u + 3))
        )
        near_air = sum(
            mask[z * width + x] == 0
            for z in range(max(0, v - 1), min(depth, v + 2))
            for x in range(max(0, u - 1), min(width, u + 2))
        )
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for distance in range(1, 7):
                tx, tz = u + dx * distance, v + dz * distance
                if not (0 <= tx < width and 0 <= tz < depth):
                    break
                j = tz * width + tx
                if mask[j] == 0:
                    continue
                if mask[j] == 2 and distance >= 2:
                    target = bundle["columns"][j]
                    plain_water = any(
                        f["minY"] <= y < f["maxYExclusive"]
                        and f["fluidId"] in WATER
                        and f["blockId"] == "minecraft:water"
                        and not f["waterlogged"]
                        for f in target["fluidIntervals"]
                    )
                    if plain_water:
                        score = [local_air, near_air, -abs(distance - 4)]
                        if best is None or score > best["score"]:
                            best = {
                                "sliceY": y,
                                "snapshotTick": bundle["snapshotTick"],
                                "score": score,
                                "localAirCells5x5": local_air,
                                "localAirCells3x3": near_air,
                                "distanceBlocks": distance,
                                "cameraEye": {
                                    "x": column["x"] + 0.5,
                                    "y": y + 0.5,
                                    "z": column["z"] + 0.5,
                                },
                                "target": {
                                    "x": target["x"] + 0.5,
                                    "y": y + 0.5,
                                    "z": target["z"] + 0.5,
                                },
                                "cameraPixelBlock": point(column, bounds),
                                "targetPixelBlock": point(target, bounds),
                                "linePolicy": (
                                    "Cardinal horizontal ray: all intermediate "
                                    "snapshot cells are AIR; target is "
                                    "actual non-waterlogged minecraft:water, 2..6"
                                    " blocks away. Vertical room and "
                                    "later fluid state are not assumed."
                                ),
                            }
                # Non-air ends the ray, including rejected waterlogged targets.
                break
    return best


def select_section_boundary(bundle, mask, policy):
    """Find a downward AIR-to-water ray in the single full-height section."""
    """Use measured full-height X/Y section to place an air camera above plain water."""
    width = bundle["width"]
    min_y, max_y, section_z = (
        policy["sectionMinY"],
        policy["sectionMaxYExclusive"],
        policy["sectionZ"],
    )
    height = max_y - min_y
    if len(mask) != width * height or any(cell > 5 for cell in mask):
        raise ValueError("Invalid full-height vertical section mask")
    v = section_z - bundle["bounds"]["minZ"]
    if not 0 <= v < bundle["depth"]:
        raise ValueError("Vertical section falls outside measured columns")
    halo = bundle["manifest"].get("region", {}).get("halo")
    best = None
    for u in range(width):
        column = bundle["columns"][v * width + u]
        if halo and (
            column["x"] // 16 - 4 < halo["minX"] // 16
            or column["x"] // 16 + 4 > (halo["maxXExclusive"] - 1) // 16
            or section_z // 16 - 4 < halo["minZ"] // 16
            or section_z // 16 + 4 > (halo["maxZExclusive"] - 1) // 16
        ):
            continue
        for row in range(1, height):
            if mask[row * width + u] != 2:
                continue
            water_y = max_y - 1 - row
            plain_water = any(
                f["minY"] <= water_y < f["maxYExclusive"]
                and f["fluidId"] in WATER
                and f["blockId"] == "minecraft:water"
                and not f["waterlogged"]
                for f in column["fluidIntervals"]
            )
            if not plain_water:
                continue
            for distance in range(1, 7):
                camera_row = row - distance
                if camera_row < 0 or mask[camera_row * width + u] != 0:
                    break
                camera_y = max_y - 1 - camera_row
                if (
                    distance < 2
                    or column["groundY"] is None
                    or camera_y >= column["groundY"]
                ):
                    continue
                local_air = sum(
                    mask[r * width + x] == 0
                    for r in range(max(0, camera_row - 2), min(height, camera_row + 3))
                    for x in range(max(0, u - 2), min(width, u + 3))
                )
                near_air = sum(
                    mask[r * width + x] == 0
                    for r in range(max(0, camera_row - 1), min(height, camera_row + 2))
                    for x in range(max(0, u - 1), min(width, u + 2))
                )
                score = [local_air, near_air, -abs(distance - 4)]
                if best is None or score > best["score"]:
                    best = {
                        "viewSource": "vertical-section",
                        "sectionZ": section_z,
                        "snapshotTick": bundle["snapshotTick"],
                        "score": score,
                        "localAirCells5x5": local_air,
                        "localAirCells3x3": near_air,
                        "roomPlane": (
                            "X/Y at recorded sectionZ; adjacent Z room is unmeasured"
                        ),
                        "distanceBlocks": distance,
                        "cameraEye": {
                            "x": column["x"] + 0.5,
                            "y": camera_y + 0.5,
                            "z": section_z + 0.5,
                        },
                        "target": {
                            "x": column["x"] + 0.5,
                            "y": water_y + 0.5,
                            "z": section_z + 0.5,
                        },
                        "cameraPixelBlock": point(column, bundle["bounds"]),
                        "targetPixelBlock": point(column, bundle["bounds"]),
                        "linePolicy": (
                            "Vertical downward ray: all intermediate snapshot "
                            "cells are AIR; target is "
                            "actual non-waterlogged minecraft:water, 2..6 blocks "
                            "below the eye. Visibility "
                            "remains a hypothesis until a client image confirms "
                            "it; later fluid state may "
                            "differ."
                        ),
                    }
    return best


def select_air_chamber(bundle, mask, y):
    """Select roomy AIR context when no measured water-boundary view exists."""
    """Find useful cave context without claiming an air/water boundary exists."""
    width, depth, bounds = bundle["width"], bundle["depth"], bundle["bounds"]
    halo = bundle["manifest"].get("region", {}).get("halo")
    best = None
    for i, cell in enumerate(mask):
        column = bundle["columns"][i]
        if cell != 0 or column["groundY"] is None or y >= column["groundY"]:
            continue
        if halo and (
            column["x"] // 16 - 4 < halo["minX"] // 16
            or column["x"] // 16 + 4 > (halo["maxXExclusive"] - 1) // 16
            or column["z"] // 16 - 4 < halo["minZ"] // 16
            or column["z"] // 16 + 4 > (halo["maxZExclusive"] - 1) // 16
        ):
            continue
        u, v = i % width, i // width
        room = sum(
            mask[z * width + x] == 0
            for z in range(max(0, v - 2), min(depth, v + 3))
            for x in range(max(0, u - 2), min(width, u + 3))
        )
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for distance in range(1, 7):
                tx, tz = u + dx * distance, v + dz * distance
                if (
                    not (0 <= tx < width and 0 <= tz < depth)
                    or mask[tz * width + tx] != 0
                ):
                    break
                if distance < 2:
                    continue
                score = [room, distance]
                if best is None or score > best["score"]:
                    target = bundle["columns"][tz * width + tx]
                    best = {
                        "viewSource": "horizontal-slice-air-chamber",
                        "viewKind": "air-chamber-context",
                        "sliceY": y,
                        "snapshotTick": bundle["snapshotTick"],
                        "score": score,
                        "localAirCells5x5": room,
                        "distanceBlocks": distance,
                        "cameraEye": {
                            "x": column["x"] + 0.5,
                            "y": y + 0.5,
                            "z": column["z"] + 0.5,
                        },
                        "target": {
                            "x": target["x"] + 0.5,
                            "y": y + 0.5,
                            "z": target["z"] + 0.5,
                        },
                        "cameraPixelBlock": point(column, bounds),
                        "targetPixelBlock": point(target, bounds),
                        "linePolicy": (
                            "Camera, target and intervening horizontal slice "
                            "cells are measured AIR below "
                            "ground. This is cave context only; no air/water "
                            "boundary or hydraulic "
                            "connection is verified. Vertical clearance and later"
                            " fluid state remain "
                            "unmeasured."
                        ),
                    }
    return best
