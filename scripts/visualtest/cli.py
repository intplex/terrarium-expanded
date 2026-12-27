#!/usr/bin/env python3
"""Public visualtest CLI; private backends retain their existing file protocols."""

from __future__ import annotations

import argparse
import contextlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

SCRIPT_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_ROOT.parents[1]
sys.path.insert(0, str(SCRIPT_ROOT / "lib"))


class CommandError(Exception):
    """A setup error shown without a Python traceback."""


def input_path(value: str) -> Path:
    """Resolve user paths before subprocesses switch to the repository root."""
    return Path(value).expanduser().resolve()


def execute(command: list[str], env: dict[str, str] | None = None) -> int:
    if "org.gradle.wrapper.GradleWrapperMain" in command:
        from console import run_gradle

        return run_gradle(command, cwd=PROJECT_ROOT, env=env)
    return subprocess.run(command, cwd=PROJECT_ROOT, env=env, check=False).returncode


def powershell(script: str, arguments: list[str]) -> int:
    executable = shutil.which("pwsh")
    if not executable:
        raise CommandError("PowerShell 7 (pwsh) is required for this command.")
    return execute(
        [executable, "-NoProfile", "-File", str(SCRIPT_ROOT / script), *arguments]
    )


def java_major(home: Path) -> int | None:
    release = home / "release"
    if not release.is_file():
        return None
    for line in release.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("JAVA_VERSION="):
            major = line.partition("=")[2].strip('"').partition(".")[0]
            return int(major) if major.isdecimal() else None
    return None


def java_launcher(args: argparse.Namespace) -> tuple[str, dict[str, str]]:
    """Respect an explicit JDK; fall back from an old inherited JDK to PATH."""
    env = os.environ.copy()
    home = args.java_home or (Path(env["JAVA_HOME"]) if env.get("JAVA_HOME") else None)
    if home:
        executable = home / "bin" / ("java.exe" if os.name == "nt" else "java")
        major = java_major(home)
        if executable.is_file() and (major is None or major >= 21):
            env["JAVA_HOME"] = str(home)
            return str(executable), env
        if args.java_home:
            raise CommandError(
                f"--java-home must select an existing Java 21+ JDK: {home}"
            )
    executable = shutil.which("java")
    if not executable:
        raise CommandError(
            "Java 21+ was not found. Supply --java-home or set JAVA_HOME."
        )
    major = java_major(Path(executable).resolve().parent.parent)
    if major is not None and major < 21:
        raise CommandError("Java on PATH is older than 21. Supply --java-home.")
    env.pop("JAVA_HOME", None)
    return executable, env


def gradle(
    args: argparse.Namespace, tasks: list[str], properties: dict[str, str] | None = None
) -> int:
    executable, env = java_launcher(args)
    env["VISUALTEST_OUTPUT_LEVEL"] = args.output_level
    # Invoke the wrapper main so Windows shell metacharacters remain literal.
    command = [
        executable,
        "-classpath",
        str(PROJECT_ROOT / "gradle/wrapper/gradle-wrapper.jar"),
        "org.gradle.wrapper.GradleWrapperMain",
        "--console=plain",
        "--no-problems-report",
    ]
    if args.gradle_user_home:
        command.extend(["-g", str(args.gradle_user_home)])
    if args.offline:
        command.append("--offline")
    if args.output_level == "debug":
        command.extend(["--info", "--stacktrace"])
    command.extend(tasks)
    settings = dict(properties or {})
    if getattr(args, "visual_tests", None) is not None:
        settings["visualTests"] = args.visual_tests
    command.extend(f"-P{key}={value}" for key, value in settings.items())
    return execute(command, env)


def run_world(args: argparse.Namespace) -> int:
    scenario = input_path(args.scenario)
    if not scenario.is_file():
        name = (
            args.scenario
            if args.scenario.endswith(".json")
            else args.scenario + ".json"
        )
        scenario = PROJECT_ROOT / "fabric/src/gametest/resources/scenarios" / name
    if not scenario.is_file():
        raise CommandError(f"Scenario not found: {args.scenario}")
    if args.failure_probes and not args.live:
        raise CommandError("--failure-probes requires --live and a disposable run.")
    if args.map_only and any(
        (args.live, args.screenshots, args.source_provenance, args.failure_probes)
    ):
        raise CommandError(
            "--map-only cannot be combined with live review, screenshots, "
            "source provenance or failure probes. Use a diagnostic run for those observations."
        )
    from backends import resolve_backend

    resolved_backend = resolve_backend(
        args.backend, screenshots=args.screenshots, live=args.live
    )
    if args.resolved_backend is not None and args.resolved_backend != resolved_backend:
        raise CommandError(
            "Requested operations differ from the survey's pinned backend"
        )
    settings = {
        "regionScenario": str(scenario),
        "visualTestBackend": resolved_backend,
        "visualTestRequestedBackend": args.backend,
        "visualTestScreenshots": str(args.screenshots).lower(),
        "visualTestEulaFile": str(
            args.eula
            or (
                PROJECT_ROOT / "eula.txt"
                if (PROJECT_ROOT / "eula.txt").is_file()
                else PROJECT_ROOT / "build/visual-test-config/eula.txt"
            )
        ),
    }
    if args.map_only:
        settings["visualTestMapOnly"] = "true"
    if args.live:
        settings["visualTestLiveReview"] = "true"
    if args.failure_probes:
        settings["visualTestFailureProbes"] = "true"
    if args.source_provenance:
        settings["visualTestSourceProvenance"] = "true"
    if args.structures != "scenario":
        settings["visualTestStructures"] = str(args.structures == "on").lower()
    return gradle(args, [":fabric:regionReview"], settings)


