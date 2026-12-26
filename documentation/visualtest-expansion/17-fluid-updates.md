# 17 · Fluid updates

**Status** Implemented on the [verification runner](12-minecraft-verification.md).
See the [operator guide](../visualtest/fluid-updates.md) and verification status
below for tested environments and remaining limits.

## Goal

Where did water or lava change during a known interval of ordinary Minecraft
simulation? Capture two observations in the same fresh server world. This probe works
independently of cave analysis and water placement checks.

Invocation for a preview containing these columns

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --fluid-ticks 100 --output documentation/visualtest/evidence/fluids-a
```

`--fluid-ticks N` counts elapsed server ticks. A scheduled fluid may update zero or many times
during that interval. The starting observation may already include flow since chunk
generation.

```mermaid
sequenceDiagram
    participant R as Verification runner
    participant S as Dedicated server
    participant A as Offline analysis
    R->>S: Retain tickets and verify ticking coverage
    S->>A: Initial snapshot at end of tick T
    loop N ordinary server ticks
        S->>S: Track per-chunk ticking eligibility
    end
    S->>A: Final snapshot at end of tick T + N
    S->>R: Release probe resources
    A->>R: Coordinate changes and coverage
```

## Implementation

1. Reject zero, negative, fractional, overflowing and over-budget values before
   launch. Document the maximum and account for the requested interval in server tick
   and launcher wall-clock deadlines. Limit capture to the selected interior with a
   recorded halo. Preflight memory for both observations.
2. Register a test-only server tick callback. Check FULL status and block-ticking
   eligibility throughout the interval, including on a playerless server. Prevent
   automatic empty-server pauses for the disposable run. Record any interrupted
   eligibility per chunk. Keep ticket lifetimes explicit as in
   [RegionReviewGameTest](../../fabric/src/gametest/java/com/github/intplex/visualtest/RegionReviewGameTest.java).
   Never sleep on the server thread, place water, inject ticks or change tick speed.
3. Capture immutable
   [WorldDiagnostics](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java)
   fluid intervals at the same tick phase twice. Include waterlogging, fluid ID,
   source state, amount, falling property where applicable, block ID, server tick and
   game time. Hold encoding and Squaremap work outside the interval. Always unregister
   callbacks and release probe tickets on completion or failure.
4. Compare intervals offline by exact voxel position. Report newly wet, newly dry,
   flow-to-source, amount changes, fluid replacements and changes outside mapped
   bands. Keep partial coverage separate. Endpoint differences cannot establish the
   exact sequence, cause, equilibrium or absence of transient flow.

## Deliverables and acceptance

Write `probes/fluid-updates/result.json` with requested and actual tick deltas,
per-chunk coverage, transition totals, two compressed snapshots, a signed wet-cell
change map and an inspectable coordinate list. Link the
[clock semantics](../visualtest/artifacts.md). Missing snapshots or an incorrect interval
fail the measurement. Lost ticking coverage leaves affected claims unresolved.

Test one tick, an unchanged source, falling water, a newly waterlogged cell, a
wet-to-dry transition, a missed callback and shutdown mid-window. Demonstrate exact
timing without connected players. Omitting the flag must add no wait or second
snapshot.

## Implementation verification · 2026-12-26

The implementation adds test-only Java endpoint capture and ticking-ticket
ownership, bounded Python comparison/publication, CLI validation and CI coverage.
The operator contract is [timed fluid observations](../visualtest/fluid-updates.md).

- **226 Python tests passed**: verification/input lifecycle **59**, fluid
  comparison and integration **28**, cave geometry/integration **29**, aquifer
  intervals **20**, vegetation **15**, structures **15**, and offline inspection
  **60**. The [fluid fixtures](../../scripts/visualtest/tests/test_fluid_updates.py)
  cover unchanged sources, falling water, waterlogging, wet-to-dry changes,
  replacements, amount changes, malformed snapshots, exact timing and partial
  coverage. The [integration fixtures](../../scripts/visualtest/tests/test_fluid_verification.py)
  cover no-launch validation, omitted flags, shutdown interruption, offline
  inspection after producer removal and paired-result reference rebasing.
- **39 Java tests passed**: [fluid endpoint/tick accounting](../../fabric/src/test/java/com/github/intplex/visualtest/FluidUpdatesProbeTest.java)
  **8**, [observer dispatch](../../fabric/src/test/java/com/github/intplex/visualtest/VerificationSessionTest.java)
  **16**, [world diagnostics](../../fabric/src/test/java/com/github/intplex/visualtest/WorldDiagnosticsTest.java)
  **12**, and [headless lifecycle](../../fabric/src/test/java/com/github/intplex/visualtest/HeadlessVisualTestTest.java)
  **3**. These include missed/duplicate callbacks, one tick, interrupted eligibility,
  immutable compressed snapshots and waiting for coordinator publication before
  process exit. Both dedicated-server and GameTest sources compiled. Full Gradle
  execution took **1 minute**, with **1.619 seconds** in the test cases.
- Ruff checks passed for every changed Python file. The disabled-backend Gradle
  script check passed in **38 seconds**: **36 compatibility**, **4 publication**,
  **35 finalizer** and **14 server-finalizer** checks, plus retained-runtime
  configuration validation.
- The [CI workflow](../../.github/workflows/visualtest-verification.yml) configures
  Python fluid fixtures on Ubuntu and Windows and Java fixtures on Ubuntu. It
  does not launch Minecraft, accept a EULA or fetch geographic source data.
  Linux generated-world acceptance remains pending.

The principal commands were:

```console
python -m unittest discover -s scripts/visualtest/tests -p "test_verification*.py" -q
python -m unittest discover -s scripts/visualtest/tests -p "test_fluid*.py" -q
python -m unittest discover -s scripts/visualtest/tests -p "test_cave*.py" -q
python -m unittest discover -s scripts/visualtest/tests -p "test_aquifer*.py" -q
python -m unittest discover -s scripts/visualtest/tests -p "test_vegetation*.py" -q
python -m unittest discover -s scripts/visualtest/tests -p "test_structures*.py" -q
python -m unittest discover -s scripts/visualtest/tests -p "test_inspect*.py" -q
python scripts/visualtest/cli.py check --group gradle --offline
```

Java verification used Java **22.0.1**, `--offline`, `--no-problems-report` and
workspace-local temporary directories. The latter keep JUnit and JVM temporary
files writable in this checkout; disabling the optional problems report avoids
an existing report-file permission failure. The exact Java command was:

```powershell
$env:JAVA_HOME = 'C:/SSD-dev/java-jdk/jdk-22.0.1'
$env:JAVA_TOOL_OPTIONS = '-Djava.io.tmpdir=C:/SSD-dev/github-repos/terrarium-expanded/documentation/visualtest/evidence/fluids-implementation-20261226/java-temp'
.\gradlew.bat :fabric:test --tests '*FluidUpdatesProbeTest' --tests '*VerificationSessionTest' --tests '*WorldDiagnosticsTest' --tests '*HeadlessVisualTestTest' --offline --init-script documentation/visualtest/evidence/vegetation-implementation-20261226/test-init.gradle --no-problems-report --console plain
```

The bounded Windows pilot is retained under
`documentation/visualtest/evidence/fluids-implementation-20261226/fluids-001/`.
Its parent is the retained
`documentation/visualtest/evidence/aquifer-implementation-20261220/preview-002/`,
with seed **7123456**, Earth zoom **10**, half-open bounds
**[-97008,-71056,-96992,-71040)** and halo **1**. It observes **256 interior
columns**, **98,304 voxels per endpoint**, and **9 requested chunks**. Preflight
reserves **38,273,024 bytes** for both endpoints and records the radius-one
ticking tickets' potential **25-chunk FULL load footprint**, before ordinary
spawn/dependency generation. The request contains only `fluid-updates`, with
**1 elapsed ordinary server tick**. The existing accepted EULA was copied from
a previous owned run without changing acceptance.

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/aquifer-implementation-20261220/preview-002 --block-bounds -97008 -71056 -96992 -71040 --halo-chunks 1 --fluid-ticks 1 --eula build/visual-tests/verify-eaa091628b584947a85a0045740f3a6d-primary/runtime/eula.txt --java-home C:/SSD-dev/java-jdk/jdk-22.0.1 --offline --output documentation/visualtest/evidence/fluids-implementation-20261226/fluids-001
```

