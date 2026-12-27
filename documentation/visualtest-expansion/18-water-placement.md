# 18 · Actual surface water placement

**Status** — Implemented; verification status below records the measured scope.
Uses the [verification runner](12-minecraft-verification.md). Read the
[operator guide](../visualtest/water-placement.md), [handoff index](README.md)
and [artifact policies](../visualtest/artifacts.md).

## Outcome

At a recorded server tick, measure where the mapped water band was actually wet, missing, displaced or covered by ice. Explain a mismatch in terms of observable blocks and mapped values. A single snapshot cannot establish the cause, original placement instant or long-term equilibrium.

Invocation

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -16 -16 16 16 --water-placement --output documentation/visualtest/evidence/placed-water-a
```

## Implementation

1. Register `water-placement`. At the primary observation use [WorldDiagnostics](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java) column scans and interval conventions on ticketed FULL chunks. Capture surface class, ground, water top, contiguous bottom, observed floor, ice, fluid ID, source state, amount, waterlogging and gaps. Include the actual block at the mapped bed and its supporting face where known. Preserve build limits, tick and game time.
2. Get full-resolution model references from [TerrainInvestigationEvidence](../../fabric/src/gametest/java/com/github/intplex/visualtest/TerrainInvestigationEvidence.java), with their own phase recorded. Keep the original preview distinct and join it only where sampled. Check profile, generation version, source identity and reference policy. If a reference changed between phases, retain observations but flag attribution as unresolved.
3. Build eligible candidate intervals with the shared production policy and clip to the dimension. For a normal band use `[effectiveSolidTopY + 1, mappedWaterSurfaceY + 1)`. Count expected wet cells, observed plain water within the band, absent cells and water beyond the band. Distinguish no candidate, unknown support, open water, flowing water, waterlogging and ice. Do not classify a known legitimate submerged shaft, isolated bed infill or cave water as a defect solely because it extends below the band.
4. Write `probes/water-placement/result.json`, lossless joined rows, a categorical agreement image and a signed actual-minus-mapped water-top map for applicable pairs. Show denominators, top discrepancies and example transects. Report separately measured block columns and matched preview samples. Link follow-ups for [caves](13-cave-drainage.md) or [fluid updates](17-fluid-updates.md) without invoking them.

## Acceptance

Test a closed lake bed, an open dry breach, a wet shaft, another fluid, ice cover, a one-cell restored bed, a dry ocean classification and a waterlogged plant. Hand-check an eligible band from Y=60 through 62 above bed 59 with one air gap. Expect three candidates and two plain wet cells. A missing observation is excluded explicitly. Run a bounded inland-water scenario and reconcile a selected column with the original interval data. Verify the flag alone adds no control world or timed second observation.

## Implementation verification · 2026-12-26

The implementation adds a test-only Java water-placement observer, bounded
Python mapped-band joins, offline coordinate observations and two aligned maps.
Its operator contract is [water placement observations](../visualtest/water-placement.md).

The final Windows Java run completed **242 test cases**, with **zero failures** and
**four existing Windows skips**. The
[water observer tests](../../fabric/src/test/java/com/github/intplex/visualtest/WaterPlacementProbeTest.java)
cover the bounded one-snapshot request, policy-selected intervals, copied
immutable observations and retained block/reference states. The
[Python accounting fixtures](../../scripts/visualtest/tests/test_water_placement.py)
and [orchestration fixtures](../../scripts/visualtest/tests/test_water_verification.py)
cover the specified synthetic water cases, exact interval partitions, missing
observations, compact offline readers and no implicit control or timed endpoint.
The final focused `test_water*.py` run passed **52 tests** in **19.6 seconds**.
It includes a maximum accepted **16,384-column / 1,048,576-voxel** fixture
whose compact result remains below the offline reader's **32 MiB** limit,
plus missing-column coverage and joined-row index regressions. Ruff passed
for every changed Python file. The disabled-backend Gradle script checks
passed in **17 seconds**. The complete Python regression rerun passed
**738 tests** in **342.889 seconds** after the fixture-publication correction
described below.

The [CI workflow](../../.github/workflows/visualtest-verification.yml) configures
Python water fixtures on Ubuntu and Windows and Java water fixtures on Ubuntu.
It does not accept the EULA, fetch geographic source data or launch a world.
Linux generated-world acceptance remains pending.

The bounded Windows inland-water pilot is retained under
`documentation/visualtest/evidence/water-placement-implementation-20261226/water-001/`.
It starts from
`documentation/visualtest/evidence/aquifer-implementation-20261220/preview-002/`,
with seed **7123456**, Earth zoom **10**, half-open bounds
**[-97008,-71056,-96992,-71040)** and halo **1**. The request selects only
`water-placement`, with **256 scored columns**, **98,304 full-height voxels**,
**nine requested FULL chunks**, **19,398,656 estimated retained bytes**,
**one snapshot** and **zero interval tick budget**. An existing accepted root
`eula.txt` supplied the acceptance state without modification. Java was
**22.0.1**, with offline dependency resolution.

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/aquifer-implementation-20261220/preview-002 --block-bounds -97008 -71056 -96992 -71040 --halo-chunks 1 --water-placement --java-home C:/SSD-dev/java-jdk/jdk-22.0.1 --offline --output documentation/visualtest/evidence/water-placement-implementation-20261226/water-001
```