def capture(args: argparse.Namespace) -> int:
    return powershell(
        "commands/capture.ps1",
        [
            "-RunDirectory",
            str(args.run),
            "-Request",
            str(args.request),
            "-WaitSeconds",
            str(args.wait_seconds),
        ],
    )


def finish(args: argparse.Namespace) -> int:
    return powershell(
        "commands/finish.ps1",
        ["-RunDirectory", str(args.run), "-WaitSeconds", str(args.wait_seconds)],
    )


def analyze(args: argparse.Namespace) -> int:
    if not args.geography and any(
        value is not None
        for value in (
            args.shoreline,
            args.shoreline_buffer_meters,
            args.min_step,
            args.min_run,
        )
    ):
        raise CommandError("Shoreline and geographic thresholds require --geography.")
    command = [
        sys.executable,
        str(SCRIPT_ROOT / "lib/investigate.py"),
        "--run",
        str(args.run),
        "--case",
        args.case,
        "--finding-id",
        args.finding_id,
    ]
    for name in ("compare_run", "receipt", "shoreline", "expectations"):
        value = getattr(args, name)
        if value is not None:
            command.extend(["--" + name.replace("_", "-"), str(value)])
    if args.require_conclusion:
        command.append("--require-conclusion")
    if args.geography:
        command.append("--geography")
    for name in ("shoreline_buffer_meters", "min_step", "min_run"):
        value = getattr(args, name)
        if value is not None:
            command.extend(["--" + name.replace("_", "-"), str(value)])
    return execute(command)


def export(args: argparse.Namespace) -> int:
    return powershell("commands/export.ps1", ["-RunDirectory", str(args.run)])


def status(args: argparse.Namespace) -> int:
    if args.run is not None:
        return powershell("commands/status.ps1", ["-RunDirectory", str(args.run)])
    return gradle(args, [":fabric:visualTestStatus"])


def verify(args: argparse.Namespace) -> int:
    from verification import execute_verification, select_probes
    from preview_bundle import BOUND_KEYS

    probes = [
        name
        for name in ("water-placement", "caves", "aquifers", "vegetation", "structures")
        if getattr(args, name.replace("-", "_"))
    ]
    if args.fluid_ticks is not None:
        probes.append("fluid-updates")
        if args.fluid_ticks <= 0:
            raise CommandError("--fluid-ticks must be positive")
    select_probes(probes, fluid_ticks=args.fluid_ticks or 0)
    if args.visual_tests == "false":
        raise CommandError("Minecraft verification is disabled by --visual-tests false")
    eula = args.eula or (
        PROJECT_ROOT / "eula.txt"
        if (PROJECT_ROOT / "eula.txt").is_file()
        else PROJECT_ROOT / "build/visual-test-config/eula.txt"
    )

    def launch(scenario, request, run_id):
        settings = {
            "regionScenario": str(scenario),
            "visualTestBackend": "server",
            "visualTestRequestedBackend": "server",
            "visualTestScreenshots": "false",
            "visualTestMapOnly": "true",
            "visualTestEulaFile": str(eula),
            "visualTestVerificationRequest": str(request),
            "visualTestRunId": run_id,
        }
        return (
            gradle(args, [":fabric:regionReview"], settings),
            PROJECT_ROOT / "build/visual-tests" / run_id,
        )

    return execute_verification(
        PROJECT_ROOT,
        args.preview,
        args.output,
        dict(zip(BOUND_KEYS, args.block_bounds)),
        probes=probes,
        halo_chunks=args.halo_chunks,
        fluid_ticks=args.fluid_ticks or 0,
        eula=eula,
        launch=launch,
    )


