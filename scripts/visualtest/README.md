# Visualtest maintenance entry point

Install the editable package in the repository `.venv` with
`python -m pip install -r scripts/visualtest/requirements-dev.txt`, then use
`visualtest --help` from the repository root. `python -m visualtest` and the
retained `python scripts/visualtest/cli.py` wrapper accept the same commands.
The [usage guide](../../documentation/visualtest/README.md)
provides setup and commands; [architecture and maintenance](../../documentation/visualtest/architecture.md)
describes production sampling, evidence contracts, runtime isolation and checks.
[Agent workflow](../../documentation/visualtest/agent-workflow.md) covers terrain
investigations. Private filenames are implementation details; routine use goes
through the CLI.

| Directory | Responsibility |
| --- | --- |
| `commands/` | Public arguments and command dispatch; `cli.py` is a small checkout wrapper |
| `previews/` | Worker requests, verified numeric bundles, source identity and regional sampling |
| `analysis/` | Retained-value queries, comparisons, parity and geographic investigations |
| `maps/` | Raster layers, legends, reports and local viewer data |
| `surveys/` | Squaremap planning, producer ownership, recovery, retention and coverage reports |
| `verification/` | Explicit Minecraft probe requests, retained inputs and observation publication |
| `runtime/` | Shared paths, subprocesses, file publication, backend identity and `session.ps1`; PowerShell adapters live in `commands/` |
| `assets/` | Local map viewer, styles and bounded browser interaction |
| `java/`, `common/src/preview/` | Shared test helpers and standalone worker |
| `fabric/src/serverVisualTest/`, `fabric/src/gametest/` | Headless observers, shared helpers and scenarios. Client-only sources are excluded on 1.21.1 |
| `gradle/` | Version guard, source sets, launchers, finalization and publication |
| `tests/` | Synthetic Python, PowerShell, Groovy and optional browser/server checks |

Add behavior-oriented names and help text for user operations. Keep shared
sampling in production Java and field/receipt verification in the common readers.
Update affected consumers together, preserve historical receipt policies and
propagate failures. Split modules by reader, algorithm, presentation or lifecycle
ownership; aim below 500 lines and keep all maintained Python modules, including
tests, at most 700 lines. Tests patch the concrete owning module. Use `visualtest check`
for Ruff lint/format, Pyright and behavioral checks; see architecture for prerequisites.
Shared standard-library ecoregion utilities live in `scripts/terrain_tools/` for
reuse by maintenance scripts under `tools/`.
The unrelated outage harness remains [test_world_outage.py](../test_world_outage.py).
