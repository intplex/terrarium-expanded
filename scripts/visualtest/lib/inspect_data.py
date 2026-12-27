"""Read-only, receipt-verified numeric sources for offline agent queries.

Regional queries verify the frozen ownership and receipt metadata for the whole
index, but decode production payloads only for intersecting tile owners. No
reader imports a launcher or starts a geographic-data service.
"""

from __future__ import annotations

from array import array
from bisect import bisect_left, bisect_right
from collections import OrderedDict
import hashlib
from pathlib import Path
import re
import sys
import zlib
from typing import Any


from preview_bundle import (
    BASE_FIELDS,
    BOUND_KEYS,
    MAX_REGIONAL_SAMPLES,
    SPACINGS,
    TYPES,
    VerifiedTile,
    _verify_biome_metadata,
    _verify_effective_settings,
    bundle_path,
    digest,
    entry,
    filesystem_path,
    integer,
    read_json,
    read_preview,
    regional_bounds,
    tile_grid,
    verify_reference,
    verify_worker_result,
)

VALIDITY = {0: "unobserved", 1: "valid", 2: "inapplicable"}
PRIMITIVES = {"int64": (8, "q"), "uint32": (4, "I"), "uint8": (1, "B")}
MAX_CACHED_TILES = 16
MAX_COMPARISON_CACHE_BYTES = 128 * 1024 * 1024
MAX_SELECTED_CELLS = 1001


def intersects(left, right):
    return (
        left["minX"] < right["maxXExclusive"]
        and right["minX"] < left["maxXExclusive"]
        and left["minZ"] < right["maxZExclusive"]
        and right["minZ"] < left["maxZExclusive"]
    )


def _grid(grid):
    if not isinstance(grid, dict):
        raise ValueError("Inspection source has no numeric grid")
    bounds = regional_bounds(grid.get("blockBounds"))
    spacing = integer(grid.get("blocksPerPixel"), "sample spacing", 1, 64)
    width = integer(grid.get("width"), "grid width", 1, MAX_REGIONAL_SAMPLES)
    height = integer(grid.get("height"), "grid height", 1, MAX_REGIONAL_SAMPLES)
    if (
        spacing not in SPACINGS
        or width * height > MAX_REGIONAL_SAMPLES
        or width != (bounds["maxXExclusive"] - bounds["minX"] + spacing - 1) // spacing
        or height != (bounds["maxZExclusive"] - bounds["minZ"] + spacing - 1) // spacing
        or grid.get("sampleRule", "clamped-cell-centre-v1") != "clamped-cell-centre-v1"
        or grid.get("rowOrder", "z-south-x-east") != "z-south-x-east"
        or grid.get("anchorX", bounds["minX"]) != bounds["minX"]
        or grid.get("anchorZ", bounds["minZ"]) != bounds["minZ"]
    ):
        raise ValueError("Inspection grid has incompatible coordinates or dimensions")
    return {
        **grid,
        "blockBounds": bounds,
        "anchorX": bounds["minX"],
        "anchorZ": bounds["minZ"],
        "sampleRule": "clamped-cell-centre-v1",
        "rowOrder": "z-south-x-east",
    }


def _public_metadata(metadata):
    result = {
        key: value
        for key, value in metadata.items()
        if key in ("units", "type", "primitive", "role", "codes", "dictionary")
    }
    if metadata.get("dictionary") is not None:
        result["units"] = (
            "transition" if metadata.get("role") == "transition" else "registry-id"
        )
    return result


