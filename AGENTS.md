# Visual terrain testing

When a task involves generating Earth worlds, squaremap views, Minecraft screenshots,
terrain investigations, or visual regressions, read
[the visual-testing guide](documentation/visualtest/README.md) and
[the agent workflow](documentation/visualtest/agent-workflow.md) before running tools.

Use `python scripts/visualtest/cli.py --help` to discover the public commands:
`run`, `status`, `capture`, `finish`, `analyze`, `survey`, `export`, `check` and `probe`.
For large areas, read [the survey guide](documentation/visualtest/surveys.md).
Plan coverage and workload before executing a bounded resumable tile batch.
Prefer compact Squaremap surveys for regional visual inspection. Initial in-game
screenshots are opt-in; request them only for a stated investigation need or an
explicit user request. Use full diagnostics for selected suspicious locations.
The [script map](scripts/visualtest/README.md) describes private backends for
framework maintenance; routine investigation should not depend on their filenames.

Check the framework's compatibility status for the current checkout. A disabled or
unsupported framework is not a passing test and must not be forced onto another
Minecraft version. Keep player saves and existing evidence intact. Put local evidence
under `documentation/visualtest/evidence/`; its contents are gitignored.
