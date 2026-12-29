"""Read one native owner and bounded neighbour heights without regional arrays."""

import gzip
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import numpy as np

from visualtest.previews.bundle import filesystem_path
from visualtest.previews.produced import load_produced_tile, local_path

DTYPES = {"int32": "<i4", "uint32": "<u4", "uint8": "u1"}


@dataclass
class Owner:
    id: str
    window: tuple[int, int, int, int]
    record: dict[str, Any]
    tile: Any


def rectangle_for(window):
    return (
        window["minColumn"],
        window["minRow"],
        window["maxColumnExclusive"] - window["minColumn"],
        window["maxRowExclusive"] - window["minRow"],
    )


class HeightSource:
    """Compute derivatives against the parent grid, even for clipped windows."""

    def __init__(self, grid):
        self.width, self.height = grid["width"], grid["height"]
        self.heights = OrderedDict()

    def at(self, column, row) -> Owner | None:
        raise NotImplementedError

    def plane(self, owner, name) -> np.ndarray:
        raise NotImplementedError

    def height_values(self, owner):
        if owner.id in self.heights:
            result = self.heights.pop(owner.id)
            self.heights[owner.id] = result
            return result
        result = self.plane(owner, "effectiveSolidTopY").astype(np.float64)
        valid = self.plane(owner, "columnValid")
        result[valid != 1] = np.nan
        self.heights[owner.id] = result
        while len(self.heights) > 8:
            self.heights.popitem(last=False)
        return result

    def height_at(self, column, row):
        owner = self.at(column, row)
        if owner is None:
            return np.nan
        x, z, _, _ = owner.window
        return self.height_values(owner)[row - z, column - x]

    def halo(self, owner, ground):
        x, z, width, height = owner.window
        result = np.full((height + 2, width + 2), np.nan)
        result[1:-1, 1:-1] = ground
        for column in range(width):
            result[0, column + 1] = (
                self.height_at(x + column, z - 1) if z else ground[0, column]
            )
            result[-1, column + 1] = (
                self.height_at(x + column, z + height)
                if z + height < self.height
                else ground[-1, column]
            )
        for row in range(height):
            result[row + 1, 0] = self.height_at(x - 1, z + row) if x else ground[row, 0]
            result[row + 1, -1] = (
                self.height_at(x + width, z + row)
                if x + width < self.width
                else ground[row, -1]
            )
        return result


class NativeSource(HeightSource):
    def __init__(self, output, plan, records, tiles=None):
        self.output, self.plan = output, plan
        super().__init__(plan["grid"])
        self.owners, self.by_grid = {}, {}
        planned = {value["id"]: value for value in plan["tiles"]}
        for record in records:
            identifier = record["id"]
            if tiles is not None:
                tile = tiles[identifier]
            else:
                root = local_path(output, record["request"]["path"]).parent
                _, tile = load_produced_tile(root)
            rectangle = rectangle_for(tile.receipt["sampleWindow"])
            owner = Owner(identifier, rectangle, record, tile)
            self.owners[identifier] = owner
            self.by_grid[
                (planned[identifier]["gridX"], planned[identifier]["gridZ"])
            ] = owner
        self.peak_native_bytes = 0

    def plane(self, owner, name):
        plane = owner.tile.planes[name]
        dtype = np.dtype(DTYPES[plane.metadata["type"]])
        width, height = owner.window[2:]
        length = width * height * dtype.itemsize
        with gzip.open(filesystem_path(plane.path), "rb") as stream:
            data = stream.read(length + 1)
        if len(data) != length:
            raise ValueError(f"Native plane does not match its owner: {name}")
        return np.frombuffer(data, dtype=dtype).reshape(height, width)

    def arrays(self, owner):
        result = {name: self.plane(owner, name) for name in owner.tile.planes}
        self.peak_native_bytes = max(
            self.peak_native_bytes, sum(value.nbytes for value in result.values())
        )
        return result

    def at(self, column, row):
        if not 0 <= column < self.width or not 0 <= row < self.height:
            return None
        bounds, aligned = self.plan["blockBounds"], self.plan["alignedBlockBounds"]
        edge = self.plan["tileBlocks"]
        grid_x = (bounds["minX"] + column - aligned["minX"]) // edge
        grid_z = (bounds["minZ"] + row - aligned["minZ"]) // edge
        return self.by_grid.get((grid_x, grid_z))

    def signature(self, owner):
        x, z, width, height = owner.window
        neighbours = [
            self.at(x - 1, z),
            self.at(x + width, z),
            self.at(x, z - 1),
            self.at(x, z + height),
        ]
        return [
            owner.record["workerResult"]["sha256"],
            *[
                value.record["workerResult"]["sha256"] if value else None
                for value in neighbours
            ],
        ]