def preview(args: argparse.Namespace) -> int:
    """Sample production terrain without a server, client or world directory."""
    from preview import execute_preview
    from preview_bundle import BOUND_KEYS

    from regional_preview import execute_regional_preview, plan_regional_preview
    import json

    def launch(request):
        with contextlib.redirect_stdout(sys.stderr):
            return gradle(
                args, [":common:javaPreview"], {"previewRequest": str(request)}
            )

    if args.max_tiles is not None and not 1 <= args.max_tiles <= 4096:
        raise CommandError("--max-tiles must be strictly positive and at most 4096")
    if args.workers is not None and not 1 <= args.workers <= 8:
        raise CommandError("--workers must be in 1..8")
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
                    args.map_details,
                    args.uncertainty_overlay,
                )
            )
            or args.plan_only
            or args.source_provenance
        ):
            raise CommandError(
                "--resume inherits the frozen plan; do not supply scenario, area, zoom, resolution, layers, output or --plan-only"
            )
        return execute_regional_preview(
            args.resume,
            project=PROJECT_ROOT,
            runner=launch,
            max_tiles=args.max_tiles or 1,
            workers=args.workers,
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
    scenario = input_path(scenario_name)
    if not scenario.is_file():
        filename = (
            scenario_name
            if scenario_name.endswith(".json")
            else scenario_name + ".json"
        )
        scenario = PROJECT_ROOT / "fabric/src/gametest/resources/scenarios" / filename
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
        or args.workers is not None
        or args.scenario is None
        or bounds is not None
        and (
            bounds["maxXExclusive"] - bounds["minX"] > 512
            or bounds["maxZExclusive"] - bounds["minZ"] > 512
        )
    )
    if regional:
        plan = plan_regional_preview(
            args.output,
            scenario=scenario.resolve(),
            project=PROJECT_ROOT,
            bounds=args.bounds,
            block_bounds=bounds,
            preset=args.preset,
            zoom=args.zoom,
            spacing=args.blocks_per_pixel or 1,
            tile_blocks=512 if args.tile_blocks is None else args.tile_blocks,
            layers=args.layers,
            workers=args.workers or 1,
            source_provenance=args.source_provenance,
            map_details=args.map_details or "none",
            uncertainty_overlay=args.uncertainty_overlay != "off",
        )
        print(
            json.dumps(
                {
                    "plan": str(args.output / "plan.json"),
                    "id": plan["id"],
                    "grid": plan["globalGrid"],
                    "cost": plan["cost"],
                    "executionTileBudget": args.max_tiles or 1,
                }
            )
        )
        if args.plan_only:
            return 0
        return execute_regional_preview(
            args.output,
            project=PROJECT_ROOT,
            runner=launch,
            max_tiles=args.max_tiles or 1,
            workers=args.workers,
        )

    return execute_preview(
        args.output,
        scenario=scenario.resolve(),
        project=PROJECT_ROOT,
        bounds=bounds,
        spacing=args.blocks_per_pixel or 1,
        layers=args.layers,
        source_provenance=args.source_provenance,
        map_details=args.map_details or "none",
        uncertainty_overlay=args.uncertainty_overlay != "off",
        runner=launch,
    )


def render(args: argparse.Namespace) -> int:
    """Render retained verified planes without invoking a terrain producer."""
    from preview import execute_render

    return execute_render(
        args.preview,
        args.output,
        args.layers,
        map_details=args.map_details,
        uncertainty_overlay=args.uncertainty_overlay != "off",
    )


def check(args: argparse.Namespace) -> int:
    """Run local maintenance checks without creating a Minecraft world."""
    if args.group in ("all", "lint"):
        for command in (
            [sys.executable, "-m", "ruff", "check", "scripts/visualtest"],
            [sys.executable, "-m", "pyright", "--project", "pyproject.toml"],
        ):
            result = execute(command)
            if result:
                return result
    if args.group in ("all", "python"):
        result = execute(
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                str(SCRIPT_ROOT / "tests"),
                "-p",
                "test_*.py",
            ]
        )
        if result:
            return result
    if args.group in ("all", "powershell"):
        for script in ("test_commands.ps1", "test_export.ps1", "test_status.ps1"):
            result = powershell("tests/" + script, [])
            if result:
                return result
    if args.group in ("all", "gradle"):
        return gradle(args, [":fabric:visualTestScriptTest"], {"visualTests": "false"})
    return 0


def probe(args: argparse.Namespace) -> int:
    arguments = ["-RunDirectory", str(args.run)]
    if args.probe == "live" and args.disconnect:
        arguments.append("-Disconnect")
    return powershell(f"tests/probe_{args.probe}.ps1", arguments)


def compare(args: argparse.Namespace) -> int:
    from preview_compare import execute_compare

    return execute_compare(
        args.before,
        args.after,
        args.output,
        allow_changes=args.allow_change,
        require_controlled=args.require_controlled,
    )