def _regional(root, index, selection):
    """Validate all owners, then verify numeric receipts only in the selection."""
    from survey_plan import plan_document_digest

    entry(index, "preview-regional")
    if index.get("status") not in ("complete", "partial"):
        raise ValueError("Regional preview has no published coverage")
    plan = read_json(verify_reference(root, index.get("plan")))
    entry(plan, "preview-regional-plan")
    if plan["id"] != index["id"] or plan.get("planDigest") != plan_document_digest(
        plan
    ):
        raise ValueError("Regional preview plan identity differs")
    grid = _grid(plan.get("globalGrid"))
    for key in ("blockBounds", "grid", "globalGrid", "seed"):
        if index.get(key) != plan.get(key):
            raise ValueError(f"Regional preview index has inconsistent {key}")
    if (
        plan.get("grid") != plan.get("globalGrid")
        or plan.get("blocksPerPixel") != grid["blocksPerPixel"]
    ):
        raise ValueError("Regional plan grid differs from its sampling policy")
    if "renderOptions" in plan and index.get("renderOptions") != plan["renderOptions"]:
        raise ValueError("Regional rendering differs from the frozen plan")
    scenario_ref = plan.get("scenario")
    scenario = read_json(verify_reference(root, scenario_ref))
    if scenario.get("seed") != plan.get("seed"):
        raise ValueError("Regional scenario seed differs from the frozen plan")
    verify_reference(root, plan.get("originalScenario"))
    resources = plan.get("resources")
    if not isinstance(resources, list) or len(resources) > 4096:
        raise ValueError("Regional resources are not a bounded inventory")
    for reference in resources:
        verify_reference(root, reference)
    planned, references = plan.get("tiles"), index.get("tiles")
    if (
        not isinstance(planned, list)
        or not 1 <= len(planned) <= 4096
        or not isinstance(references, list)
        or len(references) > len(planned)
    ):
        raise ValueError("Invalid regional tile inventory")
    owners, occupied = {}, bytearray(grid["width"] * grid["height"])
    for owner in planned:
        if (
            not isinstance(owner, dict)
            or not isinstance(owner.get("id"), str)
            or owner["id"] in owners
        ):
            raise ValueError("Unknown or duplicate regional tile owner")
        window = owner.get("sampleWindow")
        if not isinstance(window, dict) or any(
            type(window.get(key)) is not int
            for key in ("minColumn", "maxColumnExclusive", "minRow", "maxRowExclusive")
        ):
            raise ValueError("Regional owner has no integer sample window")
        tile_grid(
            dict(
                blockBounds=owner.get("bounds"),
                globalGrid=plan["globalGrid"],
                sampleWindow=window,
                grid=dict(
                    width=window["maxColumnExclusive"] - window["minColumn"],
                    height=window["maxRowExclusive"] - window["minRow"],
                    blocksPerPixel=grid["blocksPerPixel"],
                    anchorX=grid["anchorX"],
                    anchorZ=grid["anchorZ"],
                    sampleRule=grid["sampleRule"],
                    rowOrder=grid["rowOrder"],
                ),
            )
        )
        for row in range(window["minRow"], window["maxRowExclusive"]):
            start, stop = (
                row * grid["width"] + window["minColumn"],
                row * grid["width"] + window["maxColumnExclusive"],
            )
            if any(occupied[start:stop]):
                raise ValueError("Regional sample has multiple owners")
            occupied[start:stop] = b"\1" * (stop - start)
        owners[owner["id"]] = dict(owner, tile=None, receipt=None, attemptRoot=None)
    if not all(occupied):
        raise ValueError("Regional plan leaves samples without owners")
    seen, attempts, fields, selected_settings = set(), set(), {}, None
    shared_identity, shared_settings, source_versions = None, None, {}
    valid, completed = 0, 0
    for reference in references:
        identifier = reference.get("id") if isinstance(reference, dict) else None
        if identifier not in owners or identifier in seen:
            raise ValueError("Unknown or duplicate completed regional tile")
        seen.add(identifier)
        owner = owners[identifier]
        request_path = verify_reference(root, reference.get("request"))
        worker_path = verify_reference(root, reference.get("workerResult"))
        attempt_root = request_path.parent
        if (
            request_path.name != "request.json"
            or worker_path != attempt_root / "worker-result.json"
            or attempt_root in attempts
        ):
            raise ValueError("Regional attempt references alias or disagree")
        attempts.add(attempt_root)
        request, result = read_json(request_path), read_json(worker_path)
        entry(request, "preview-request")
        entry(result, "preview-worker-result")
        for key, expected in (
            ("globalGrid", plan["globalGrid"]),
            ("sampleWindow", owner["sampleWindow"]),
            ("blockBounds", owner["bounds"]),
            ("blocksPerPixel", grid["blocksPerPixel"]),
            ("scenarioSha256", plan["scenario"]["sha256"]),
            ("layers", plan.get("layers")),
            ("codeIdentity", plan.get("codeIdentity")),
            ("sourceProvenance", False),
        ):
            if request.get(key) != expected:
                raise ValueError(f"Regional tile request differs from frozen {key}")
        receipt = read_json(verify_reference(attempt_root, result.get("tile")))
        entry(receipt, "preview-tile")
        tile_grid(receipt)
        if (
            result.get("status") != "complete"
            or receipt.get("status") != "complete"
            or result.get("id") != request.get("id")
        ):
            raise ValueError(
                "Regional worker or tile is not a matching completed result"
            )
        if (
            receipt.get("sampleWindow") != owner["sampleWindow"]
            or receipt.get("globalGrid") != plan["globalGrid"]
            or receipt.get("blockBounds") != owner["bounds"]
        ):
            raise ValueError("Regional receipt differs from its owner")
        statistics = receipt.get("statistics", {})
        window = owner["sampleWindow"]
        count = (window["maxColumnExclusive"] - window["minColumn"]) * (
            window["maxRowExclusive"] - window["minRow"]
        )
        if (
            statistics.get("plannedSamples") != count
            or type(statistics.get("validSamples")) is not int
            or not 0 <= statistics["validSamples"] <= count
        ):
            raise ValueError("Regional receipt sample counts differ from its owner")
        valid += statistics["validSamples"]
        completed += count
        metadata = receipt.get("fields")
        if not isinstance(metadata, dict) or not BASE_FIELDS.keys() <= metadata.keys():
            raise ValueError("Regional receipt is missing base fields")
        if ("biomeId" in metadata) != ("biomeIdValid" in metadata):
            raise ValueError("Regional biome fields require their paired validity mask")
        if "biomeId" in metadata:
            _verify_biome_metadata(metadata)
        for name, field in metadata.items():
            if not isinstance(field, dict):
                raise ValueError("Invalid regional field metadata")
            primitive = field.get("type")
            if (
                primitive not in TYPES
                or field.get("shape")
                != [receipt["grid"]["height"], receipt["grid"]["width"]]
                or type(field.get("decodedLength")) is not int
                or field["decodedLength"] != count * TYPES[primitive][0]
            ):
                raise ValueError("Regional field encoding differs from its grid")
            if name in BASE_FIELDS and primitive != BASE_FIELDS[name]:
                raise ValueError("Regional base field has an unsupported primitive")
            if field.get("role") == "validity":
                if (
                    primitive != "uint8"
                    or field.get("units") != "validity-code"
                    or field.get("codes")
                    != {"0": "unobserved", "1": "valid", "2": "inapplicable"}
                ):
                    raise ValueError(
                        "Regional validity metadata uses unsupported codes"
                    )
            elif (
                field.get("validity") not in metadata
                or metadata[field["validity"]].get("role") != "validity"
            ):
                raise ValueError("Regional field has no validity mask")
            if name == "waterBodyKind" and field.get("codes") != {
                "0": "NONE",
                "1": "LAKE",
                "2": "RIVER",
            }:
                raise ValueError("Regional water kind metadata uses unsupported codes")
            if field.get("role") != "validity":
                public = _public_metadata(field)
                if name in fields and any(
                    fields[name].get(key) != public.get(key)
                    for key in ("units", "type", "codes")
                ):
                    raise ValueError("Regional field policies disagree")
                fields.setdefault(name, public)
        inputs = result.get("inputs")
        if (
            not isinstance(inputs, dict)
            or not {"scenario", "preset", "effectiveSettings", "inventory"}
            <= inputs.keys()
        ):
            raise ValueError("Regional worker did not retain input identities")
        for input_reference in inputs.values():
            verify_reference(attempt_root, input_reference)
        if inputs["scenario"]["sha256"] != plan["scenario"]["sha256"]:
            raise ValueError("Regional worker scenario differs from the frozen plan")
        effective = read_json(
            verify_reference(attempt_root, inputs["effectiveSettings"])
        )
        inventory = read_json(verify_reference(attempt_root, inputs["inventory"]))
        entry(effective, "preview-effective-settings")
        entry(inventory, "preview-input-inventory")
        if (
            effective["id"] != request["id"]
            or inventory["id"] != request["id"]
            or inventory.get("codeIdentity") != request.get("codeIdentity")
        ):
            raise ValueError("Regional worker input identity differs from request")
        settings = effective.get("settings")
        if not isinstance(settings, dict):
            raise ValueError("Regional effective settings must be an object")
        _verify_effective_settings(settings, scenario)
        if (
            settings.get("seed") != scenario.get("seed")
            or shared_settings is not None
            and shared_settings != settings
        ):
            raise ValueError("Regional tiles contain different effective profiles")
        shared_settings = settings
        for category in ("resources", "retainedRuntimeInputs"):
            if (
                not isinstance(inventory.get(category), list)
                or len(inventory[category]) > 4096
            ):
                raise ValueError(
                    "Regional worker has no bounded retained input inventory"
                )
            for input_reference in inventory[category]:
                input_path = verify_reference(attempt_root, input_reference)
                if "bytes" in input_reference and (
                    type(input_reference["bytes"]) is not int
                    or input_reference["bytes"]
                    != filesystem_path(input_path).stat().st_size
                ):
                    raise ValueError("Regional retained input byte length differs")
        identity = {
            key: inventory.get(key)
            for key in (
                "javaVersion",
                "javaVendor",
                "minecraftVersion",
                "packOrder",
                "surfaceBiomes",
            )
        }
        identity.update(
            resolvedPresetSha256=inputs["preset"]["sha256"],
            resources=sorted(
                (item.get("resource", item["path"]), item["sha256"])
                for item in inventory["resources"]
            ),
        )
        if shared_identity is not None and shared_identity != identity:
            raise ValueError(
                "Regional tiles contain incompatible runtime or resource identities"
            )
        shared_identity = identity
        from source_quality import verify_quality

        quality = verify_quality(attempt_root, VerifiedTile(receipt, {}), request)
        if quality is not None:
            if inventory.get("sourceQuality") != receipt["sourceQuality"]:
                raise ValueError(
                    "Regional inventory and receipt source evidence disagree"
                )
            for record in quality["generationInventory"]["inventory"]["records"]:
                key = tuple(
                    record.get(name)
                    for name in ("dataset", "provider", "zoom", "resource")
                )
                versions = source_versions.setdefault(key, set())
                versions.update(
                    (version["sha256"], version["bytes"])
                    for version in record["versions"]
                )
                if len(versions) > 1:
                    raise ValueError(
                        "Regional tiles contain mixed consumed source byte versions"
                    )
        owner.update(
            receipt=receipt, attemptRoot=attempt_root, reference=result["tile"]
        )
        # Owner boundaries can bisect a coarse cell: select its retained cell
        # window, including the part outside the owner's physical rectangle.
        cell_bounds = dict(
            minX=grid["anchorX"] + window["minColumn"] * grid["blocksPerPixel"],
            minZ=grid["anchorZ"] + window["minRow"] * grid["blocksPerPixel"],
            maxXExclusive=min(
                grid["blockBounds"]["maxXExclusive"],
                grid["anchorX"] + window["maxColumnExclusive"] * grid["blocksPerPixel"],
            ),
            maxZExclusive=min(
                grid["blockBounds"]["maxZExclusive"],
                grid["anchorZ"] + window["maxRowExclusive"] * grid["blocksPerPixel"],
            ),
        )
        if selection is None or intersects(cell_bounds, selection):
            _, tile = verify_worker_result(attempt_root, request)
            if selected_settings is not None and selected_settings != tile.settings:
                raise ValueError(
                    "Selected regional tiles have different effective settings"
                )
            selected_settings = tile.settings
            owner["tile"] = tile
    outcomes, coverage = index.get("tileOutcomes"), index.get("coverage")
    if (
        not isinstance(outcomes, dict)
        or set(outcomes) != set(owners)
        or any(
            value not in ("pending", "complete", "failed", "interrupted")
            for value in outcomes.values()
        )
        or {name for name, value in outcomes.items() if value == "complete"} != seen
    ):
        raise ValueError("Regional tile outcomes differ from completed receipts")
    if index["status"] != (
        "complete" if len(seen) == len(owners) else "partial"
    ) or not isinstance(coverage, dict):
        raise ValueError("Regional index status differs from coverage")
    for key, expected in (
        ("plannedTiles", len(owners)),
        ("completeTiles", len(seen)),
        ("failedTiles", sum(v == "failed" for v in outcomes.values())),
        ("interruptedTiles", sum(v == "interrupted" for v in outcomes.values())),
        ("plannedSamples", grid["width"] * grid["height"]),
        ("completedSamples", completed),
        ("validSamples", valid),
        ("missingSamples", grid["width"] * grid["height"] - valid),
    ):
        if type(coverage.get(key)) is not int or coverage[key] != expected:
            raise ValueError(f"Regional coverage has an incorrect {key}")
    if coverage.get("complete") is not (len(seen) == len(owners)):
        raise ValueError("Regional completion flag differs from tile coverage")
    # An entirely pending region still exposes the required fields as unavailable.
    for name in BASE_FIELDS:
        fields.setdefault(
            name,
            {
                "units": "block-y"
                if name.endswith("Y")
                else "enum"
                if name == "waterBodyKind"
                else "boolean"
            },
        )
    return grid, owners, fields, plan


