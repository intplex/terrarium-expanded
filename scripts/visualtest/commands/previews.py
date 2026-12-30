"""Command adapters for previews."""

from __future__ import annotations

import argparse
import contextlib
import sys

from ..runtime import paths, process
from ..runtime.errors import CommandError


def preview(args: argparse.Namespace) -> int:
    """Sample production terrain without a server, client or world directory."""
    import json

    from visualtest.previews.bundle import BOUND_KEYS
    from visualtest.previews.bundle.constants import DENSE_GENERATION
    from visualtest.previews.controller import execute_preview
    from visualtest.previews.options import (
        DEFAULT_SOURCE_CACHE_MB,
        DEFAULT_WORKERS,
        MAX_WORKERS,
        execution_options,
    )
    from visualtest.previews.regional import (
        execute_regional_preview,
        plan_regional_preview,
    )
    from visualtest.previews.sampling import sample_percent
    from visualtest.runtime.timing import Timings

    def launch(request):
        with contextlib.redirect_stdout(sys.stderr):
            return process.gradle(
                args, [":common:javaPreview"], {"previewRequest": str(request)}
            )

    if args.max_tiles is not None and not 1 <= args.max_tiles <= 4096:
        raise CommandError("--max-tiles must be strictly positive and at most 4096")
    if args.workers is not None and not 1 <= args.workers <= MAX_WORKERS:
        raise CommandError(f"--workers must be in 1..{MAX_WORKERS}")
    options = execution_options(
        DEFAULT_WORKERS if args.workers is None else args.workers,
        DEFAULT_SOURCE_CACHE_MB
        if args.source_cache_mb is None
        else args.source_cache_mb,
        False if args.keep_source_cache is None else args.keep_source_cache,
    )
    if args.resume:
        if (
            any(
                value is not None
                for value in (
                    args.scenario,
                    args.output,
                    args.bounds,
                    args.block_bounds,
                    args.preset,
                    args.zoom,
                    args.tile_blocks,
                    args.blocks_per_pixel,
                    args.layers,
                    args.sample_percent,
                    args.map_details,
                    args.uncertainty_overlay,
                )
            )
            or args.plan_only
            or args.source_provenance
        ):
            raise CommandError(
                "--resume inherits the frozen plan; do not supply scenario, area, zoom, resolution, sample-percent, layers, output or --plan-only"
            )
        return execute_regional_preview(
            args.resume,
            project=paths.PROJECT_ROOT,
            runner=launch,
            max_tiles=args.max_tiles or 1,
            workers=args.workers,
            source_cache_mb=args.source_cache_mb,
            keep_source_cache=args.keep_source_cache,
            retry_failed=args.retry_failed,
            retry_interrupted=args.retry_interrupted,
            tile_ids=args.tile,
        )
    if not args.output:
        raise CommandError("A new preview requires --output")
    if args.retry_failed or args.retry_interrupted or args.tile:
        raise CommandError("Retry and tile selection options require --resume")
    if not args.scenario and not any((args.bounds, args.block_bounds, args.preset)):
        raise CommandError("Supply --scenario or an explicit area selector")
    scenario_name = args.scenario or "gibraltar-z10-vanilla"
    scenario = paths.input_path(scenario_name)
    if not scenario.is_file():
        filename = (
            scenario_name
            if scenario_name.endswith(".json")
            else scenario_name + ".json"
        )
        scenario = (
            paths.PROJECT_ROOT / "fabric/src/gametest/resources/scenarios" / filename
        )
    if not scenario.is_file():
        raise CommandError(f"Scenario not found: {scenario_name}")
    bounds = dict(zip(BOUND_KEYS, args.block_bounds)) if args.block_bounds else None
    regional = (
        args.plan_only
        or args.bounds is not None
        or args.preset is not None
        or args.zoom is not None
        or args.tile_blocks is not None
        or args.max_tiles is not None
        or args.sample_percent is not None
        or args.scenario is None
        or bounds is not None
        and (
            bounds["maxXExclusive"] - bounds["minX"] > 512
            or bounds["maxZExclusive"] - bounds["minZ"] > 512
        )
    )
    if regional:
        timing = Timings(scope="python-preview")
        with timing.phase("planning"):
            plan = plan_regional_preview(
                args.output,
                scenario=scenario.resolve(),
                project=paths.PROJECT_ROOT,
                bounds=args.bounds,
                block_bounds=bounds,
                preset=args.preset,
                zoom=args.zoom,
                spacing=args.blocks_per_pixel or 1,
                tile_blocks=512 if args.tile_blocks is None else args.tile_blocks,
                layers=args.layers,
                workers=options["workers"],
                source_cache_mb=options["sourceCacheMb"],
                keep_source_cache=options["keepSourceCache"],
                source_provenance=args.source_provenance,
                map_details=args.map_details or "none",
                uncertainty_overlay=args.uncertainty_overlay != "off",
                sample_percent=100
                if args.sample_percent is None
                else sample_percent(args.sample_percent),
            )
        if args.plan_only:
            timing.write(args.output)
        print(
            json.dumps(
                {
                    "plan": str(args.output / "plan.json"),
                    "id": plan["id"],
                    "grid": plan["globalGrid"],
                    "overviewGrid": plan.get("overviewGrid", plan["globalGrid"]),
                    "generationMode": plan.get("generationMode"),
                    "cost": plan["cost"],
                    "executionTileBudget": args.max_tiles or 1,
                    "timings": timing.summary(),
                }
            )
        )
        if args.plan_only:
            return 0
        return execute_regional_preview(
            args.output,
            project=paths.PROJECT_ROOT,
            runner=launch,
            max_tiles=args.max_tiles or 1,
            workers=args.workers,
            source_cache_mb=args.source_cache_mb,
            keep_source_cache=args.keep_source_cache,
            timing=timing,
        )

    return execute_preview(
        args.output,
        scenario=scenario.resolve(),
        project=paths.PROJECT_ROOT,
        bounds=bounds,
        spacing=1,
        layers=args.layers,
        source_provenance=args.source_provenance,
        map_details=args.map_details or "none",
        uncertainty_overlay=args.uncertainty_overlay != "off",
        runner=launch,
        workers=options["workers"],
        source_cache_mb=options["sourceCacheMb"],
        keep_source_cache=options["keepSourceCache"],
        generation_mode=DENSE_GENERATION,
        overview_minimum_spacing=args.blocks_per_pixel or 1,
        sample_percent=100
        if args.sample_percent is None
        else sample_percent(args.sample_percent),
    )