World `verify-b574166108e74c2eb3fc62a6c4242f8c-primary` completed generation,
Squaremap, active/persisted setting checks, save and normal shutdown. Verification
took **253.188 seconds**; Gradle reported **4 minutes 8 seconds**. Both snapshots
use `server-post-tick-after-full-v1`: server tick/game time **218** initially and
**219** finally. Initial, final and maximum connected-player counts were all
**zero**. All **9/9** requested chunks were FULL and block-ticking at both
boundaries, with **2 callback observations per chunk**, no interrupted ticks,
and **98,304/98,304 resolved voxel pairs**. Both retained dimension/noise resource
hashes matched the preview. Other scientific probes were `not-requested`.

There were **197 wet source voxels** at each endpoint, no falling or waterlogged
voxels, and **zero changed voxels**. All transition totals and signed wet-cell
deltas were zero. This is an observed unchanged one-tick source window; it does
not establish equilibrium or exclude changes in a longer interval. Nonzero
transitions and interrupted/shutdown windows are established by fixtures rather
than by altering the pilot world.

The independent stdlib-only
`documentation/visualtest/evidence/fluids-implementation-20261226/check_raw_fluids.py`
passed in **5.86 seconds**, retaining `fluids-001/raw-fluid-acceptance.json`.
It verified **11 file references**, byte-identical published/producer snapshots,
exact clocks and zero player counts, every per-chunk callback, all expanded
X/Y/Z states, transition totals, signed map values and native **16×16** PNG
dimensions. The zero-change map was also visually inspected. Offline
`inspect --probe fluid-updates --at -97008 -71056` retained
`fluids-001/inspect-fluid-column.json`, with the exact **218–219** interval,
complete coverage and zero changes; it created no world or network request.
Compact evidence occupies approximately **3.63 MB**, separate from the retained
owned runtime/save under `build/visual-tests/`.

Linux generated-world acceptance remains pending. The parent contains **128
degraded-source samples out of 256**, and the server retained biome fallback
warnings during broader startup/neighbor lookups. These limits remain visible;
this pilot establishes timed observation/publication and lifecycle consistency,
without certifying geographic truth, source-byte equality or preview parity.
