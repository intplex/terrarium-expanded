# Visualtest maintenance entry point

Use `python scripts/visualtest/cli.py --help` from the repository root with the
repository `.venv`. The [usage guide](../../documentation/visualtest/README.md)
provides setup and commands; [architecture and maintenance](../../documentation/visualtest/architecture.md)
describes production sampling, evidence contracts, runtime isolation and checks.
[Agent workflow](../../documentation/visualtest/agent-workflow.md) covers terrain
investigations. Private filenames are implementation details; routine use goes
through the CLI.

| Directory | Responsibility |
| --- | --- |
| `cli.py` | Public arguments, process orchestration and exit propagation |
| `lib/` | Verified bundle readers, maps, queries, comparisons, surveys and probe publication |
| `commands/`, `lib/session.ps1` | PowerShell capture/finish/export/session adapters |
| `assets/` | Local map viewer, styles and bounded browser interaction |
| `java/`, `common/src/preview/` | Shared test helpers and standalone worker |
| `fabric/src/serverVisualTest/`, `fabric/src/gametest/` | Headless observations and graphical camera runtime |
| `gradle/` | Version guard, source sets, launchers, finalization and publication |
| `tests/` | Synthetic Python, PowerShell, Groovy and optional browser/server checks |

Add behavior-oriented names and help text for user operations. Keep shared
sampling in production Java and field/receipt verification in the common readers.
Update affected consumers together, preserve historical receipt policies and
propagate failures. Use the declared requirements and `cli.py check` groups for
Ruff, Pyright and behavioral checks; see the architecture guide for prerequisites.
The unrelated outage harness remains [test_world_outage.py](../test_world_outage.py).
