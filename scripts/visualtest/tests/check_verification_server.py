"""Opt-in private runner acceptance with synthetic observers in a real server.

Unlike unittest fixtures this command creates a bounded fresh Minecraft world.
It requires retained preview inputs and an already accepted EULA. Its observers
certify lifecycle plumbing only, never water, caves or other terrain behaviour.
"""

import argparse
import importlib.util
from pathlib import Path
import sys

SCRIPT_ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(SCRIPT_ROOT / "lib"))

from preview_bundle import BOUND_KEYS  # noqa: E402
from verification import ProbeSpec, execute_verification  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "verification_acceptance_cli", SCRIPT_ROOT / "cli.py"
)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", type=cli.input_path, required=True)
    parser.add_argument("--block-bounds", type=int, nargs=4, required=True)
    parser.add_argument("--output", type=cli.input_path, required=True)
    parser.add_argument("--eula", type=cli.input_path, required=True)
    parser.add_argument("--halo-chunks", type=int, default=2)
    parser.add_argument(
        "--probes",
        default="synthetic-one,synthetic-two",
        help="Comma-separated synthetic lifecycle observers; synthetic-exception injects a failure",
    )
    cli.build_options(parser)
    parser.set_defaults(output_level="normal")
    args = parser.parse_args()
    available = ("synthetic", "synthetic-one", "synthetic-two", "synthetic-exception")
    probes = args.probes.split(",")
    if set(probes) - set(available):
        parser.error("Only private synthetic lifecycle observers are available")

    def launch(scenario, request, run_id):
        properties = dict(
            regionScenario=str(scenario),
            visualTestBackend="server",
            visualTestRequestedBackend="server",
            visualTestScreenshots="false",
            visualTestMapOnly="true",
            visualTestEulaFile=str(args.eula),
            visualTestVerificationRequest=str(request),
            visualTestRunId=run_id,
        )
        return cli.gradle(
            args, [":fabric:regionReview"], properties
        ), cli.PROJECT_ROOT / "build/visual-tests" / run_id

    return execute_verification(
        cli.PROJECT_ROOT,
        args.preview,
        args.output,
        dict(zip(BOUND_KEYS, args.block_bounds)),
        probes=probes,
        halo_chunks=args.halo_chunks,
        eula=args.eula,
        launch=launch,
        registry={name: ProbeSpec(name, test_only=True) for name in available},
    )


if __name__ == "__main__":
    sys.exit(main())