def image(args: argparse.Namespace) -> int:
    import json

    from visualtest.maps.region_image import export_images

    result = export_images(
        args.preview,
        args.output,
        args.layers,
        block_bounds=args.block_bounds,
        geographic_bounds=args.bounds,
        minimum_spacing=args.blocks_per_pixel,
        scale=args.scale,
    )
    print(json.dumps(result, allow_nan=False))
    return 0


def render(args: argparse.Namespace) -> int:
    """Render retained verified planes without invoking a terrain producer."""
    from visualtest.previews.controller import execute_render

    return execute_render(
        args.preview,
        args.output,
        args.layers,
        map_details=args.map_details,
        uncertainty_overlay=args.uncertainty_overlay != "off",
    )


def compare(args: argparse.Namespace) -> int:
    from visualtest.analysis.comparison import execute_compare

    return execute_compare(
        args.before,
        args.after,
        args.output,
        allow_changes=args.allow_change,
        require_controlled=args.require_controlled,
    )


def parity(args: argparse.Namespace) -> int:
    from visualtest.analysis.parity import run_parity

    code = run_parity(args.preview, args.run, args.output)
    if code == 1:
        from visualtest.previews.bundle import read_json

        report = read_json(args.output / "parity.json")
        print(
            "visualtest: " + report.get("error", "Parity execution failed"),
            file=sys.stderr,
        )
    print(f"Parity evidence: {args.output} (exit {code})")
    return code


def inspect(args: argparse.Namespace) -> int:
    from visualtest.analysis.query import execute_inspect

    return execute_inspect(args)
