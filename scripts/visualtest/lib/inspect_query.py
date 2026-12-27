"""Deterministic, bounded offline queries; no producer is invoked."""

from __future__ import annotations

import base64
from fractions import Fraction
import hashlib
from html import escape
from itertools import islice
import json
from pathlib import Path
import sys

from outcomes import conclusion_exit_code, evaluate_expectations
from typing import Any


from preview_bundle import BOUND_KEYS, digest, filesystem_path, read_json

MAX_RECORDS = 1000
MAX_SCAN = 262144
KNOWN_FIELDS = frozenset(
    (
        "terrainY",
        "effectiveSolidTopY",
        "oceanMask",
        "inlandWaterInterior",
        "waterBodyKind",
        "inlandWaterY",
        "mappedWaterSurfaceY",
        "waterDataComplete",
        "inlandWaterEnabled",
        "sourceWaterDataAvailable",
        "sourceWaterPixelKnown",
        "biomeId",
        "waterPresence",
        "coverage",
        "sourceSupport",
    )
)


def _encoded(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _intersection(a, b):
    result = dict(
        minX=max(a["minX"], b["minX"]),
        minZ=max(a["minZ"], b["minZ"]),
        maxXExclusive=min(a["maxXExclusive"], b["maxXExclusive"]),
        maxZExclusive=min(a["maxZExclusive"], b["maxZExclusive"]),
    )
    if (
        result["minX"] >= result["maxXExclusive"]
        or result["minZ"] >= result["maxZExclusive"]
    ):
        return None
    return result


def _bounds(values):
    result = dict(zip(BOUND_KEYS, values))
    if any(type(v) is not int or not -(1 << 63) <= v < (1 << 63) for v in values):
        raise ValueError("Coordinates must be signed 64-bit integers")
    if (
        result["minX"] >= result["maxXExclusive"]
        or result["minZ"] >= result["maxZExclusive"]
    ):
        raise ValueError("Block bounds require increasing half-open X and Z intervals")
    return result


def _selection(args):
    if args.rank is not None and (args.at is not None or args.transect is not None):
        raise ValueError("--rank can be combined with --block-bounds only")
    if args.at is not None:
        x, z = args.at
        return "point", {"x": x, "z": z}, _bounds((x, z, x + 1, z + 1))
    if args.transect is not None:
        x0, z0, x1, z1 = args.transect
        bounds = _bounds((min(x0, x1), min(z0, z1), max(x0, x1) + 1, max(z0, z1) + 1))
        return (
            "transect",
            {"from": {"x": x0, "z": z0}, "to": {"x": x1, "z": z1}},
            bounds,
        )
    bounds = _bounds(args.block_bounds) if args.block_bounds is not None else None
    if args.rank is not None:
        return "ranked", {"rank": args.rank, "blockBounds": bounds}, bounds
    if bounds is not None:
        return "rectangle", {"blockBounds": bounds}, bounds
    return "summary", {}, None


def _cell_for(grid, x, z):
    bounds, spacing = grid["blockBounds"], grid["blocksPerPixel"]
    return int((x - bounds["minX"]) // spacing), int((z - bounds["minZ"]) // spacing)


def rectangle_cells(grid, bounds, offset=0):
    """Visit selected row-major cells starting directly at a page offset.

    A continuation never decodes or visits preceding samples. Block rectangles
    select intersected retained cells, including coarse clipped edge cells.
    """
    parent, spacing = grid["blockBounds"], grid["blocksPerPixel"]
    clipped = _intersection(parent, bounds)
    if clipped is None:
        return
    c0 = (clipped["minX"] - parent["minX"]) // spacing
    r0 = (clipped["minZ"] - parent["minZ"]) // spacing
    c1 = (clipped["maxXExclusive"] - parent["minX"] + spacing - 1) // spacing
    r1 = (clipped["maxZExclusive"] - parent["minZ"] + spacing - 1) // spacing
    width = c1 - c0
    for index in range(offset, width * (r1 - r0)):
        row, column = divmod(index, width)
        yield c0 + column, r0 + row


def transect_cells(grid, endpoints):
    """Exact cell intersections, excluding corner-only touches; retain endpoints."""
    x0, z0, x1, z1 = endpoints
    dx, dz = x1 - x0, z1 - z0
    bounds, spacing = grid["blockBounds"], grid["blocksPerPixel"]
    lo, hi = Fraction(0), Fraction(1)
    for start, delta, lower, upper in (
        (x0, dx, bounds["minX"], bounds["maxXExclusive"]),
        (z0, dz, bounds["minZ"], bounds["maxZExclusive"]),
    ):
        if delta == 0:
            if not lower <= start < upper:
                return
        else:
            a, b = sorted(
                (Fraction(lower - start, delta), Fraction(upper - start, delta))
            )
            lo, hi = max(lo, a), min(hi, b)
    if lo > hi or (lo == hi and lo not in (0, 1)):
        return
    breaks = {lo, hi}
    for start, delta, anchor in ((x0, dx, bounds["minX"]), (z0, dz, bounds["minZ"])):
        if not delta:
            continue
        a, b = sorted((start + delta * lo, start + delta * hi))
        first, last = int((a - anchor) // spacing) + 1, int((b - anchor) // spacing)
        if last - first > MAX_SCAN:
            raise ValueError("Transect exceeds 262144 cells; select a shorter line")
        for index in range(first, last + 1):
            t = Fraction(anchor + index * spacing - start, delta)
            if lo < t < hi:
                breaks.add(t)
    ordered = sorted(breaks)
    if len(ordered) > MAX_SCAN + 1:
        raise ValueError("Transect exceeds 262144 intersected cells")
    points = [lo, *((a + b) / 2 for a, b in zip(ordered, ordered[1:])), hi]
    previous = None
    for t in points:
        x, z = x0 + t * dx, z0 + t * dz
        if (
            bounds["minX"] <= x < bounds["maxXExclusive"]
            and bounds["minZ"] <= z < bounds["maxZExclusive"]
        ):
            cell = _cell_for(grid, x, z)
            if cell != previous:
                yield cell
                previous = cell


def _offset(token, signature, parent_digest):
    if token is None:
        return 0
    if not isinstance(token, str) or len(token) > 4096:
        raise ValueError("Invalid continuation token")
    try:
        document = json.loads(
            base64.b64decode(token.encode(), altchars=b"-_", validate=True)
        )
    except (ValueError, UnicodeError) as error:
        raise ValueError("Invalid continuation token") from error
    if not isinstance(document, dict) or set(document) != {
        "schemaVersion",
        "query",
        "parent",
        "offset",
    }:
        raise ValueError("Invalid continuation fields")
    if (
        type(document["schemaVersion"]) is not int
        or document["schemaVersion"] != 1
        or document["query"] != signature
        or document["parent"] != parent_digest
    ):
        raise ValueError(
            "Continuation query or parent digest changed; start a new query"
        )
    offset = document["offset"]
    if type(offset) is not int or not 0 <= offset <= 16777216:
        raise ValueError("Invalid continuation offset")
    return offset


def _token(offset, signature, parent_digest):
    return base64.urlsafe_b64encode(
        _encoded(
            dict(schemaVersion=1, query=signature, parent=parent_digest, offset=offset)
        )
    ).decode()


def _metric(value, units, support, **extra):
    return dict(
        value=value,
        units=units,
        supportSamples=support if type(support) is int else 0,
        minimumSamples=1,
        **extra,
    )


def _metrics(records, fields, *, controlled=True):
    valid = sum(record.get("status") == "observed" for record in records)
    metrics = {
        "query.returnedSamples": _metric(len(records), "samples", valid),
        "query.validSamples": _metric(valid, "samples", valid),
    }
    for name, metadata in fields.items():
        if (
            metadata.get("dictionary")
            or metadata.get("codes")
            or name in ("biomeId", "waterBodyKind")
        ):
            continue
        values = [
            record.get("fields", {}).get(name)
            for record in records
            if record.get("validity", {}).get(name) == "valid"
        ]
        values = [value for value in values if type(value) in (int, float)]
        for suffix, function in (("minimum", min), ("maximum", max)):
            metrics[f"field.{name}.{suffix}"] = _metric(
                function(values) if values else None,
                metadata.get("units", "unknown"),
                len(values),
                supported=controlled,
            )
    return metrics


def _followup(source, lead):
    point, bounds = lead["sampled"], source.grid["blockBounds"]
    x, z = point["x"], point["z"]
    rectangle = dict(
        minX=max(bounds["minX"], x - 16),
        minZ=max(bounds["minZ"], z - 16),
        maxXExclusive=min(bounds["maxXExclusive"], x + 17),
        maxZExclusive=min(bounds["maxZExclusive"], z + 17),
    )
    argv = [
        "python",
        "scripts/visualtest/cli.py",
        "inspect",
        str(source.root),
        "--at",
        str(x),
        str(z),
    ]
    suggested: dict[str, Any] = dict(
        blockBounds=rectangle, sample=point, queryArgv=argv, executesAutomatically=False
    )
    if source.grid["blocksPerPixel"] > 1:
        suggested.update(
            nextStep="finer-sampling-first",
            blocksPerPixel=1,
            explanation="Coarse cells can hide narrow features. Sample this rectangle at spacing 1 before selecting Minecraft verification.",
        )
    else:
        suggested.update(
            nextStep="explicit-verification",
            integrationStatus="available",
            verificationArguments=[
                "--block-bounds",
                *[str(rectangle[key]) for key in BOUND_KEYS],
            ],
            explanation="Select a verification probe explicitly and use these bounds with a retained preview parent; these arguments do not launch Minecraft.",
        )
        if lead.get("rankKind") in (
            "water-plateau",
            "water-gain",
            "water-loss",
            "ocean-flip",
            "ocean-boundary",
        ):
            suggested["verificationArguments"].append("--water-placement")
    return suggested


def _retain(output, finding, root):
    output, root = Path(output).resolve(), Path(root).resolve()
    roots = [root]
    for parent in finding["inputHashes"].get("parents", {}).values():
        if isinstance(parent, dict) and isinstance(parent.get("root"), str):
            roots.append(Path(parent["root"]).resolve())
    if any(
        output == parent
        or output.is_relative_to(parent)
        or parent.is_relative_to(output)
        for parent in roots
    ):
        raise ValueError("Inspection output must be separate from its parent bundles")
    filesystem_path(output).mkdir(parents=True, exist_ok=False)
    filesystem_path(output / "coordinates.svg").write_text(
        _image(finding), encoding="utf-8"
    )
    finding["artifacts"] = {
        "finding": str(output / "finding.json"),
        "report": str(output / "finding.md"),
        "image": str(output / "coordinates.svg"),
    }
    filesystem_path(output / "query.json").write_bytes(
        _encoded(finding["query"]) + b"\n"
    )
    filesystem_path(output / "finding.json").write_bytes(_encoded(finding) + b"\n")
    lines = [
        f"# Offline {finding['kind']} observation",
        "",
        f"Status: {finding['status']}.",
        "",
        f"Parent: `{finding['parent']['id']}`; SHA-256 `{finding['parent']['indexSha256']}`.",
        "",
        f"Returned {len(finding['records'])} records at {finding.get('blocksPerPixel', 'unknown')} blocks per retained sample.",
        "",
        "[Coordinate-linked image](coordinates.svg) · [Exact query](query.json) · [Finding](finding.json)",
        "",
        "Cells describe retained samples. Unobserved cells are gaps; mapped terrain is not placed-block evidence.",
        "",
        "| Sample X | Sample Z | Status | Observation |",
        "| --- | --- | --- | --- |",
    ]
    for record in finding["records"]:
        point = record.get("sampled") or {}
        observation = record.get("fields", record.get("observations", {}))
        rendered = (
            json.dumps(observation, ensure_ascii=True)
            .replace("|", "&#124;")
            .replace("`", "&#96;")
        )
        lines.append(
            f"| {point.get('x', '?')} | {point.get('z', '?')} | {record.get('status', 'observed')} | {rendered} |"
        )
    lines.extend(
        [
            "",
            "Parent outcomes:",
            "",
            "```json",
            json.dumps(finding["parentOutcomes"], indent=2),
            "```",
            "",
            "Declared checks:",
            "",
            "```json",
            json.dumps(finding["expectationEvaluation"], indent=2),
            "```",
            "",
        ]
    )
    filesystem_path(output / "finding.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )


def _image(finding):
    bounds = finding.get("clippedBlockBounds") or finding.get("grid", {}).get(
        "blockBounds"
    )
    if finding["kind"] == "point" and finding["records"]:
        bounds = finding["records"][0].get("cell", {}).get("blockBounds", bounds)
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 700">',
        '<rect width="1100" height="700" fill="#172029"/>',
        '<g font-family="monospace" font-size="15" fill="white">',
        f'<text x="20" y="25">{escape(finding["kind"])}; north up; retained cells only</text>',
    ]
    if bounds:
        w, h = (
            bounds["maxXExclusive"] - bounds["minX"],
            bounds["maxZExclusive"] - bounds["minZ"],
        )
        scale = min(1000 / w, 580 / h)
        svg.append(
            f'<text x="20" y="50">X [{bounds["minX"]},{bounds["maxXExclusive"]}); Z [{bounds["minZ"]},{bounds["maxZExclusive"]})</text>'
        )
        for record in finding["records"]:
            cell = record.get("blockBounds") or record.get("cell", {}).get(
                "blockBounds"
            )
            if cell is None:
                continue
            x = 30 + (cell["minX"] - bounds["minX"]) * scale
            z = 80 + (cell["minZ"] - bounds["minZ"]) * scale
            rw = max(1, (cell["maxXExclusive"] - cell["minX"]) * scale)
            rh = max(1, (cell["maxZExclusive"] - cell["minZ"]) * scale)
            colour = (
                "#73baac"
                if record.get("status", "observed") == "observed"
                else "#c27b7b"
            )
            title = escape(
                json.dumps(
                    {
                        "sampled": record.get("sampled"),
                        "cell": record.get("cell"),
                        "fields": record.get("fields"),
                        "score": record.get("score"),
                    }
                ),
                quote=True,
            )
            svg.append(
                f'<a href="finding.json"><rect x="{x:.3f}" y="{z:.3f}" width="{rw:.3f}" height="{rh:.3f}" fill="{colour}" stroke="#172029"><title>{title}</title></rect></a>'
            )
    svg.append("</g></svg>")
    return "".join(svg)


def run_inspection(args):
    """Return a finding and exit code, preserving producer and check outcomes."""
    from inspect_data import load_source
    from inspect_ranks import RANKS, rank_source

    if type(args.limit) is not int or not 1 <= args.limit <= MAX_RECORDS:
        raise ValueError("--limit must be between 1 and 1000")
    kind, requested, bounds = _selection(args)
    fields = args.fields.split(",") if args.fields is not None else None
    if fields is not None and (
        not 1 <= len(fields) <= 32
        or any(not name or len(name) > 80 for name in fields)
        or len(set(fields)) != len(fields)
    ):
        raise ValueError("--fields requires 1..32 unique comma-separated names")
    path = Path(args.bundle)
    if (
        path.is_dir()
        and sum(
            (path / name).is_file()
            for name in (
                "preview.json",
                "comparison.json",
                "verification.json",
                "parity.json",
            )
        )
        > 1
    ):
        raise ValueError("Inspection directory contains ambiguous entry points")
    result_file = path.is_file() and read_json(path, max_bytes=32 * 1024 * 1024).get(
        "kind"
    ) in (
        "terrain-verification",
        "verification",
        "preview-parity",
    )
    if (
        args.probe
        or result_file
        or (path / "verification.json").is_file()
        or (path / "parity.json").is_file()
    ):
        from inspect_results import load_result_source

        source = load_result_source(path, args.probe)
    else:
        source = load_source(path, block_bounds=bounds)
    if fields is not None and set(fields) - (KNOWN_FIELDS | source.fields.keys()):
        raise ValueError(
            "Unknown fields: "
            + ", ".join(sorted(set(fields) - (KNOWN_FIELDS | source.fields.keys())))
        )
    if args.output_level == "debug":
        print(
            f"inspect: verified {source.parent['kind']} {source.parent['id']} ({source.index_sha256})",
            file=sys.stderr,
        )
    footprint = source.grid["blockBounds"]
    clipped = _intersection(bounds or footprint, footprint)
    query = dict(
        kind=kind,
        requested=requested,
        fields=fields,
        limit=args.limit,
        probe=args.probe,
        clippedBlockBounds=clipped,
        metricScope="returned-page" if kind != "ranked" else "selected-rank-population",
        arguments=list(getattr(args, "invocation", [])),
    )
    signature = hashlib.sha256(
        _encoded(
            {
                key: query[key]
                for key in ("kind", "requested", "fields", "limit", "probe")
            }
        )
    ).hexdigest()
    offset = _offset(args.continuation, signature, source.index_sha256)
    selected_fields = (
        dict(source.fields)
        if fields is None
        else {
            name: source.fields.get(name, dict(units="unknown", status="unavailable"))
            for name in fields
        }
    )
    rank_result = None
    coordinates = None
    if kind == "summary":
        if offset:
            raise ValueError("Summary queries have no continuation")
        iterator = iter(())
    elif kind == "ranked":
        if args.rank not in RANKS:
            raise ValueError("Unknown rank; choose " + ", ".join(RANKS))
        rank_result = rank_source(source, args.rank, bounds=clipped or bounds)
        iterator = iter(rank_result["records"])
    elif kind == "point":
        coordinates = (
            iter(()) if clipped is None else iter([_cell_for(source.grid, *args.at)])
        )
    elif kind == "transect":
        coordinates = transect_cells(source.grid, args.transect)
    else:
        coordinates = (
            iter(())
            if clipped is None
            else rectangle_cells(source.grid, clipped, offset)
        )
    page_offset = 0 if kind == "rectangle" else offset
    if coordinates is not None:
        selected_cells = list(
            islice(coordinates, page_offset, page_offset + args.limit + 1)
        )
        select_cells = getattr(source, "select_cells", None)
        if callable(select_cells):
            select_cells(selected_cells)
        page: list[dict[str, Any]] = [
            source.cell(column, row, fields=fields) for column, row in selected_cells
        ]
    else:
        page = list(islice(iterator, page_offset, page_offset + args.limit + 1))
    has_more, records = len(page) > args.limit, page[: args.limit]
    if kind == "point" and records:
        records[0] = {
            **records[0],
            "requested": requested,
            "exact": records[0]["sampled"] == requested
            and records[0]["status"] == "observed",
        }
    for record in records:
        if kind == "ranked":
            record["suggestedFollowup"] = _followup(source, record)
    controlled = (
        source.index.get("classification") == "controlled"
        if source.index.get("kind") in ("preview-comparison", "preview-parity")
        else True
    )
    metrics = (
        rank_result["metrics"]
        if rank_result is not None
        else _metrics(records, selected_fields, controlled=controlled)
    )
    if not controlled:
        for detail in metrics.values():
            detail["supported"] = False
    if kind == "summary":
        support = source.coverage.get("validSamples", 0)
        metrics = {
            "coverage.validSamples": _metric(
                source.coverage.get("validSamples"), "samples", support
            ),
            "coverage.missingSamples": _metric(
                source.coverage.get("missingSamples"), "samples", support
            ),
        }
        if not controlled:
            for detail in metrics.values():
                detail["supported"] = False
    evaluation = (
        evaluate_expectations(read_json(args.expectations), metrics=metrics)
        if args.expectations
        else {
            "status": "not_requested",
            "description": "Observations only; no declared checks.",
            "checks": [],
        }
    )
    finding = dict(
        schemaVersion=1,
        kind=kind,
        status="observed"
        if evaluation["status"] == "not_requested"
        else evaluation["status"],
        phase=getattr(
            source,
            "phase",
            "comparison"
            if source.index.get("kind") == "preview-comparison"
            else "preview",
        ),
        parent=source.parent,
        inputHashes=source.input_hashes,
        parentOutcomes=source.outcomes,
        query=query,
        requested=requested,
        clippedBlockBounds=clipped,
        grid=source.grid,
        blocksPerPixel=source.grid["blocksPerPixel"],
        coverage=source.coverage,
        availableFields=selected_fields,
        units={
            name: detail.get("units", "unknown")
            for name, detail in selected_fields.items()
        },
        records=records,
        returnedRecords=len(records),
        availableMetrics=metrics,
        expectationEvaluation=evaluation,
        continuation=_token(offset + args.limit, signature, source.index_sha256)
        if has_more
        else None,
        worldCreated=False,
        networkAccessed=False,
    )
    if kind == "summary":
        finding["availableRanks"] = list(
            RANKS[:3]
            if source.index.get("kind") in ("preview", "preview-regional")
            else RANKS[3:]
            if source.index.get("kind") == "preview-comparison"
            else ()
        )
    if rank_result is not None:
        finding["queryCoverage"] = rank_result["coverage"]
    if kind == "point":
        if records:
            finding.update(records[0])
            finding["status"] = (
                records[0]["status"]
                if evaluation["status"] == "not_requested"
                else evaluation["status"]
            )
        else:
            finding.update(
                sampled=None,
                exact=False,
                fields={},
                missingReasons={"point": "outside-parent-footprint"},
            )
    if getattr(source, "probe_status", None):
        finding["probe"] = source.probe_status
    if digest(source.index_path) != source.index_sha256:
        raise ValueError("Parent index changed during inspection; start a new query")
    finding["exitCode"] = conclusion_exit_code(evaluation, args.require_conclusion)
    if args.output:
        _retain(args.output, finding, source.root)
    return finding, finding["exitCode"]


def execute_inspect(args):
    try:
        finding, code = run_inspection(args)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as error:
        print(f"inspect: {error}", file=sys.stderr)
        finding, code = (
            dict(
                schemaVersion=1,
                kind="error",
                status="invalid",
                error=str(error),
                exitCode=1,
            ),
            1,
        )
    print(json.dumps(finding, sort_keys=True, allow_nan=False))
    return code