def parity(args: argparse.Namespace) -> int:
    from preview_parity import run_parity

    code = run_parity(args.preview, args.run, args.output)
    if code == 1:
        from preview_bundle import read_json

        report = read_json(args.output / "parity.json")
        print("visualtest: " + report.get("error", "Parity execution failed"), file=sys.stderr)
    print(f"Parity evidence: {args.output} (exit {code})")
    return code


def inspect(args: argparse.Namespace) -> int:
    from inspect_query import execute_inspect

    return execute_inspect(args)


def survey(args: argparse.Namespace) -> int:
    """Keep survey planning/reporting offline; execution uses the same CLI."""
    # These are private script modules, shared with the analyzer rather than an
    # installed Python package. User paths were resolved by argparse already.
    library = str(SCRIPT_ROOT / "lib")
    if library not in sys.path:
        sys.path.insert(0, library)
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
        from survey_plan import plan_survey

        scenario = input_path(args.scenario)
        if not scenario.is_file():
            filename = (
                args.scenario
                if args.scenario.endswith(".json")
                else args.scenario + ".json"
            )
            scenario = (
                PROJECT_ROOT / "fabric/src/gametest/resources/scenarios" / filename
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
        from survey_run import execute_survey
        from survey_report import build_survey_report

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
    from survey_report import build_survey_report

    summary = build_survey_report(args.directory, max_captures=args.max_captures)
    announce(summary)
    if args.require_complete:
        if summary.get("failedTiles", 0):
            return 3
        if summary.get("completedTiles") != summary.get("plannedTiles"):
            return 2
    return 0


def build_options(command: argparse.ArgumentParser, policy: bool = True) -> None:
    command.add_argument("--java-home", type=input_path, help="Java 21+ JDK directory")
    command.add_argument(
        "--gradle-user-home", type=input_path, help="Gradle dependency cache"
    )
    command.add_argument(
        "--offline",
        action="store_true",
        help="Use cached Gradle dependencies; geographic data still uses online/cache",
    )
    if policy:
        command.add_argument(
            "--visual-tests",
            choices=("auto", "true", "false"),
            help="Override backend policy; omission respects Gradle properties",
        )


def run_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--run", type=input_path, required=True, help="Owning run directory"
    )


def structure_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--structures",
        choices=("on", "off", "scenario"),
        default="scenario",
        help="Enable/disable structure generation, or keep the scenario setting (default)",
    )


def backend_option(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--backend",
        choices=("auto", "server", "client"),
        default="auto",
        help="auto (default) uses the dedicated server, or the client for screenshots/live review",
    )


def output_options(command: argparse.ArgumentParser, *, root=False) -> None:
    command.add_argument(
        "--output-level",
        choices=("normal", "debug"),
        default=(
            os.environ.get("VISUALTEST_OUTPUT_LEVEL", "normal")
            if root
            else argparse.SUPPRESS
        ),
        help="Normal: outcomes, warnings and crashes; debug: full diagnostics (default: normal)",
    )
    for action in command._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                output_options(child)