World `verify-5106db78a2434607bd045780c45e3992-primary` completed generation,
Squaremap, retained-input/resource checks, save and normal shutdown.
Verification wall time was **283.25 seconds**; Gradle reported **4 minutes
38 seconds**. The snapshot's server tick and game time were both **185**.
No control world, timed second observation or additional scientific probe ran.

All **256 columns** were measured, with **103 eligible bands**, **153 supported
columns without candidates**, and **zero missing or unknown-model columns**.
The **126 candidate cells** partition into **23 plain source-water cells**,
**87 ice cells** and **16 absent cells**. There was no candidate waterlogging,
embedded water, other fluid or flowing water. The capture also contains
**120 plain-water cells below eligible bands** and **54 plain-water cells in
columns without candidates**; these are descriptive observations, without a
defect claim. There are **57 applicable water-top pairs**. All **256 original
preview coordinates** matched retained samples, with **zero changed sampled
model values**.

At selected column **(-97007,-71056)**, the mapped bed is **Y=60**, mapped head
**Y=62**, and candidate interval **[61,63)**. The original intervals show plain
source water at **Y=61** and ice at **Y=62**, so two candidates partition into
one plain-water cell and one ice cell, with **zero absent cells**. The actual
plain-water top is **61**, giving **actual minus mapped = -1 block Y**. The
mapped-bed block is gravel with a full observed upper face. This reconciles
the categorical ice observation and signed water-top result without treating
ice as dry missing water.

The independent stdlib-only checker
`documentation/visualtest/evidence/water-placement-implementation-20261226/check_raw_water.py`
passed in **0.078 seconds**, retaining `water-001/raw-water-acceptance.json`.
It verified **11 evidence references**, byte-identical published/producer
snapshots, every measured column's intervals and candidate counts, exact map
values and native **16×16** PNG dimensions. Both maps were also visually
inspected. Offline coordinate inspection succeeded, retaining its finding
under the directory
`documentation/visualtest/evidence/water-placement-implementation-20261226/inspect-water-column.json/`;
the `.json` suffix names an output directory, containing `finding.json`,
`query.json` and related artifacts. Inspection created no new world.

Attribution remains **unresolved** because production supplies no independent
generation-version identifier. The retained profile, reference/candidate
policies, observed source-key comparisons and joined model-value comparisons
matched; those facts do not fill the missing version or establish original
generation-time block causation. The parent retains **128 degraded-source
samples out of 256**, and the server retained startup biome-fallback warnings.
These limitations remain visible. The pilot establishes capture, accounting,
offline publication and lifecycle consistency; it does not certify geographic
truth, equilibrium or preview parity.

The final compact-reader writer was also exercised offline against those
original generated bytes. The separate product
`documentation/visualtest/evidence/water-placement-implementation-20261226/reader-002/`
pins the original verification index and retains the same world/observation
identity, with an explicit `offlineDerivation` record and no world launch.
Its **291,694-byte** result preserves the measured totals and both exact maps;
the independent checker passed again in **0.047 seconds**. A coordinate query
under `inspect-final-reader/` returned the selected ice column, tick **185**,
delta **-1**, `joinedColumnIndex: 1`, and `worldCreated: false`.
The original `water-001/` publication remains intact. An earlier offline-copy
attempt hit Windows path-length limits and remains incomplete under
`water-001-final-reader/`; the successful replay uses long-path-aware copying.

The first full Python run exposed an existing comparison-fixture race:
the fixture published a complete receipt before changing its terrain planes,
allowing the regional watcher to observe a transient hash mismatch. The
[fixture helper](../../scripts/visualtest/tests/test_regional_preview.py)
now supports staging, and the
[seam comparison test](../../scripts/visualtest/tests/test_preview_compare.py)
publishes its final receipt atomically after all bytes are ready. Its eight
tests passed on rerun. This changes fixture publication, not production
terrain or regional receipt validation.

Principal commands:

```console
python -m unittest discover -s scripts/visualtest/tests -p "test_water*.py" -q
python scripts/visualtest/cli.py check --group python
python scripts/visualtest/cli.py check --group gradle --offline
```

Java validation used `:fabric:test --tests 'com.github.intplex.visualtest.*'`
with Java **22.0.1**, `--no-problems-report`, and a workspace-local
`-Djava.io.tmpdir=.../build/visual-test-config/java-test-tmp`. The workspace
temporary directory avoids existing sandbox restrictions on the Windows
user temporary directory.
The final run took **1 minute 30 seconds**, compiling both dedicated-server
and GameTest sources.

The final interval capture reads the actual vanilla `WATERLOGGED` property,
with a real-block-state regression distinguishing dry/wet slabs, a waterlogged
sea pickle, seagrass containing embedded water, and plain water. Existing
`WorldDiagnostics` cover summaries retain their original conventions. The
pilot has **zero water-bearing non-water-block voxels** over its full captured
height, so this precision correction does not change any pilot counts or maps.
