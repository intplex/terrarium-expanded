# Visual terrain testing

When generating Earth worlds, maps, Minecraft screenshots or investigating
terrain, first read [the usage guide](documentation/visualtest/README.md) and
[agent workflow](documentation/visualtest/agent-workflow.md).

Use the repository `.venv` and `python scripts/visualtest/cli.py --help` for the
public interface. Start terrain discovery with production previews; use
[Squaremap surveys](documentation/visualtest/surveys.md) for actual generated
regional appearance. Plan coverage and cost before a bounded resumable batch.
Select small verification probes for block questions. This Minecraft 1.21.1
branch supports the dedicated server only. It cannot capture in-game views.

Check backend compatibility before runtime work. Disabled/unsupported checks
have not passed and must not be forced onto another Minecraft version. Preserve
player saves and existing evidence. Keep local results under gitignored
`documentation/visualtest/evidence/`. Consult
[architecture and maintenance](documentation/visualtest/architecture.md) for
sampling contracts, ownership, runtime isolation and checks.
