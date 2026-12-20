# 13 · Cave drainage

**Status** Implemented on the [verification runner](12-minecraft-verification.md).
See the [operator guide](../visualtest/cave-drainage.md) for the installed command,
capture limits, geometric policy and retained outputs. Runtime acceptance is
recorded below separately from fixture checks.

## Goal

Does a mapped bed have an opening into an observed cavity? Can a path from actual
surface water reach that cavity under stated height and collision constraints? Give a
reviewer a route they can inspect block by block. Measuring water loss over time
belongs to [fluid updates](17-fluid-updates.md).

Invocation for a preview containing these columns (use a smaller rectangle or
halo when preflight rejects the full-height volume)

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --caves --output documentation/visualtest/evidence/caves-a
```

This flag requests observation only. Preserve the preset's cave and inland water
options. Run independently of other probes.

## Implementation

1. Extend the test-side
   [WorldDiagnostics](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java)
   scanner. Its fixed slices and the existing
   [cave analysis](../../scripts/visualtest/lib/investigate.py) cannot reconstruct all air
   paths. Preflight voxel count, queue memory and output size for the interior and a
   declared halo. Reject an oversized volume before generation with a suggested
   smaller rectangle.
2. At one recorded server tick, read ticketed FULL chunks on the server thread.
   Capture compressed vertical runs of actual air, plain water, waterlogged blocks,
   other fluids, solids and uncertain shapes. Keep block IDs, source state, amount and
   collision evidence. Pair these with full-resolution mapped heads, beds, ocean mask
   and interior eligibility from
   [TerrainInvestigationEvidence](../../fabric/src/gametest/java/com/github/intplex/visualtest/TerrainInvestigationEvidence.java).
   Exclude halo columns from totals.
3. Mark each mapped bed as blocked, open, submerged or uncertain. Search face-adjacent
   air and plain water offline. Start from observed surface water sources with known
   mapped heads, cap the initial head at the lower observed and mapped Y, and track
   the greatest admissible head per voxel. At each step enforce the local ceiling and
   carried head. Lower the carried head at lower mapped water surfaces. A dry terrain
   roof limits local passage only. Record the route through a bed into a lower cavity,
   including every crossed chunk plane. Mark ambiguous collisions, unobserved edges
   and exhausted search budgets explicitly.
4. Document this as a geometric test.
   [Ocean repair](../../common/src/main/java/com/github/intplex/earth/terrain/EarthSurfaceWaterCavePostProcessor.java)
   and
   [inland placement](../../common/src/main/java/com/github/intplex/earth/terrain/InlandWaterChunkPostProcessor.java)
   have different propagation rules. A connected path alone establishes neither actual
   flow nor the generation phase that formed it.

## Deliverables and acceptance

Write `probes/caves/result.json` with counts, bounds, tick, policy version and links
to compressed voxel runs, coordinate paths and a labeled cross-section through a
representative opening. Include the highest permitted Y along each step. Distinguish
an empty candidate set, no route observed within bounds and an incomplete search.
Never certify global containment from bounded data.

Test an open shaft across X = −1 to 0, a diagonal gap, a lower downstream head, a dry
roof, a waterlogged barrier and a missing neighbor. Replay every reported path against
retained voxels. Verify that `--caves` alone produces evidence without changing blocks
or waiting extra fluid ticks. Without the flag, skip volume capture and traversal.

## Implementation verification — 2026-12-20

The [operator guide](../visualtest/cave-drainage.md) describes shipped behavior.
Verification used Windows, Python 3.12.3 and JDK 22.0.1 on the supported Fabric
Minecraft 1.21.11 profile. Linux generated-world acceptance remains pending;
the [CI workflow](../../.github/workflows/visualtest-verification.yml) configures
Windows/Ubuntu Python fixtures and Ubuntu Java checks without launching a world.

Automated checks:

- [Cave geometry fixtures](../../scripts/visualtest/tests/test_cave_drainage.py)
  and [independent/lifecycle fixtures](../../scripts/visualtest/tests/test_cave_verification.py)
  cover all six required geometries, source/head continuity, greatest-head
  revisitation, equal-height source/bed passage, forged paths, incomplete searches,
  bounded gzip decoding, opt-out behavior and settings preservation. All 29
  checks passed with `python -m unittest discover -s scripts/visualtest/tests -p "test_cave*.py" -v`.
- `python -m unittest discover -s scripts/visualtest/tests -p "test_verification*.py" -v`:
  43 passed. The existing `test_inspect*.py` suite passed 60 checks and
  `test_cli.py` passed 30.
- `:fabric:test --tests '*VerificationSessionTest' --tests '*HeadlessVisualTestTest' --tests '*RegionGenerationTest' --tests '*Cave*Test'`:
  22 passed, including six cave capture/encoding fixtures and eleven observer
  fixtures. `python scripts/visualtest/cli.py check --group gradle` passed the
  disabled-backend compatibility, publication and finalization checks.
- Ruff checked all changed Python files. The retained synthetic X=-1/0 shaft
  section was opened in Chromium and visually inspected; coordinate paths replayed
  against its retained voxels.

One bounded real-server pilot used the retained regional preview
`documentation/visualtest/evidence/regional-preview-20261219/small-single-verified`,
seed `7123456`, bounds `[-3904,-28248,-3888,-28232)`, halo 2 and the existing
accepted root EULA. No cave, aquifer, inland-water or structure settings were
overridden. Its original evidence remains under
`documentation/visualtest/evidence/cave-drainage-13-20261220/pilot-002/`.

The world lifecycle completed in a 172.109-second verification invocation:
30 FULL chunks, 7,680 captured columns, 2,949,120 voxels over Y `[-64,320)`,
and a common block tick/game time of 130. Squaremap ran at ticks 145–154; save
and shutdown completed at tick 155. The compact bundle retained 3,734,453 bytes.
All 137 interior mapped beds were observed blocked; no opening or route was
observed. Surface-water traversal encountered unobserved halo edges, so the
scientific result remained `partial` / `incomplete-search` and the public
verification returned nonzero despite the successful world lifecycle. This is
bounded evidence, not a containment certification or a real-world positive
opening acceptance. Positive paths remain established by retained fixtures.

The first pilot is preserved under `pilot-001/`: the Windows sandbox denied
Architectury's default temporary JAR access before Minecraft bootstrap. Its
failed bootstrap process was stopped and finalized. The second pilot used
`JAVA_TOOL_OPTIONS=-Djava.io.tmpdir=C:/SSD-dev/github-repos/terrarium-expanded/build/visual-test-config/cave-java-temp`.
Java fixture execution likewise used a workspace-local temporary directory via
an ignored Gradle init script after an existing headless fixture hit the same
Windows temporary-directory restriction. A direct `gradlew.bat` attempt also
selected inherited Java 19 and failed; the successful check used Java 22's
wrapper main, as the CLI does. No EULA acceptance or version override was made.

The finalized offline analyzer is replayed against the retained pilot volume in
`documentation/visualtest/evidence/cave-drainage-13-20261220/pilot-002-replay-001/`,
with the original parent hash and analyzer digest. Original pilot receipts are
kept unchanged. The final replay took 1.875 seconds, retained the same incomplete
outcome and counted 111 interior surface sources separately from halo context.
Its original voxel input is 231,797 compressed bytes / 3,239,316 decoded bytes.
Missing source-byte equality and unobserved territory remain
explicit; the generated pilot does not establish preview parity or actual flow.
