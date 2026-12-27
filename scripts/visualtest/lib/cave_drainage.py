"""Bounded offline geometric cave paths; neither flow nor generation attribution."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from html import escape
import json
import math
from pathlib import Path
import zlib

from preview_bundle import (
    REGISTRY_ID,
    _finite_tree,
    _reject_constant,
    _unique_object,
    block_bounds,
    digest,
    filesystem_path,
    integer,
)

POLICY_VERSION = "cave-drainage-geometric-v1"
MAX_VOXELS = 4_194_304
MAX_QUEUE_BYTES = 128 * 1024 * 1024
MAX_DECODED_BYTES = 320 * 1024 * 1024
MAX_COMPRESSED_BYTES = 128 * 1024 * 1024
MAX_PATHS = 16
MAX_PATH_STEPS = 8192
UNKNOWN = 65535
NO_HEAD = -(1 << 31)
CATEGORIES = {"air", "plain-water", "waterlogged", "other-fluid", "solid", "uncertain"}
COLLISIONS = {"empty", "full", "partial", "unknown"}
COLORS = {
    "air": "#e8f0f3",
    "plain-water": "#428bd1",
    "waterlogged": "#687e9b",
    "other-fluid": "#ee8b36",
    "solid": "#766f63",
    "uncertain": "#d79bdb",
    "unobserved": "#fff",
}


def preflight(bounds, halo_chunks, min_y, max_y_exclusive):
    """Freeze worst-case volume/queue/JSON budgets before world generation."""
    bounds = block_bounds(bounds)
    halo = integer(halo_chunks, "cave halo chunks", 0, 8)
    lo = integer(min_y, "cave minimum Y", -32768, 32767)
    hi = integer(max_y_exclusive, "cave maximum Y", lo + 1, 32768)
    if hi - lo > 4096:
        raise ValueError("Cave dimension height exceeds the supported 4096-block limit")
    observed = {}
    for axis in ("X", "Z"):
        observed[f"min{axis}"] = (bounds[f"min{axis}"] // 16 - halo) * 16
        observed[f"max{axis}Exclusive"] = (
            (bounds[f"max{axis}Exclusive"] - 1) // 16 + 1 + halo
        ) * 16
    columns = (observed["maxXExclusive"] - observed["minX"]) * (
        observed["maxZExclusive"] - observed["minZ"]
    )
    voxels = columns * (hi - lo)
    queue_bytes = voxels * 32
    decoded_bytes = voxels * 64 + columns * 1024
    if (
        voxels > MAX_VOXELS
        or queue_bytes > MAX_QUEUE_BYTES
        or decoded_bytes > MAX_DECODED_BYTES
    ):
        side = max(1, int(math.sqrt(MAX_VOXELS // (hi - lo))) - 32 * halo - 32)
        suggestion = [
            bounds["minX"],
            bounds["minZ"],
            min(bounds["maxXExclusive"], bounds["minX"] + side),
            min(bounds["maxZExclusive"], bounds["minZ"] + side),
        ]
        raise ValueError(
            f"Cave volume exceeds its pre-generation budget: {voxels} voxels, {queue_bytes} queue bytes, {decoded_bytes} decoded bytes. "
            "Try a smaller rectangle --block-bounds "
            + " ".join(map(str, suggestion))
            + "; reduce --halo-chunks if the halo alone exceeds the budget."
        )
    return {
        "blockBounds": bounds,
        "observedBounds": observed,
        "haloChunks": halo,
        "minY": lo,
        "maxYExclusive": hi,
        "voxelCount": voxels,
        "columnCount": columns,
        "estimatedQueueBytes": queue_bytes,
        "estimatedDecodedBytes": decoded_bytes,
        "limits": {
            "maxVoxels": MAX_VOXELS,
            "maxQueueBytes": MAX_QUEUE_BYTES,
            "maxDecodedBytes": MAX_DECODED_BYTES,
            "maxCompressedBytes": MAX_COMPRESSED_BYTES,
        },
    }


def _inside(bounds, x, z):
    return (
        bounds["minX"] <= x < bounds["maxXExclusive"]
        and bounds["minZ"] <= z < bounds["maxZExclusive"]
    )


@dataclass
class Volume:
    metadata: dict
    columns: list
    cells: array
    decoded_bytes: int = 0

    @property
    def height(self):
        return self.metadata["maxYExclusive"] - self.metadata["minY"]

    @property
    def width(self):
        b = self.metadata["observedBounds"]
        return b["maxXExclusive"] - b["minX"]

    def index(self, x, y, z):
        b = self.metadata["observedBounds"]
        if (
            not _inside(b, x, z)
            or not self.metadata["minY"] <= y < self.metadata["maxYExclusive"]
        ):
            return None
        return (
            ((z - b["minZ"]) * self.width + x - b["minX"]) * self.height
            + y
            - self.metadata["minY"]
        )

    def coordinate(self, index):
        column, y = divmod(index, self.height)
        z, x = divmod(column, self.width)
        b = self.metadata["observedBounds"]
        return x + b["minX"], y + self.metadata["minY"], z + b["minZ"]

    def cell(self, index):
        code = self.cells[index]
        return None if code == UNKNOWN else self.metadata["palette"][code]

    def column(self, index):
        return self.columns[index // self.height]


def decode_volume(document):
    """Validate runs and expand palette indexes into compact bounded arrays."""
    if (
        not isinstance(document, dict)
        or type(document.get("schemaVersion")) is not int
        or document["schemaVersion"] != 1
        or document.get("kind") != "cave-volume-v1"
        or document.get("policyVersion") != "cave-volume-v1"
    ):
        raise ValueError("Expected a cave-volume-v1 observation")
    budget = preflight(
        document.get("blockBounds"),
        document.get("haloChunks"),
        document.get("minY"),
        document.get("maxYExclusive"),
    )
    if document.get("observedBounds") != budget["observedBounds"]:
        raise ValueError("Cave observed bounds differ from the declared chunk halo")
    for name in ("tick", "gameTime"):
        integer(document.get(name), f"cave {name}", 0, (1 << 63) - 1)
    palette = document.get("palette")
    if not isinstance(palette, list) or not 1 <= len(palette) < UNKNOWN:
        raise ValueError("Cave palette must contain 1..65534 entries")
    for item in palette:
        if not isinstance(item, dict) or item.get("category") not in CATEGORIES:
            raise ValueError("Invalid cave palette category")
        if not isinstance(item.get("blockId"), str) or not REGISTRY_ID.fullmatch(
            item["blockId"]
        ):
            raise ValueError("Cave palette requires a registered block ID")
        if (
            not isinstance(item.get("state"), (str, dict))
            or len(json.dumps(item["state"])) > 8192
        ):
            raise ValueError("Invalid cave block state evidence")
        if (
            item.get("collision") not in COLLISIONS
            or type(item.get("source")) is not bool
        ):
            raise ValueError("Cave palette lacks collision/source evidence")
        integer(item.get("amount"), "cave fluid amount", 0, 8)
        if not isinstance(item.get("fluidId"), str) or not REGISTRY_ID.fullmatch(
            item["fluidId"]
        ):
            raise ValueError("Cave palette requires a registered fluid ID")
        fluid = item["fluidId"]
        if fluid == "minecraft:empty" and (item["amount"] != 0 or item["source"]):
            raise ValueError("Empty cave fluid has a source or nonzero amount")
        if item["category"] == "air" and (
            fluid != "minecraft:empty"
            or item["collision"] != "empty"
            or item["blockId"]
            not in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air")
        ):
            raise ValueError(
                "Cave air category contradicts block/fluid/collision evidence"
            )
        if item["category"] == "plain-water" and (
            item["blockId"] != "minecraft:water"
            or fluid not in ("minecraft:water", "minecraft:flowing_water")
            or item["amount"] == 0
            or item["collision"] != "empty"
        ):
            raise ValueError(
                "Cave plain-water category contradicts block/fluid/collision evidence"
            )
        if item["source"] and item["amount"] != 8:
            raise ValueError("Cave source fluid must retain its full amount")
    raw_columns = document.get("columns")
    if not isinstance(raw_columns, list) or len(raw_columns) > budget["columnCount"]:
        raise ValueError("Cave volume has too many columns")
    metadata = {key: value for key, value in document.items() if key != "columns"}
    columns = [None] * budget["columnCount"]
    cells = array("H", [UNKNOWN]) * budget["voxelCount"]
    volume = Volume(metadata, columns, cells)
    last_column = -1
    for raw in raw_columns:
        if not isinstance(raw, dict):
            raise ValueError("Invalid cave column")
        x = integer(raw.get("x"), "cave column X", -(1 << 31), (1 << 31) - 1)
        z = integer(raw.get("z"), "cave column Z", -(1 << 31), (1 << 31) - 1)
        index = volume.index(x, metadata["minY"], z)
        if index is None or index // volume.height <= last_column:
            raise ValueError(
                "Cave columns must be unique, ordered and within the observed bounds"
            )
        last_column = index // volume.height
        for name in ("terrainY", "effectiveSolidTopY", "permittedWaterCeilingY"):
            integer(raw.get(name), f"cave {name}", -(1 << 31), (1 << 31) - 1)
        for name in ("mappedWaterSurfaceY", "inlandWaterY"):
            if raw.get(name) is not None:
                integer(raw[name], f"cave {name}", -(1 << 31), (1 << 31) - 1)
        for name in ("oceanMask", "inlandWaterInterior", "waterDataComplete"):
            if type(raw.get(name)) is not bool:
                raise ValueError(f"Cave column requires boolean {name}")
        if raw.get("waterBodyKind") not in ("NONE", "LAKE", "RIVER"):
            raise ValueError("Invalid cave water body kind")
        mapped = raw.get("mappedWaterSurfaceY")
        expected_ceiling = (
            mapped
            if mapped is not None
            and metadata["minY"] <= mapped < metadata["maxYExclusive"]
            else raw["effectiveSolidTopY"]
        )
        if raw["permittedWaterCeilingY"] != expected_ceiling:
            raise ValueError(
                "Cave local ceiling differs from retained mapped-water policy"
            )
        runs = raw.get("runs")
        if not isinstance(runs, list) or not 1 <= len(runs) <= volume.height:
            raise ValueError("Cave column requires bounded full-height vertical runs")
        next_y = metadata["minY"]
        for run in runs:
            if not isinstance(run, list) or len(run) != 3:
                raise ValueError("Cave runs require [minY,maxYExclusive,paletteIndex]")
            lo = integer(run[0], "cave run minimum", next_y, next_y)
            hi = integer(run[1], "cave run maximum", lo + 1, metadata["maxYExclusive"])
            code = integer(run[2], "cave palette index", 0, len(palette) - 1)
            start = index + lo - metadata["minY"]
            cells[start : start + hi - lo] = array("H", [code]) * (hi - lo)
            next_y = hi
        if next_y != metadata["maxYExclusive"]:
            raise ValueError(
                "Cave runs do not cover the complete observed vertical interval"
            )
        columns[last_column] = {
            key: value for key, value in raw.items() if key != "runs"
        }
    return volume


def load_volume(
    path, *, expected_sha256=None, expected_bounds=None, expected_tick=None
):
    """Decode exactly one bounded gzip stream, with strict JSON and run checks."""
    path = Path(path)
    if expected_sha256 is not None and digest(path) != expected_sha256:
        raise ValueError("Cave voxel compressed SHA-256 differs")
    if filesystem_path(path).stat().st_size > MAX_COMPRESSED_BYTES:
        raise ValueError("Cave compressed voxel evidence exceeds its byte budget")
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    content = bytearray()
    with filesystem_path(path).open("rb") as stream:
        while data := stream.read(1024 * 1024):
            content.extend(
                decoder.decompress(data, MAX_DECODED_BYTES - len(content) + 1)
            )
            if len(content) > MAX_DECODED_BYTES or decoder.unconsumed_tail:
                raise ValueError("Cave decoded voxel evidence exceeds its byte budget")
            if decoder.unused_data:
                raise ValueError("Cave evidence must contain exactly one gzip stream")
    if not decoder.eof:
        raise ValueError("Cave voxel gzip stream is incomplete")
    document = json.loads(
        content, parse_constant=_reject_constant, object_pairs_hook=_unique_object
    )
    _finite_tree(document)
    volume = decode_volume(document)
    volume.decoded_bytes = len(content)
    if (
        expected_bounds is not None
        and volume.metadata["blockBounds"] != expected_bounds
    ):
        raise ValueError("Cave voxel interior bounds differ from the request")
    if expected_tick is not None and volume.metadata["tick"] != expected_tick:
        raise ValueError("Cave voxel tick differs from the observation receipt")
    return volume


def _passable(cell):
    return (
        cell is not None
        and cell["category"] in ("air", "plain-water")
        and cell["collision"] == "empty"
    )


def _ambiguous(cell):
    return cell is not None and (
        cell["category"] == "uncertain"
        or (
            cell["category"] in ("air", "plain-water", "solid")
            and cell["collision"] in ("partial", "unknown")
        )
    )


def _head(volume, index, carried):
    column = volume.column(index)
    mapped = column["mappedWaterSurfaceY"]
    if (
        mapped is not None
        and volume.metadata["minY"] <= mapped < volume.metadata["maxYExclusive"]
    ):
        carried = min(carried, mapped)
    return carried, min(carried, column["permittedWaterCeilingY"])


def _source_column_connected(volume, x, z, lower, upper):
    for y in range(lower, upper + 1):
        index = volume.index(x, y, z)
        cell = None if index is None else volume.cell(index)
        if cell is None or not _passable(cell) or cell["category"] != "plain-water":
            return False
    return True


def _neighbors(volume, index):
    x, y, z = volume.coordinate(index)
    for dx, dy, dz in (
        (-1, 0, 0),
        (1, 0, 0),
        (0, -1, 0),
        (0, 1, 0),
        (0, 0, -1),
        (0, 0, 1),
    ):
        coordinate = x + dx, y + dy, z + dz
        yield volume.index(*coordinate), coordinate


class _Queue:
    """One slot per voxel, including repeated greatest-head improvements."""

    def __init__(self, count):
        self.items = array("i", [0]) * count
        self.queued = bytearray(count)
        self.first = self.last = self.count = 0

    def push(self, index):
        if not self.queued[index]:
            self.items[self.last] = index
            self.last = (self.last + 1) % len(self.items)
            self.count += 1
            self.queued[index] = 1

    def pop(self):
        index = self.items[self.first]
        self.first = (self.first + 1) % len(self.items)
        self.count -= 1
        self.queued[index] = 0
        return index

    def clear(self):
        while self.count:
            self.pop()


def _chain(predecessors, index):
    result = []
    while index >= 0:
        if len(result) >= MAX_PATH_STEPS:
            return None
        result.append(index)
        index = predecessors[index]
    result.reverse()
    return result


def _crossings(steps):
    result = []
    for i, (before, after) in enumerate(zip(steps, steps[1:]), 1):
        for axis in ("x", "z"):
            if before[axis] // 16 != after[axis] // 16:
                result.append(
                    {
                        "fromStep": i - 1,
                        "toStep": i,
                        "axis": axis.upper(),
                        "plane": max(before[axis], after[axis]),
                        "fromChunk": [before["x"] // 16, before["z"] // 16],
                        "toChunk": [after["x"] // 16, after["z"] // 16],
                    }
                )
    return result


def _path(volume, indexes, source, bed, identifier):
    head = source["initialHeadY"]
    steps = []
    for index in indexes:
        x, y, z = volume.coordinate(index)
        head, permitted = _head(volume, index, head)
        cell = volume.cell(index)
        steps.append(
            {
                "x": x,
                "y": y,
                "z": z,
                "carriedHeadY": head,
                "localCeilingY": volume.column(index)["permittedWaterCeilingY"],
                "highestPermittedY": permitted,
                "category": cell["category"],
                "blockId": cell["blockId"],
            }
        )
    return {
        "id": identifier,
        "source": source,
        "bed": bed,
        "cavity": {key: steps[-1][key] for key in ("x", "y", "z")},
        "steps": steps,
        "chunkCrossings": _crossings(steps),
    }


def replay_path(volume, path):
    """Independently replay all coordinates, heads and crossed chunk planes."""
    steps = path.get("steps")
    if not isinstance(steps, list) or not 2 <= len(steps) <= MAX_PATH_STEPS:
        raise ValueError("Cave route has an invalid step count")
    source = path["source"]
    bed = path["bed"]
    if not _inside(volume.metadata["blockBounds"], bed["x"], bed["z"]):
        raise ValueError("Cave route bed is outside scored interior columns")
    bed_index = volume.index(bed["x"], bed["y"], bed["z"])
    if bed_index is None or volume.column(bed_index) is None:
        raise ValueError("Cave route bed is unobserved")
    bed_column = volume.column(bed_index)
    if (
        bed["y"] != bed_column["effectiveSolidTopY"]
        or bed_column["mappedWaterSurfaceY"] is None
    ):
        raise ValueError("Cave route bed differs from its retained mapped bed")
    root = steps[0]
    if any(root[key] != source[key] for key in ("x", "y", "z")):
        raise ValueError("Cave route does not start at its observed water source")
    source_index = volume.index(source["x"], source["y"], source["z"])
    surface_index = volume.index(source["x"], source["observedSurfaceY"], source["z"])
    if source_index is None or surface_index is None:
        raise ValueError("Cave source lies outside observations")
    for index in (source_index, surface_index):
        cell = volume.cell(index)
        if (
            not _passable(cell)
            or cell["category"] != "plain-water"
            or (index == surface_index and not cell["source"])
        ):
            raise ValueError("Cave route source is not observed plain source water")
    above = volume.index(source["x"], source["observedSurfaceY"] + 1, source["z"])
    if (
        above is None
        or not _passable(volume.cell(above))
        or volume.cell(above)["category"] != "air"
    ):
        raise ValueError("Cave route source has no observed air above the surface")
    column = volume.column(source_index)
    mapped = column["mappedWaterSurfaceY"]
    if (
        mapped is None
        or source.get("mappedHeadY") != mapped
        or source["initialHeadY"] != min(source["observedSurfaceY"], mapped)
        or source["y"] != source["initialHeadY"]
        or source["y"] <= column["effectiveSolidTopY"]
        or source["y"] < bed["y"]
    ):
        raise ValueError(
            "Cave source head was not capped by observed and mapped surfaces"
        )
    if not _source_column_connected(
        volume, source["x"], source["z"], source["y"], source["observedSurfaceY"]
    ):
        raise ValueError(
            "Cave capped source is disconnected from the observed water surface"
        )
    head = source["initialHeadY"]
    seen = set()
    bed_seen = False
    for i, step in enumerate(steps):
        coordinate = tuple(step[key] for key in ("x", "y", "z"))
        if coordinate in seen:
            raise ValueError("Cave route repeats a voxel")
        seen.add(coordinate)
        index = volume.index(*coordinate)
        if (
            index is None
            or not _passable(volume.cell(index))
            or not volume.column(index)["waterDataComplete"]
        ):
            raise ValueError("Cave route crosses an unobserved or impermeable voxel")
        if (
            i
            and sum(abs(step[key] - steps[i - 1][key]) for key in ("x", "y", "z")) != 1
        ):
            raise ValueError("Cave route contains a non-face-adjacent step")
        head, permitted = _head(volume, index, head)
        if (
            step["y"] > permitted
            or step.get("carriedHeadY") != head
            or step.get("highestPermittedY") != permitted
            or step.get("localCeilingY")
            != volume.column(index)["permittedWaterCeilingY"]
            or step.get("category") != volume.cell(index)["category"]
            or step.get("blockId") != volume.cell(index)["blockId"]
        ):
            raise ValueError("Cave route violates retained head/collision evidence")
        bed_seen |= all(step[key] == path["bed"][key] for key in ("x", "y", "z"))
    if not bed_seen or steps[-1]["y"] >= path["bed"]["y"]:
        raise ValueError("Cave route does not cross its mapped bed into a lower cavity")
    if path.get("chunkCrossings") != _crossings(steps):
        raise ValueError("Cave route omits or misidentifies a crossed chunk plane")
    if any(path["cavity"].get(key) != steps[-1][key] for key in ("x", "y", "z")):
        raise ValueError("Cave cavity coordinate differs from its route endpoint")
    return True


def analyze_volume(volume, *, max_visits=None, max_paths=MAX_PATHS):
    """Find source-to-bed-to-lower-air routes using greatest admissible heads."""
    count = len(volume.cells)
    max_visits = (
        count * 4
        if max_visits is None
        else integer(max_visits, "cave search visits", 0, count * 16)
    )
    max_paths = integer(max_paths, "cave retained paths", 1, MAX_PATHS)
    best = array("i", [NO_HEAD]) * count
    predecessors = array("i", [-1]) * count
    queue = _Queue(count)
    sources = {}
    candidates = []
    statuses = dict.fromkeys(("blocked", "open", "submerged", "uncertain"), 0)
    interior_count = 0
    for ci, column in enumerate(volume.columns):
        if column is None:
            continue
        x, z = column["x"], column["z"]
        bed = column["effectiveSolidTopY"]
        mapped = column["mappedWaterSurfaceY"]
        interior = _inside(volume.metadata["blockBounds"], x, z)
        interior_count += interior
        if interior and mapped is not None:
            index = volume.index(x, bed, z)
            cell = None if index is None else volume.cell(index)
            if not column["waterDataComplete"] or cell is None or _ambiguous(cell):
                status = "uncertain"
            elif _passable(cell):
                status = "open" if cell["category"] == "air" else "submerged"
            else:
                status = "blocked"
            statuses[status] += 1
            candidates.append(
                {
                    "x": x,
                    "z": z,
                    "values": {
                        "bedStatus": status,
                        "routeObserved": False,
                        "mappedWaterSurfaceY": mapped,
                        "effectiveSolidTopY": bed,
                    },
                    "details": {
                        "reason": "bed-observed"
                        if status != "uncertain"
                        else "bed-or-source-policy-uncertain"
                    },
                }
            )
        if (
            not column["waterDataComplete"]
            or mapped is None
            or not volume.metadata["minY"] <= mapped < volume.metadata["maxYExclusive"]
        ):
            continue
        # A deep source inside a submerged cavity must not become a surface seed.
        for y in range(
            volume.metadata["maxYExclusive"] - 2,
            max(bed, volume.metadata["minY"] - 1),
            -1,
        ):
            index = ci * volume.height + y - volume.metadata["minY"]
            cell = volume.cell(index)
            if (
                not _passable(cell)
                or cell["category"] != "plain-water"
                or not cell["source"]
            ):
                continue
            above = volume.cell(index + 1)
            if (
                above is None
                or above["category"] != "air"
                or above["collision"] != "empty"
            ):
                continue
            head = min(y, mapped)
            if head <= bed:
                break
            root = volume.index(x, head, z)
            root_cell = volume.cell(root)
            if not _passable(root_cell) or root_cell["category"] != "plain-water":
                break
            if not _source_column_connected(volume, x, z, head, y):
                # A lower isolated pool cannot replace the upper surface.
                break
            if head > best[root]:
                best[root] = head
                predecessors[root] = -1
                sources[root] = {
                    "x": x,
                    "y": head,
                    "z": z,
                    "observedSurfaceY": y,
                    "mappedHeadY": mapped,
                    "initialHeadY": head,
                }
                queue.push(root)
            break
    visits = 0
    edges = ambiguous = 0
    edge_examples = []
    reasons = set()
    if any(
        column is not None
        and _inside(volume.metadata["blockBounds"], column["x"], column["z"])
        and not column["waterDataComplete"]
        for column in volume.columns
    ):
        reasons.add("unavailable-mapped-water-policy")
    if not candidates:
        queue.clear()

    def admissible(neighbor, coordinate, head):
        nonlocal edges, ambiguous
        if coordinate[1] > head:
            return None
        if neighbor is None or volume.column(neighbor) is None:
            edges += 1
            if len(edge_examples) < 16:
                edge_examples.append(dict(zip(("x", "y", "z"), coordinate)))
            return None
        if not volume.column(neighbor)["waterDataComplete"]:
            ambiguous += 1
            return None
        carried, permitted = _head(volume, neighbor, head)
        if coordinate[1] > permitted:
            return None
        cell = volume.cell(neighbor)
        if _ambiguous(cell):
            ambiguous += 1
        return carried if _passable(cell) else None

    while queue.count and visits < max_visits:
        current = queue.pop()
        visits += 1
        for neighbor, coordinate in _neighbors(volume, current):
            carried = admissible(neighbor, coordinate, best[current])
            if carried is not None and carried > best[neighbor]:
                best[neighbor] = carried
                predecessors[neighbor] = current
                queue.push(neighbor)
    if queue.count:
        reasons.add("search-visit-budget-exhausted")
    queue.clear()
    suffix_heads = suffix_predecessors = marks = None
    generation = 0
    paths = []
    reachable_beds = sum(
        candidate["values"]["bedStatus"] in ("open", "submerged")
        and best[
            volume.index(
                candidate["x"],
                candidate["values"]["effectiveSolidTopY"],
                candidate["z"],
            )
        ]
        != NO_HEAD
        for candidate in candidates
    )
    for candidate in candidates:
        if candidate["values"]["bedStatus"] not in ("open", "submerged"):
            continue
        x, z = candidate["x"], candidate["z"]
        bed_y = candidate["values"]["effectiveSolidTopY"]
        bed_index = volume.index(x, bed_y, z)
        if best[bed_index] == NO_HEAD:
            continue
        if visits >= max_visits:
            reasons.add("search-visit-budget-exhausted")
            break
        if len(paths) >= max_paths:
            reasons.add("retained-path-budget-exhausted")
            candidate["details"]["reason"] = "route-enumeration-budget-exhausted"
            continue
        if suffix_heads is None:
            suffix_heads = array("i", [NO_HEAD]) * count
            suffix_predecessors = array("i", [-1]) * count
            marks = array("I", [0]) * count
        assert suffix_predecessors is not None and marks is not None
        # Avoid a prefix which reaches the bed through the lower cavity first.
        # Other columns may dip beneath a dry roof and rise again.
        generation += 1
        for root, source in sources.items():
            if source["y"] < bed_y:
                continue
            marks[root] = generation
            suffix_heads[root] = source["initialHeadY"]
            suffix_predecessors[root] = -1
            queue.push(root)
        while queue.count and visits < max_visits:
            current = queue.pop()
            visits += 1
            for neighbor, coordinate in _neighbors(volume, current):
                if coordinate[0] == x and coordinate[2] == z and coordinate[1] < bed_y:
                    continue
                carried = admissible(neighbor, coordinate, suffix_heads[current])
                if carried is not None and (
                    marks[neighbor] != generation or carried > suffix_heads[neighbor]
                ):
                    marks[neighbor] = generation
                    suffix_heads[neighbor] = carried
                    suffix_predecessors[neighbor] = current
                    queue.push(neighbor)
        if queue.count:
            reasons.add("search-visit-budget-exhausted")
        queue.clear()
        if marks[bed_index] != generation:
            reasons.add("route-prefix-enumeration-incomplete")
            continue
        prefix = _chain(suffix_predecessors, bed_index)
        if prefix is None:
            reasons.add("path-step-budget-exhausted")
            continue
        prefix_head = suffix_heads[bed_index]
        generation += 1
        forbidden = set(prefix[:-1])
        suffix_heads[bed_index] = prefix_head
        suffix_predecessors[bed_index] = -1
        marks[bed_index] = generation
        queue.push(bed_index)
        goal = None
        while queue.count and visits < max_visits:
            current = queue.pop()
            visits += 1
            if volume.coordinate(current)[1] < bed_y:
                goal = current
                break
            for neighbor, coordinate in _neighbors(volume, current):
                carried = admissible(neighbor, coordinate, suffix_heads[current])
                if (
                    carried is not None
                    and neighbor not in forbidden
                    and (
                        marks[neighbor] != generation
                        or carried > suffix_heads[neighbor]
                    )
                ):
                    marks[neighbor] = generation
                    suffix_heads[neighbor] = carried
                    suffix_predecessors[neighbor] = current
                    queue.push(neighbor)
        if goal is None and queue.count:
            reasons.add("search-visit-budget-exhausted")
            candidate["details"]["reason"] = "search-visit-budget-exhausted"
        queue.clear()
        if goal is None:
            # Other prefixes might free a suffix. Never claim their absence.
            reasons.add("route-prefix-enumeration-incomplete")
            continue
        suffix = _chain(suffix_predecessors, goal)
        if suffix is None or len(prefix) + len(suffix) - 1 > MAX_PATH_STEPS:
            reasons.add("path-step-budget-exhausted")
            continue
        path = _path(
            volume,
            prefix + suffix[1:],
            sources[prefix[0]],
            {"x": x, "y": bed_y, "z": z},
            f"route-{len(paths) + 1:04d}",
        )
        replay_path(volume, path)
        paths.append(path)
        candidate["values"]["routeObserved"] = True
        candidate["details"] = {
            "reason": "geometric-route-observed",
            "pathId": path["id"],
        }
    missing = sum(column is None for column in volume.columns)
    if missing:
        reasons.add("unobserved-columns")
    if edges:
        reasons.add("unobserved-search-edges")
    if ambiguous or statuses["uncertain"]:
        reasons.add("ambiguous-collision-or-mapped-policy")
    incomplete = bool(reasons)
    outcome = (
        "empty-candidates"
        if not candidates and not incomplete
        else "routes-observed"
        if paths
        else "incomplete-search"
        if incomplete
        else "no-route-observed-within-bounds"
    )
    b = volume.metadata["blockBounds"]
    denominator = (b["maxXExclusive"] - b["minX"]) * (b["maxZExclusive"] - b["minZ"])
    return {
        "policyVersion": POLICY_VERSION,
        "status": "incomplete" if incomplete else "complete",
        "outcome": outcome,
        "counts": {
            "denominator": denominator,
            "valid": len(candidates),
            "excluded": denominator - len(candidates),
            "interiorColumns": interior_count,
            "haloColumns": sum(column is not None for column in volume.columns)
            - interior_count,
            "missingColumns": missing,
            "mappedBeds": len(candidates),
            "bedStatuses": statuses,
            "surfaceSources": sum(
                _inside(b, source["x"], source["z"]) for source in sources.values()
            ),
            "sourceReachableBeds": reachable_beds,
            "routes": len(paths),
        },
        "search": {
            "observedSurfaceSources": len(sources),
            "haloSurfaceSources": sum(
                not _inside(b, source["x"], source["z"]) for source in sources.values()
            ),
            "visits": visits,
            "maxVisits": max_visits,
            "maxPaths": max_paths,
            "maxPathSteps": MAX_PATH_STEPS,
            "incompleteReasons": sorted(reasons),
            "unobservedEdgeEncounters": edges,
            "unobservedEdgeExamples": edge_examples,
            "ambiguousEncounters": ambiguous,
        },
        "columns": candidates,
        "pathReplay": {"checked": len(paths), "valid": len(paths)},
        "findings": [
            {
                "kind": "geometric-cave-paths",
                "outcome": outcome,
                "routes": len(paths),
                "globalContainment": "not-established",
            }
        ],
        "interpretation": "Face-adjacent geometry with conservative collision and carried-head constraints. Connectivity establishes neither actual flow nor the generation phase. Bounded observations never certify global containment.",
    }, paths


def _cross_section(volume, paths, candidates):
    if paths:
        bed, steps = paths[0]["bed"], paths[0]["steps"]
    elif candidates:
        first = candidates[0]
        bed = {
            "x": first["x"],
            "y": first["values"]["effectiveSolidTopY"],
            "z": first["z"],
        }
        steps = []
    else:
        return b'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="80"><rect width="100%" height="100%" fill="white"/><text x="12" y="30" font-family="sans-serif">No mapped bed candidate; no representative opening section.</text><text x="12" y="55" font-family="sans-serif">No observed route is drawn. See result.json for completeness and bounds.</text></svg>'
    axis = "x"
    if steps and max(s["z"] for s in steps) - min(s["z"] for s in steps) > max(
        s["x"] for s in steps
    ) - min(s["x"] for s in steps):
        axis = "z"
    fixed = "z" if axis == "x" else "x"
    b = volume.metadata["observedBounds"]
    lower = max(b["min" + axis.upper()], bed[axis] - 16)
    upper = min(b["max" + axis.upper() + "Exclusive"], bed[axis] + 17)
    bottom = max(volume.metadata["minY"], bed["y"] - 32)
    top = min(volume.metadata["maxYExclusive"], bed["y"] + 17)
    if bottom >= top:
        return None
    scale = 12
    width, height = (upper - lower) * scale + 100, (top - bottom) * scale + 140
    output = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="12" y="20" font-family="sans-serif" font-size="13">Observed {axis.upper()}/Y section at {fixed.upper()}={bed[fixed]}; tick {volume.metadata["tick"]}</text>',
        '<text x="12" y="38" font-family="sans-serif" font-size="11">Red: retained route; yellow: mapped bed. Geometry only; clipped to shown coordinates.</text>',
    ]
    selected = {(s[axis], s["y"]) for s in steps if s[fixed] == bed[fixed]}
    for y in range(bottom, top):
        for along in range(lower, upper):
            x, z = (along, bed["z"]) if axis == "x" else (bed["x"], along)
            index = volume.index(x, y, z)
            cell = None if index is None else volume.cell(index)
            category = "unobserved" if cell is None else cell["category"]
            stroke = "#d21e32" if (along, y) in selected else "#ddd"
            px, py = 60 + (along - lower) * scale, 55 + (top - y - 1) * scale
            output.append(
                f'<rect x="{px}" y="{py}" width="12" height="12" fill="{COLORS[category]}" stroke="{stroke}"><title>{escape(str((x, y, z)))} {escape(category)}</title></rect>'
            )
            if along == bed[axis] and y == bed["y"]:
                output.append(
                    f'<rect x="{px}" y="{py}" width="12" height="12" fill="none" stroke="#f5d21b" stroke-width="3"/>'
                )
        if (y - bottom) % 8 == 0:
            output.append(
                f'<text x="14" y="{64 + (top - y - 1) * scale}" font-family="sans-serif" font-size="10">Y={y}</text>'
            )
    output.extend(
        [
            f'<text x="60" y="{height - 55}" font-family="sans-serif" font-size="11">{axis.upper()}={lower} … {upper - 1}; bed {bed["x"]},{bed["y"]},{bed["z"]}</text>',
            f'<text x="12" y="{height - 35}" font-family="sans-serif" font-size="10">Air light; water blue; solid gray; waterlogged slate; other fluid orange; uncertain purple.</text>',
            f'<text x="12" y="{height - 18}" font-family="sans-serif" font-size="10">Complete coordinates and per-step highest permitted Y are retained in paths.json.</text></svg>',
        ]
    )
    return "\n".join(output).encode("utf-8")


def write_analysis(volume, output_dir, *, voxel_reference=None, max_visits=None):
    """Write retained paths/section; the caller publishes the probe result."""
    output = Path(output_dir)
    filesystem_path(output).mkdir(parents=True, exist_ok=True)
    result, paths = analyze_volume(volume, max_visits=max_visits)
    payload = {
        "schemaVersion": 1,
        "kind": "cave-coordinate-paths",
        "id": f"caves-{volume.metadata['tick']}-{volume.metadata['blockBounds']['minX']}-{volume.metadata['blockBounds']['minZ']}",
        "policyVersion": POLICY_VERSION,
        "tick": volume.metadata["tick"],
        "gameTime": volume.metadata["gameTime"],
        "blockBounds": volume.metadata["blockBounds"],
        "paths": paths,
        "pathReplay": result["pathReplay"],
    }
    if voxel_reference is not None:
        payload["volume"] = voxel_reference
    path = output / "paths.json"
    with filesystem_path(path).open("xb") as stream:
        stream.write(
            (json.dumps(payload, indent=2, allow_nan=False) + "\n").encode("utf-8")
        )
    evidence = [{"path": "paths.json", "sha256": digest(path)}]
    section = _cross_section(volume, paths, result["columns"])
    if section is not None:
        target = output / "cross-section.svg"
        with filesystem_path(target).open("xb") as stream:
            stream.write(section)
        evidence.append({"path": "cross-section.svg", "sha256": digest(target)})
    result["evidence"] = evidence
    return result