def _comparison_plane(root, metadata, count, shape, *, validity=False):
    primitive = metadata.get("primitive") if isinstance(metadata, dict) else None
    if primitive not in PRIMITIVES or (validity and primitive != "uint8"):
        raise ValueError("Unsupported comparison primitive")
    size, _ = PRIMITIVES[primitive]
    if (
        metadata.get("compression") != "gzip"
        or metadata.get("byteOrder") != "little-endian"
        or type(metadata.get("decodedBytes")) is not int
        or metadata["decodedBytes"] != count * size
    ):
        raise ValueError("Comparison plane length or encoding differs from its grid")
    if not validity and metadata.get("shape") != shape:
        raise ValueError("Comparison plane shape differs from its grid")
    path = verify_reference(root, metadata)
    if filesystem_path(path).stat().st_size > count * size + 65536:
        raise ValueError("Comparison plane exceeds its compressed byte budget")
    return path


def _decode_comparison(path, metadata, count, window, selected=None):
    size, typecode = PRIMITIVES[metadata["primitive"]]
    limit = count * size
    decoder, result, total = zlib.decompressobj(31), bytearray(), 0
    checksum = hashlib.sha256()
    c0, r0, c1, r1, width = window

    def retain(decoded, start):
        stop = start + len(decoded)
        if selected is not None:
            first = bisect_left(selected, start // size)
            last = bisect_left(selected, (stop + size - 1) // size)
            for index in selected[first:last]:
                lo, hi = max(start, index * size), min(stop, (index + 1) * size)
                if lo < hi:
                    result.extend(decoded[lo - start : hi - start])
            return
        first_row, last_row = start // (width * size), (stop - 1) // (width * size)
        for row in range(max(r0, first_row), min(r1 - 1, last_row) + 1):
            lo = max(start, (row * width + c0) * size)
            hi = min(stop, (row * width + c1) * size)
            if lo < hi:
                result.extend(decoded[lo - start : hi - start])

    try:
        with filesystem_path(path).open("rb") as stream:
            for chunk in iter(lambda: stream.read(65536), b""):
                checksum.update(chunk)
                while chunk:
                    decoded = decoder.decompress(chunk, min(65536, limit - total + 1))
                    retain(decoded, total)
                    total += len(decoded)
                    if total > limit or decoder.unused_data:
                        raise ValueError(
                            "Comparison plane exceeds its grid or has trailing streams"
                        )
                    chunk = decoder.unconsumed_tail
        if not decoder.eof or total != limit:
            raise ValueError("Truncated comparison plane or wrong decoded length")
        if checksum.hexdigest() != metadata["sha256"]:
            raise ValueError("Comparison plane SHA-256 changed while reading")
    except zlib.error as error:
        raise ValueError("Invalid comparison gzip stream") from error
    values = array(typecode)
    values.frombytes(result)
    if sys.byteorder != "little" and size > 1:
        values.byteswap()
    return values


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
        self._rows, self._cache = {}, OrderedDict()
        self._selected_indexes = self._selected_offsets = None
        self._comparison_cache_bytes = 0
        for key, owner in self._owners.items():
            window = owner["sampleWindow"]
            for row in range(window["minRow"], window["maxRowExclusive"]):
                self._rows.setdefault(row, []).append(
                    (window["minColumn"], window["maxColumnExclusive"], key)
                )
        for row in self._rows:
            self._rows[row].sort()

    def assert_unchanged(self):
        if digest(self.index_path) != self.index_sha256:
            raise ValueError("Parent index changed during inspection")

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
        intervals = self._rows.get(row, [])
        position = (
            bisect_right(intervals, (column, self.grid["width"] + 1, chr(0x10FFFF))) - 1
        )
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
                cached[validity_name] = array(
                    "B", tile.planes[validity_name].iter_values()
                )
            cached[name] = array(
                {"int32": "i", "uint32": "I", "uint8": "B"}[plane.metadata["type"]],
                plane.iter_values(),
            )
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
            values = _decode_comparison(
                bundle_path(self.root, metadata["path"]),
                metadata,
                count,
                self._window,
                self._selected_indexes,
            )
            codes = _decode_comparison(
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
                code = VALIDITY[arrays[metadata["validity"]][offset]]
                if code == "valid":
                    value = arrays[name][offset]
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


def load_source(path, block_bounds=None):
    """Load one supported manifest; reject versions before inspecting planes."""
    path = Path(path).resolve(strict=True)
    if path.is_dir():
        candidates = [
            path / name
            for name in ("preview.json", "comparison.json")
            if (path / name).is_file()
        ]
        if len(candidates) != 1:
            raise ValueError(
                "Inspection directory requires exactly one supported manifest"
            )
        index_path = candidates[0]
    else:
        index_path = path
    root, pinned = index_path.parent, digest(index_path)
    index = read_json(index_path, max_bytes=64 * 1024 * 1024)
    kind = index.get("kind")
    if kind not in ("preview", "preview-regional", "preview-comparison"):
        raise ValueError(f"Unsupported inspection manifest kind: {kind}")
    entry(index, kind)
    if block_bounds is not None:
        block_bounds = dict(block_bounds)
    if kind == "preview":
        if index_path.name != "preview.json":
            raise ValueError("Preview entry point must be preview.json")
        index, tile = read_preview(root)
        grid = _grid(
            dict(
                tile.receipt["grid"],
                blockBounds=tile.receipt["blockBounds"],
                zoom=tile.effective_settings()["zoom"],
            )
        )
        owner = dict(
            id="0000",
            bounds=tile.receipt["blockBounds"],
            sampleWindow=dict(
                minColumn=0,
                maxColumnExclusive=grid["width"],
                minRow=0,
                maxRowExclusive=grid["height"],
            ),
            tile=tile,
            receipt=tile.receipt,
            attemptRoot=root,
            reference=index["tiles"][0],
        )
        fields = {
            name: _public_metadata(plane.metadata)
            for name, plane in tile.planes.items()
            if plane.metadata.get("role") != "validity"
        }
        source = InspectionSource(
            root, index_path, index, grid, fields, {"0000": owner}
        )
    elif kind == "preview-regional":
        grid, owners, fields, plan = _regional(root, index, block_bounds)
        source = InspectionSource(root, index_path, index, grid, fields, owners)
        source.input_hashes.update(
            codeIdentity=plan.get("codeIdentity"),
            resources=plan.get("resources"),
            scenario=plan.get("scenario"),
        )
        source.coverage["verificationScope"] = (
            "All owner/receipt metadata; numeric payloads only for intersecting requested tiles."
        )
    else:
        if index.get("status") != "complete":
            raise ValueError("Comparison has no completed aligned numeric products")
        if index.get("classification") not in ("controlled", "descriptive"):
            raise ValueError(
                "Comparison requires explicit controlled or descriptive attribution"
            )
        parents = index.get("parents")
        if not isinstance(parents, dict) or set(parents) != {"before", "after"}:
            raise ValueError("Comparison requires both immutable parent links")
        for parent in parents.values():
            if (
                not isinstance(parent, dict)
                or not isinstance(parent.get("id"), str)
                or not parent["id"]
                or not isinstance(parent.get("indexSha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", parent["indexSha256"])
            ):
                raise ValueError("Comparison parent identity or digest is invalid")
        grid = _grid(index.get("grid"))
        products = index.get("products")
        if not isinstance(products, dict):
            raise ValueError("Comparison has no numeric product references")
        planes = read_json(
            verify_reference(root, products.get("planes")), max_bytes=16 * 1024 * 1024
        )
        entry(planes, "preview-comparison-planes")
        if planes["id"] != index["id"] or planes.get("grid") != index.get("grid"):
            raise ValueError("Comparison planes have a different parent or grid")
        metadata = planes.get("fields")
        if not isinstance(metadata, dict) or not 1 <= len(metadata) <= 16:
            raise ValueError("Comparison requires a bounded numeric field inventory")
        if not isinstance(index.get("fields"), dict) or set(index["fields"]) != set(
            metadata
        ):
            raise ValueError(
                "Comparison field summaries differ from retained plane inventory"
            )
        count, shape = grid["width"] * grid["height"], [grid["height"], grid["width"]]
        paths = set()
        for name, field in metadata.items():
            if not isinstance(name, str) or not re.fullmatch(
                r"[A-Za-z][A-Za-z0-9_-]{0,63}", name
            ):
                raise ValueError("Unsupported comparison field name")
            for path in (
                _comparison_plane(root, field, count, shape),
                _comparison_plane(
                    root, field.get("validity"), count, shape, validity=True
                ),
            ):
                if path in paths:
                    raise ValueError("Comparison planes must not alias payloads")
                paths.add(path)
            if field.get("role") not in ("signed-delta", "transition"):
                raise ValueError("Unknown comparison plane role")
            if field["role"] == "signed-delta" and (
                field.get("primitive") != "int64"
                or field.get("units") != "block-y-delta"
            ):
                raise ValueError("Comparison deltas need int64 block-y-delta units")
            if field["role"] == "transition":
                dictionary = field.get("dictionary")
                if (
                    field.get("primitive") != "uint32"
                    or field.get("units") != "transition-index"
                    or not isinstance(dictionary, list)
                    or len(dictionary) > 65536
                    or any(
                        not isinstance(value, str) or len(value) > 2048
                        for value in dictionary
                    )
                    or len(dictionary) != len(set(dictionary))
                ):
                    raise ValueError("Comparison transition dictionary is invalid")
        source = InspectionSource(
            root,
            index_path,
            index,
            grid,
            {name: _public_metadata(field) for name, field in metadata.items()},
            comparison=metadata,
            selection=block_bounds,
        )
        source.coverage = {
            name: value.get("coverage", {})
            for name, value in index.get("fields", {}).items()
        }
    if digest(index_path) != pinned:
        raise ValueError("Parent index changed while reading inspection inputs")
    source.index_sha256 = pinned
    source.parent["indexSha256"] = pinned
    return source