def wait_seconds(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 3600:
        raise argparse.ArgumentTypeError("wait seconds must be between 1 and 3600")
    return number


def map_output_options(command, *, resumable=False):
    command.add_argument(
        "--map-details",
        choices=("none", "json", "html", "all"),
        default=None if resumable else "none",
        help="Optional dense per-layer inspectors: none (default), json, html or all. Reports include a bounded offline map viewer; verified numeric planes remain retained.",
    )
    command.add_argument(
        "--uncertainty-overlay",
        choices=("on", "off"),
        default=None if resumable else "on",
        help="Generate source-uncertainty PNG overlays (default on); reports can toggle them. Off retains uncertainty counts.",
    )


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        description="Generate and inspect terrain previews and Minecraft evidence.",
        epilog="Guide: documentation/visualtest/README.md",
    )
    commands = root.add_subparsers(dest="command", required=True)

    command = commands.add_parser(
        "status", help="Read backend support or run/session status; no Minecraft"
    )
    command.add_argument(
        "--run",
        type=input_path,
        help="Inspect this run/session instead of backend versions",
    )
    build_options(command)
    command.set_defaults(handler=status)

    command = commands.add_parser(
        "preview",
        help="Sample production Earth terrain without a client, server or world",
    )
    command.add_argument(
        "--scenario",
        help="Catalogue ID or scenario JSON file; area-only requests use gibraltar-z10-vanilla",
    )
    command.add_argument(
        "--block-bounds",
        nargs=4,
        type=int,
        metavar=("X0", "Z0", "X1", "Z1"),
        help="Scored half-open bounds; regional requests use one frozen profile across tiles",
    )
    command.add_argument(
        "--blocks-per-pixel",
        type=int,
        choices=(1, 2, 4, 8, 16, 32, 64),
        default=None,
        help="Retained sample spacing (default: 1); larger values leave unsampled columns",
    )
    command.add_argument(
        "--output",
        type=input_path,
        help="New preview bundle directory (required unless resuming)",
    )
    command.add_argument(
        "--bounds",
        nargs=4,
        type=float,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        help="Nonwrapping geographic bounds in degrees",
    )
    command.add_argument(
        "--preset",
        choices=("canadian-arctic",),
        help="Geographic area preset; generation settings still come from the scenario",
    )
    command.add_argument(
        "--zoom",
        type=int,
        choices=range(8, 13),
        help="Override zoom on an editable server-earth template; otherwise inherit",
    )
    command.add_argument(
        "--tile-blocks",
        type=int,
        help="Regional tile edge, multiples of 16 in 16..512 (default 512)",
    )
    command.add_argument(
        "--plan-only",
        action="store_true",
        help="Freeze a regional workload offline without starting Java or downloading geographic data",
    )
    command.add_argument(
        "--resume", type=input_path, help="Continue a frozen regional preview"
    )
    command.add_argument(
        "--max-tiles",
        type=int,
        help="Strictly positive bounded batch budget; execution defaults to one tile",
    )
    command.add_argument(
        "--workers",
        type=int,
        help="Maximum in-flight production snapshots, 1..8 (default one or frozen plan)",
    )
    command.add_argument(
        "--tile", action="append", help="Select a planned tile ID on resume; repeatable"
    )
    command.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry failed regional attempts with fresh immutable attempt IDs",
    )
    command.add_argument(
        "--retry-interrupted",
        action="store_true",
        help="Retry interrupted attempts after their owners exit; preserve stale locks and attempts",
    )
    command.add_argument(
        "--layers",
        help="Comma-separated topography,height,hillshade,slope,water,water-height,coastline,bathymetry,biomes,quality; default: topography; all selects installed layers; none retains numeric planes only",
    )
    command.add_argument(
        "--source-provenance",
        action="store_true",
        help="Replay at most 4096 frozen retained points; separate source inventory and clock",
    )
    build_options(command)
    map_output_options(command, resumable=True)
    command.set_defaults(handler=preview)

    command = commands.add_parser(
        "render",
        help="Redraw retained maps and an offline layer/coordinate viewer without Java, downloads or Minecraft",
    )
    command.add_argument(
        "preview", type=input_path, help="Verified preview bundle directory"
    )
    command.add_argument(
        "--output", type=input_path, required=True, help="New rendered report directory"
    )
    command.add_argument(
        "--layers",
        help="Comma-separated topography,height,hillshade,slope,water,water-height,coastline,bathymetry,biomes,quality; default: topography; all requires every installed layer's retained planes",
    )
    map_output_options(command)
    command.set_defaults(handler=render)

    command = commands.add_parser(
        "compare", help="Compare saved preview numbers and input identities offline"
    )
    command.add_argument(
        "before", type=input_path, help="Verified before preview directory"
    )
    command.add_argument(
        "after", type=input_path, help="Verified after preview directory"
    )
    command.add_argument(
        "--output",
        type=input_path,
        required=True,
        help="New comparison directory, separate from both parents",
    )
    command.add_argument(
        "--allow-change",
        action="append",
        default=[],
        metavar="PATH",
        help="Declare code or an exact preset setting path, e.g. preset.terrain_fixes; repeatable",
    )
    command.add_argument(
        "--require-controlled",
        action="store_true",
        help="Exit 2 without deltas unless all input differences are declared and verified",
    )
    command.set_defaults(handler=compare)

    command = commands.add_parser(
        "inspect",
        help="Query retained previews, changes and probe records offline as JSON",
    )
    command.add_argument(
        "bundle", type=input_path, help="Saved preview, comparison or result directory"
    )
    selection = command.add_mutually_exclusive_group()
    selection.add_argument("--at", type=int, nargs=2, metavar=("X", "Z"))
    selection.add_argument(
        "--transect", type=int, nargs=4, metavar=("X0", "Z0", "X1", "Z1")
    )
    selection.add_argument(
        "--block-bounds",
        type=int,
        nargs=4,
        metavar=("X0", "Z0", "X1", "Z1"),
        help="Half-open rectangle, clipped to the parent footprint",
    )
    command.add_argument(
        "--rank",
        help="height-step,water-plateau,ocean-boundary,bed-shift,ocean-flip,water-gain,water-loss,biome-transition; optionally restrict with --block-bounds",
    )
    command.add_argument(
        "--fields",
        help="Unique comma-separated field names; missing layers remain unavailable",
    )
    command.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Maximum returned records, 1..1000 (default: 100)",
    )
    command.add_argument(
        "--continuation",
        help="Opaque continuation pinned to query and parent index digest",
    )
    command.add_argument(
        "--output",
        type=input_path,
        help="New independent directory for query, JSON, Markdown and coordinate image",
    )
    command.add_argument(
        "--probe", help="Read a matching retained probe; never request or execute it"
    )
    command.add_argument(
        "--expectations",
        type=input_path,
        help="Explicit version 1 numeric checks with units and minSamples",
    )
    command.add_argument(
        "--require-conclusion",
        action="store_true",
        help="Exit 0 passed, 2 unresolved/no checks, 3 failed; invalid input exits 1",
    )
    command.set_defaults(handler=inspect)

    command = commands.add_parser(
        "parity",
        help="Check exact preview model parity against a closed diagnostic run offline",
        description="Compare retained numeric samples by exact X/Z with production reference samples. "
        "Requires successful closed diagnostics with source-samples and columns; compact maps omit these inputs. "
        "Never launches Java or Minecraft. Exit 0: controlled exact parity, 1: invalid, 2: incomplete/uncontrolled, 3: verified mismatch.",
    )
    command.add_argument("preview", type=input_path, help="Retained numeric preview directory")
    command.add_argument("--run", type=input_path, required=True, help="Closed diagnostic run directory")
    command.add_argument("--output", type=input_path, required=True, help="New independent parity evidence directory")
    command.set_defaults(handler=parity)

    command = commands.add_parser(
        "verify",
        help="Observe terrain, structures and timed fluid changes in Minecraft",
        description="Validate retained preview inputs and run implemented measurements in fresh dedicated servers. "
        "--water-placement compares mapped bands with actual water, gaps, ice and bed support in one snapshot. "
        "--caves captures bounded voxels and searches geometric drainage paths offline. "
        "--aquifers budgets two sequential fresh worlds, toggling only generation.aquifers; other probes run on the primary. "
        "--vegetation scans placed plants above measured ground and writes cover/canopy maps. "
        "--structures counts actual starts and crossing boxes, preserving structure and village settings. "
        "--fluid-ticks N compares fluid snapshots across 1-1200 ordinary server ticks. "
        "Screenshots are unavailable.",
    )
    command.add_argument(
        "preview", type=input_path, help="Retained numeric preview directory"
    )
    command.add_argument(
        "--block-bounds",
        required=True,
        type=int,
        nargs=4,
        metavar=("X0", "Z0", "X1", "Z1"),
        help="Nonempty half-open selection inside the parent, at most 512 blocks per axis",
    )
    command.add_argument(
        "--output",
        type=input_path,
        required=True,
        help="New independent evidence directory",
    )
    command.add_argument(
        "--halo-chunks",
        type=int,
        default=2,
        help="Declared generation halo, 0..8 (default 2)",
    )
    command.add_argument(
        "--eula",
        type=input_path,
        help="Existing accepted EULA file; never accepted automatically",
    )
    for name in (
        "water-placement",
        "caves",
        "aquifers",
        "vegetation",
        "structures",
    ):
        command.add_argument(
            "--" + name,
            action="store_true",
            help=(
                "Observe mapped bed openings and bounded geometric paths; preserves generation settings"
                if name == "caves"
                else (
                    "Compare full-height fluid intervals in two fresh worlds; enabled minus disabled"
                    if name == "aquifers"
                    else (
                        "Observe placed plant categories, overlapping cover and canopy heights above measured ground"
                        if name == "vegetation"
                        else (
                            "Observe actual deduplicated structure starts and crossing boxes; preserves generation and village settings"
                            if name == "structures"
                            else "Compare mapped water bands with actual water, gaps, ice and supporting blocks at one observation"
                        )
                    )
                )
            ),
        )
    command.add_argument(
        "--fluid-ticks",
        type=int,
        help="Observe fluid changes over N elapsed ordinary server ticks (1-1200); preflight both snapshots",
    )
    build_options(command)
    command.set_defaults(handler=verify)

    command = commands.add_parser(
        "run", help="Generate a fresh world and overhead maps; screenshots are opt-in"
    )
    command.add_argument(
        "scenario",
        nargs="?",
        default="bundled-defaults",
        help="Catalogue ID or JSON file",
    )
    command.add_argument(
        "--eula",
        type=input_path,
        help="Existing accepted EULA file (default: root eula.txt, then build/visual-test-config/eula.txt)",
    )
    command.add_argument(
        "--screenshots",
        action="store_true",
        help="Take the scenario's initial in-game screenshots (default: none)",
    )
    command.add_argument(
        "--map-only",
        action="store_true",
        help="Only render Squaremap and save; use a map scenario from survey plan",
    )
    command.add_argument(
        "--live", action="store_true", help="Keep the world open for capture/finish"
    )
    command.add_argument(
        "--failure-probes",
        action="store_true",
        help="Enable deliberate failure probes in a disposable live run",
    )
    command.add_argument(
        "--source-provenance",
        action="store_true",
        help="Record bounded production sampling replay details (extra source reads)",
    )
    build_options(command)
    structure_option(command)
    backend_option(command)
    command.add_argument(
        "--resolved-backend", choices=("server", "client"), help=argparse.SUPPRESS
    )
    command.set_defaults(handler=run_world)

    command = commands.add_parser(
        "capture", help="Take a coordinate-linked screenshot in a live run"
    )
    run_option(command)
    command.add_argument(
        "--request", type=input_path, required=True, help="Capture request JSON"
    )
    command.add_argument("--wait-seconds", type=wait_seconds, default=300)
    command.set_defaults(handler=capture)

    command = commands.add_parser("finish", help="Save and close a live run normally")
    run_option(command)
    command.add_argument("--wait-seconds", type=wait_seconds, default=300)
    command.set_defaults(handler=finish)

    command = commands.add_parser(
        "analyze", help="Measure a retained bundle; no Minecraft"
    )
    run_option(command)
    command.add_argument(
        "--case",
        choices=("terrain", "coast", "cave", "monuments"),
        default="terrain",
        help="Investigation type (default: terrain); named issue-inspired cases remain available",
    )
    command.add_argument(
        "--finding-id", required=True, help="New unique evidence identifier"
    )
    command.add_argument("--compare-run", type=input_path, help="Matching control run")
    command.add_argument("--receipt", type=input_path, help="Matching capture receipt")
    command.add_argument(
        "--geography",
        action="store_true",
        help="Add masked terrain metrics, mapped plateaus and a diagnostic transect",
    )
    command.add_argument(
        "--shoreline",
        type=input_path,
        help="Optional documented WGS84 land GeoJSON; requires --geography",
    )
    command.add_argument(
        "--shoreline-buffer-meters",
        type=float,
        help="Exclude uncertain shoreline vicinity (default: 1000); requires --geography",
    )
    command.add_argument(
        "--min-step",
        type=int,
        help="Minimum step for geographic inspection leads (default: 4)",
    )
    command.add_argument(
        "--min-run",
        type=int,
        help="Minimum straight run in blocks for inspection leads (default: 32)",
    )
    command.add_argument(
        "--expectations",
        type=input_path,
        help="Evaluate explicit metric bounds from a JSON file; no implicit baselines",
    )
    command.add_argument(
        "--require-conclusion",
        action="store_true",
        help="Require evaluated checks: exit 2 unresolved, 3 failed, 0 passed",
    )
    command.set_defaults(handler=analyze)

    command = commands.add_parser(
        "export", help="Verify/copy a closed bundle into ignored evidence"
    )
    run_option(command)
    command.set_defaults(handler=export)

    command = commands.add_parser(
        "survey",
        help="Generate regional Squaremap images with bounded storage and resume",
    )
    surveys = command.add_subparsers(dest="survey_action", required=True)
    child = surveys.add_parser(
        "plan", help="Create tile scenarios and workload estimates; no Minecraft"
    )
    child.add_argument(
        "--output", type=input_path, required=True, help="New survey directory"
    )
    child.add_argument("--id", default="terrain-survey", help="Safe survey identifier")
    child.add_argument(
        "--scenario",
        default="gibraltar-z10-vanilla",
        help="Vanilla server-earth scenario template",
    )
    structure_option(child)
    backend_option(child)
    area = child.add_mutually_exclusive_group(required=True)
    area.add_argument(
        "--preset",
        choices=("canadian-arctic",),
        help="Broad overview rectangle, including neighboring seas",
    )
    area.add_argument(
        "--bounds", type=float, nargs=4, metavar=("WEST", "SOUTH", "EAST", "NORTH")
    )
    area.add_argument(
        "--block-bounds",
        type=int,
        nargs=4,
        metavar=("MIN_X", "MIN_Z", "MAX_X", "MAX_Z"),
    )
    child.add_argument("--zoom", type=int, choices=range(8, 13), default=8)
    child.add_argument(
        "--evidence",
        choices=("maps", "diagnostics"),
        default="maps",
        help="Maps keep compact Squaremap evidence; diagnostics retain full bundles (default: maps)",
    )
    child.add_argument(
        "--screenshots",
        action="store_true",
        help="Add initial in-game screenshots to a diagnostics survey; requires --evidence diagnostics",
    )
    child.add_argument(
        "--blocks-per-pixel",
        type=int,
        choices=(1, 2, 4, 8, 16, 32, 64),
        default=8,
        help="Regional overview resolution; original map tiles stay full detail (default: 8)",
    )
    child.add_argument(
        "--tile-blocks",
        type=int,
        default=512,
        help="Scored tile edge, 16..512 in multiples of 16",
    )
    child.add_argument(
        "--sample-grid",
        type=int,
        nargs=2,
        metavar=("COLUMNS", "ROWS"),
        help="Sample spaced tiles instead of full contiguous coverage",
    )
    child.set_defaults(handler=survey)
    child = surveys.add_parser(
        "run", help="Run a bounded sequential batch and retain progress"
    )
    child.add_argument(
        "directory", type=input_path, help="Directory containing plan.json"
    )
    child.add_argument(
        "--max-tiles",
        type=int,
        default=1,
        help="Maximum pending or resumed tiles to process this invocation (default: 1)",
    )
    child.add_argument(
        "--tile", action="append", help="Restrict to these planned tile IDs; repeatable"
    )
    child.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry closed failed tiles; failed generation uses a new world",
    )
    child.add_argument(
        "--retry-interrupted",
        action="store_true",
        help="Retry an unfinished pre-reboot attempt in a fresh world after verifying its owners are gone",
    )
    child.add_argument(
        "--continue-on-failure",
        action="store_true",
        help="Collect other planned tiles after a closed tile failure; preserve failure status",
    )
    child.add_argument(
        "--geography",
        action="store_true",
        help="Run optional retained geographic diagnostics per tile",
    )
    child.add_argument(
        "--source-provenance",
        action="store_true",
        help="Opt into bounded source replay in each new tile",
    )
    child.add_argument(
        "--no-export",
        action="store_true",
        help="Keep raw bundles in build only, without compact publication or cleanup",
    )
    child.add_argument(
        "--keep-worlds",
        action="store_true",
        help="Retain new map scratch worlds after compact export for debugging (default: release)",
    )
    child.add_argument(
        "--eula",
        type=input_path,
        help="Existing accepted EULA file (default: root eula.txt, then build/visual-test-config/eula.txt)",
    )
    build_options(child)
    child.set_defaults(handler=survey)
    child = surveys.add_parser(
        "report", help="Rebuild an offline large-region atlas from retained progress"
    )
    child.add_argument("directory", type=input_path)
    child.add_argument(
        "--max-captures",
        type=int,
        default=6,
        help="Maximum useful representative screenshots (default: 6)",
    )
    child.add_argument(
        "--require-complete",
        action="store_true",
        help="Exit 2 for pending tiles, 3 for failed tiles",
    )
    child.set_defaults(handler=survey)

    command = commands.add_parser(
        "check", help="Run script maintenance checks; no Minecraft"
    )
    command.add_argument(
        "--group",
        choices=("all", "lint", "python", "powershell", "gradle"),
        default="all",
        help="Check group (default: all); uses local fixtures, never Minecraft",
    )
    build_options(command, policy=False)
    command.set_defaults(handler=check)

    command = commands.add_parser(
        "probe", help="Opt-in diagnostics for a disposable active run"
    )
    probes = command.add_subparsers(dest="probe", required=True)
    for name in ("live", "sharing"):
        child = probes.add_parser(name)
        run_option(child)
        if name == "live":
            child.add_argument(
                "--disconnect",
                action="store_true",
                help="Intentionally fail the disposable run",
            )
        child.set_defaults(handler=probe)
    output_options(root, root=True)
    return root


