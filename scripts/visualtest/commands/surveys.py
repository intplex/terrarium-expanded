"""Command adapters for surveys."""

from __future__ import annotations

import argparse

from ..runtime import paths


def survey(args: argparse.Namespace) -> int:
    """Keep survey planning/reporting offline; execution uses the same CLI."""
    import json

    def announce(summary):
        fields = (
            "surveyId",
            "plannedTiles",
            "completedTiles",
            "failedTiles",
            "tileCounts",
            "coverage",
            "comparability",
        )
        print(
            json.dumps(
                {
                    "report": str(args.directory / "report.html"),
                    "summary": (
                        summary
                        if args.output_level == "debug"
                        else {key: summary[key] for key in fields if key in summary}
                    ),
                }
            )
        )

    if args.survey_action == "plan":
        from visualtest.surveys.plan import plan_survey

        scenario = paths.input_path(args.scenario)
        if not scenario.is_file():
            filename = (
                args.scenario
                if args.scenario.endswith(".json")
                else args.scenario + ".json"
            )
            scenario = (
                paths.PROJECT_ROOT
                / "fabric/src/gametest/resources/scenarios"
                / filename
            )
        bounds = (
            [-141, 65, -60, 84] if args.preset == "canadian-arctic" else args.bounds
        )
        block_bounds = (
            dict(
                zip(
                    ("minX", "minZ", "maxXExclusive", "maxZExclusive"),
                    args.block_bounds,
                )
            )
            if args.block_bounds
            else None
        )
        plan = plan_survey(
            args.output,
            scenario=scenario,
            bounds=bounds,
            block_bounds=block_bounds,
            zoom=args.zoom,
            tile_blocks=args.tile_blocks,
            sample_grid=args.sample_grid,
            survey_id=args.id,
            evidence_mode=args.evidence,
            captures=args.screenshots,
            blocks_per_pixel=args.blocks_per_pixel,
            structures=(
                None if args.structures == "scenario" else args.structures == "on"
            ),
            backend=args.backend,
        )
        print(
            json.dumps(
                {
                    "plan": str(args.output / "plan.json"),
                    "surveyId": plan["surveyId"],
                    "mode": plan["mode"],
                    "evidenceMode": plan.get("evidenceMode", "diagnostics"),
                    "requestedBackend": plan.get("requestedBackend", "client"),
                    "resolvedBackend": plan.get("resolvedBackend", "client"),
                    "coverage": plan["coverage"],
                    "cost": plan["cost"],
                }
            )
        )
        return 0
    if args.survey_action == "run":
        from visualtest.surveys.report import build_survey_report
        from visualtest.surveys.runner import execute_survey

        runner_options = {
            "java_home": str(args.java_home) if args.java_home else None,
            "gradle_user_home": (
                str(args.gradle_user_home) if args.gradle_user_home else None
            ),
            "eula": str(args.eula) if args.eula else None,
            "offline": args.offline,
            "visual_tests": args.visual_tests,
        }
        result = execute_survey(
            args.directory,
            max_tiles=args.max_tiles,
            tile_ids=args.tile,
            runner_options=runner_options,
            geography=args.geography,
            source_provenance=args.source_provenance,
            export=not args.no_export,
            retry_failed=args.retry_failed,
            retry_interrupted=args.retry_interrupted,
            continue_on_failure=args.continue_on_failure,
            keep_scratch=args.keep_worlds,
        )
        summary = build_survey_report(args.directory, max_captures=6)
        announce(summary)
        return result
    from visualtest.surveys.report import build_survey_report

    summary = build_survey_report(args.directory, max_captures=args.max_captures)
    announce(summary)
    if args.require_complete:
        if summary.get("failedTiles", 0):
            return 3
        if summary.get("completedTiles") != summary.get("plannedTiles"):
            return 2
    return 0
