"""Pinned inspection sources with bounded tile and selected-cell caches."""

from __future__ import annotations

from bisect import bisect_right
from collections import OrderedDict
from typing import Any

from visualtest.previews.bundle import BOUND_KEYS, bundle_path, digest

from . import comparison
from .comparison import PRIMITIVES, VALIDITY

MAX_CACHED_TILES = 16


MAX_COMPARISON_CACHE_BYTES = 128 * 1024 * 1024


MAX_SELECTED_CELLS = 1001


def _owner_bands(owners):
    """Share one column lookup across rows with the same set of owners."""
    events = {}
    for key, owner in owners.items():
        window = owner["sampleWindow"]
        interval = window["minColumn"], window["maxColumnExclusive"], key
        events.setdefault(window["minRow"], []).append((key, interval))
        events.setdefault(window["maxRowExclusive"], []).append((key, None))
    active, bands = {}, {}
    for row, changes in sorted(events.items()):
        for key, interval in changes:
            if interval is None:
                del active[key]
            else:
                active[key] = interval
        # The final empty band also handles out-of-bounds neighbour lookups.
        bands[row] = sorted(active.values())
    return bands


class InspectionSource:
    """A pinned index and bounded, lazily decoded retained sample records."""

    def __init__(
        self,
        root,
        index_path,
        index,
        grid,
        fields,
        owners=None,
        comparison=None,
        selection=None,
    ):
        self.root, self.index_path, self.index = root, index_path, index
        self.index_sha256 = digest(index_path)
        self.grid, self.fields = grid, fields
        self.parent = dict(
            id=index["id"],
            kind=index["kind"],
            path=str(index_path),
            indexSha256=self.index_sha256,
        )
        self.outcomes = {
            key: index[key]
            for key in (
                "status",
                "components",
                "tileOutcomes",
                "classification",
                "identity",
                "exitCode",
            )
            if key in index
        }
        self.coverage = dict(index.get("coverage", index.get("statistics", {})))
        self.input_hashes = {
            key: index[key]
            for key in ("seed", "inputs", "plan", "parents", "sourceIdentity")
            if key in index
        }
        self._owners, self._comparison = owners or {}, comparison
        bounds, spacing = grid["blockBounds"], grid["blocksPerPixel"]
        selected = selection or bounds
        self._window = (
            max(0, min(grid["width"], (selected["minX"] - bounds["minX"]) // spacing)),
            max(0, min(grid["height"], (selected["minZ"] - bounds["minZ"]) // spacing)),
            max(
                0,
                min(
                    grid["width"],
                    (selected["maxXExclusive"] - bounds["minX"] + spacing - 1)
                    // spacing,
                ),
            ),
            max(
                0,
                min(
                    grid["height"],
                    (selected["maxZExclusive"] - bounds["minZ"] + spacing - 1)
                    // spacing,
                ),
            ),
            grid["width"],
        )
        self._rows = _owner_bands(self._owners)
        self._row_starts = tuple(self._rows)
        self._cache = OrderedDict()
        self._selected_indexes = self._selected_offsets = None
        self._comparison_cache_bytes = 0

    def assert_unchanged(self):
        if digest(self.index_path) != self.index_sha256:
            raise ValueError("Parent index changed during inspection")

    def verified_owners(self):
        """Yield only owners whose numeric payloads were verified for this query."""
        return (
            owner for owner in self._owners.values() if owner.get("tile") is not None
        )

    def owner_id_at(self, column, row):
        owner = self._owner(column, row)
        return owner["id"] if owner else None

    def select_cells(self, coordinates):
        """Retain only one comparison page while verifying full gzip streams.

        Coordinates may be unordered and repeated; compact storage follows their
        sorted global indexes. Selecting a different page invalidates old arrays.
        Preview owners already retain bounded tiles and require no extra filter.
        """
        if self._comparison is None:
            return
        if (
            not isinstance(coordinates, (tuple, list))
            or len(coordinates) > MAX_SELECTED_CELLS
        ):
            raise ValueError("Comparison page selection accepts at most 1001 cells")
        c0, r0, c1, r1, width = self._window
        indexes = set()
        for coordinate in coordinates:
            if (
                not isinstance(coordinate, (tuple, list))
                or len(coordinate) != 2
                or any(type(value) is not int for value in coordinate)
            ):
                raise ValueError(
                    "Comparison page coordinates require integer column/row pairs"
                )
            column, row = coordinate
            if not c0 <= column < c1 or not r0 <= row < r1:
                raise ValueError(
                    "Comparison page cell is outside the selected query window"
                )
            indexes.add(row * width + column)
        self._selected_indexes = sorted(indexes)
        self._selected_offsets = {
            index: offset for offset, index in enumerate(self._selected_indexes)
        }
        self._cache.clear()
        self._comparison_cache_bytes = 0

    def _owner(self, column, row):
        band = bisect_right(self._row_starts, row) - 1
        if band < 0:
            return None
        intervals = self._rows[self._row_starts[band]]
        position = bisect_right(intervals, (column, self.grid["width"] + 1)) - 1
        return (
            self._owners[intervals[position][2]]
            if position >= 0 and column < intervals[position][1]
            else None
        )

    def _arrays(self, owner, names):
        key = owner["id"]
        cached = self._cache.pop(key, {})
        tile = owner["tile"]
        for name in names:
            if name not in self.fields or name not in tile.planes or name in cached:
                continue
            plane = tile.planes[name]
            validity_name = plane.metadata["validity"]
            if validity_name not in cached:
                cached[validity_name] = tile.planes[validity_name].read_array()
            cached[name] = plane.read_array()
        self._cache[key] = cached
        while len(self._cache) > MAX_CACHED_TILES:
            self._cache.popitem(last=False)
        return cached

    def _comparison_arrays(self, name):
        if self._comparison is None:
            raise ValueError("Comparison arrays require a comparison bundle")
        if name not in self._cache:
            metadata = self._comparison[name]
            count = self.grid["width"] * self.grid["height"]
            c0, r0, c1, r1, _ = self._window
            retained = (
                len(self._selected_indexes)
                if self._selected_indexes is not None
                else (c1 - c0) * (r1 - r0)
            )
            retained_bytes = retained * (
                PRIMITIVES[metadata["primitive"]][0]
                + PRIMITIVES[metadata["validity"]["primitive"]][0]
            )
            if (
                self._comparison_cache_bytes + retained_bytes
                > MAX_COMPARISON_CACHE_BYTES
            ):
                raise ValueError(
                    "Comparison numeric cache exceeds 128 MiB; select a bounded page or smaller block bounds"
                )
            values = comparison._decode_comparison(
                bundle_path(self.root, metadata["path"]),
                metadata,
                count,
                self._window,
                self._selected_indexes,
            )
            codes = comparison._decode_comparison(
                bundle_path(self.root, metadata["validity"]["path"]),
                metadata["validity"],
                count,
                self._window,
                self._selected_indexes,
            )
            if any(code not in VALIDITY for code in codes):
                raise ValueError("Comparison validity contains an unknown code")
            if metadata.get("role") == "transition" and any(
                code == 1 and value >= len(metadata["dictionary"])
                for value, code in zip(values, codes)
            ):
                raise ValueError("Comparison dictionary index is out of range")
            self._cache[name] = (values, codes)
            self._comparison_cache_bytes += retained_bytes
        return self._cache[name]

    def cell(self, column, row, fields=None) -> dict[str, Any]:
        if (
            type(column) is not int
            or type(row) is not int
            or not 0 <= column < self.grid["width"]
            or not 0 <= row < self.grid["height"]
        ):
            raise ValueError("Requested cell lies outside the retained grid")
        names = list(self.fields) if fields is None else list(fields)
        bounds, spacing = self.grid["blockBounds"], self.grid["blocksPerPixel"]
        x0, z0 = bounds["minX"] + column * spacing, bounds["minZ"] + row * spacing
        result: dict[str, Any] = dict(
            cell=dict(
                column=column,
                row=row,
                blockBounds=dict(
                    zip(
                        BOUND_KEYS,
                        (
                            x0,
                            z0,
                            min(bounds["maxXExclusive"], x0 + spacing),
                            min(bounds["maxZExclusive"], z0 + spacing),
                        ),
                    )
                ),
            ),
            sampled=dict(
                x=min(bounds["maxXExclusive"] - 1, x0 + spacing // 2),
                z=min(bounds["maxZExclusive"] - 1, z0 + spacing // 2),
            ),
            fields={},
            validity={},
            missingReasons={},
            status="missing",
            evidence=[],
        )
        owner = self._owner(column, row) if self._comparison is None else None
        arrays = self._arrays(owner, names) if owner and owner.get("tile") else {}
        for name in names:
            value, code, reason = None, "unavailable", "field-not-retained"
            if self._comparison is not None and name in self._comparison:
                c0, r0, c1, r1, _ = self._window
                if not c0 <= column < c1 or not r0 <= row < r1:
                    raise ValueError(
                        "Comparison cell is outside the selected query window"
                    )
                if self._selected_offsets is not None:
                    offset = self._selected_offsets.get(
                        row * self.grid["width"] + column
                    )
                    if offset is None:
                        raise ValueError("Comparison cell is outside the selected page")
                else:
                    offset = (row - r0) * (c1 - c0) + column - c0
                values, codes = self._comparison_arrays(name)
                code = VALIDITY[codes[offset]]
                if code == "valid":
                    metadata = self._comparison[name]
                    value = (
                        metadata["dictionary"][values[offset]]
                        if metadata.get("role") == "transition"
                        else values[offset]
                    )
                reason = (
                    "pair-inapplicable"
                    if code == "inapplicable"
                    else "missing-parent-pair"
                )
            elif (
                name in self.fields
                and owner
                and owner.get("tile")
                and name in owner["tile"].planes
            ):
                metadata = owner["tile"].planes[name].metadata
                window = owner["sampleWindow"]
                offset = (
                    (row - window["minRow"])
                    * (window["maxColumnExclusive"] - window["minColumn"])
                    + column
                    - window["minColumn"]
                )
                code = VALIDITY[int(arrays[metadata["validity"]][offset])]
                if code == "valid":
                    value = int(arrays[name][offset])
                    if "dictionary" in metadata:
                        value = metadata["dictionary"][value]
                    elif "codes" in metadata:
                        value = metadata["codes"][str(value)]
                reason = (
                    "observed-inapplicable"
                    if code == "inapplicable"
                    else "unobserved-sample"
                )
            elif name in self.fields:
                code = "unobserved"
                reason = "tile-" + self.index.get("tileOutcomes", {}).get(
                    owner["id"] if owner else "", "not-loaded"
                )
            result["fields"][name], result["validity"][name] = value, code
            if code != "valid":
                result["missingReasons"][name] = reason
        if any(
            code in ("valid", "inapplicable") for code in result["validity"].values()
        ):
            result["status"] = "observed"
        if self._comparison is not None:
            result["evidence"] = [self.index["products"]["planes"]]
        elif owner and owner.get("receipt"):
            result["evidence"] = [
                dict(
                    path=str(owner["attemptRoot"] / owner["reference"]["path"]),
                    sha256=owner["reference"]["sha256"],
                )
            ]
        return result

    def iter_cells(self, bounds=None, fields=None):
        bounds = bounds or self.grid["blockBounds"]
        parent, spacing = self.grid["blockBounds"], self.grid["blocksPerPixel"]
        c0 = max(0, (bounds["minX"] - parent["minX"]) // spacing)
        r0 = max(0, (bounds["minZ"] - parent["minZ"]) // spacing)
        c1 = min(
            self.grid["width"],
            (bounds["maxXExclusive"] - parent["minX"] + spacing - 1) // spacing,
        )
        r1 = min(
            self.grid["height"],
            (bounds["maxZExclusive"] - parent["minZ"] + spacing - 1) // spacing,
        )
        for row in range(r0, r1):
            for column in range(c0, c1):
                yield self.cell(column, row, fields)