def main(argv: list[str] | None = None) -> int:
    invocation = list(sys.argv[1:] if argv is None else argv)
    command_arguments = invocation[:]
    while command_arguments and command_arguments[0].startswith("--output-level"):
        count = 2 if command_arguments[0] == "--output-level" else 1
        del command_arguments[:count]
    inspection_requested = bool(command_arguments and command_arguments[0] == "inspect")
    try:
        args = parser().parse_args(invocation)
    except SystemExit as error:
        if error.code and inspection_requested:
            import json

            print(
                json.dumps(
                    dict(
                        schemaVersion=1,
                        kind="error",
                        status="invalid",
                        error="Invalid inspect arguments; see stderr",
                        exitCode=1,
                    )
                )
            )
            return 1
        raise
    args.invocation = invocation
    previous_output = os.environ.get("VISUALTEST_OUTPUT_LEVEL")
    os.environ["VISUALTEST_OUTPUT_LEVEL"] = args.output_level
    try:
        return args.handler(args)
    except (CommandError, OSError, ValueError) as error:
        print(f"visualtest: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "visualtest: interrupted; check the owning run before starting another.",
            file=sys.stderr,
        )
        return 130
    finally:
        if previous_output is None:
            os.environ.pop("VISUALTEST_OUTPUT_LEVEL", None)
        else:
            os.environ["VISUALTEST_OUTPUT_LEVEL"] = previous_output


if __name__ == "__main__":
    sys.exit(main())
