# 15 · Vegetation

**Status** Implemented; see the verification record below for measured checks
and pending environments. Read the [operator guide](../visualtest/vegetation.md),
[handoff index](README.md) and [verification runner](12-minecraft-verification.md).

## Goal

Show where leaves, woody blocks and other plants occur above the measured ground
in a generated world. A reviewer should be able to select a patch where the
rendered surface obscures the terrain and see what grew or was placed there.
Only `verify --vegetation` requests this probe. It works independently of other
probes. Leave ordinary previews and world generation unchanged.

Invocation for a preview containing these columns

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --vegetation --output documentation/visualtest/evidence/cover-a
```

## Implementation

1. Register `vegetation` with the runner. Extend the server-thread scan in
   [WorldDiagnostics](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java)
   with an optional accumulator. Read each scored column once, top down, while
   tickets hold successful FULL chunks. Keep the original `treeCover` and
   `groundY` policies intact. The existing cover predicate includes snow and
   replaceable blocks, so it cannot classify plants by itself.
2. Above the first accepted ground, collect the highest Y, block ID and voxel
   count per category. Use resolved leaf, log, flower and sapling tags plus
   explicit versioned vanilla lists for other land and aquatic plants. Publish
   the resolved ID lists and precedence for overlapping tags. Track waterlogging
   independently. Exclude snow, ice, bare soil and air. Keep unmatched cover IDs
   available for review. Unknown ground makes above-ground metrics unavailable.
3. Copy immutable results to the encoding worker. Join by X/Z to the same
   snapshot's ground, surface biome and visible height. Calculate canopy height
   as highest leaf Y minus ground Y where both exist. Report leaf cover as
   unique columns with leaves divided by columns with known ground. Break down
   counts by biome and show each denominator. Individual trees and the origin
   of placed logs cannot be inferred from these measurements.

## Deliverables and acceptance

Under `probes/vegetation/`, write the runner's `result.json`, lossless
`columns.json.gz`, a north-up `cover.png` colored by highest plant category
and `canopy-height.png` in blocks. Include legends, distinguish bare ground from
unknowns and expose overlapping categories on coordinate lookup.

- Extend [WorldDiagnosticsTest](../../fabric/src/test/java/com/github/intplex/visualtest/WorldDiagnosticsTest.java)
  with leaves above logs, buried logs, snow over leaves, waterlogged vegetation,
  bare ground and missing ground. Three known columns with one leafy column and
  one additional unknown must yield 1/3 cover. Zero eligible columns yield null.
- Verify one small forest window. Recompute counts from the retained rows and
  check pixel alignment against sampled block IDs. Fail extraction for a missing
  FULL chunk. Without the flag, assert the accumulator and probe files are absent.

## Implementation verification — 2026-12-26

Implemented on the supported Fabric Minecraft **1.21.11** backend, verified on
Windows with Java **22.0.1** and Python **3.12**. No EULA acceptance, graphical
client, screenshots or additional fluid ticks were requested.

- `python scripts/visualtest/cli.py check --group python` passed **653 tests in
  202.671 seconds**. The [vegetation fixtures](../../scripts/visualtest/tests/test_vegetation.py)
  and [lifecycle fixtures](../../scripts/visualtest/tests/test_vegetation_verification.py)
  cover exact 1/3 and null denominators, snow, buried logs, waterlogging,
  overlapping categories, unknown ground, corrupt evidence, bounded publication,
  omitted flags and offline inspection. The
  [paired fixture](../../scripts/visualtest/tests/test_verification_aquifers.py)
  also checks primary-only vegetation capture and relocated artifact references
  when combined with aquifers.
- **41 Java checks passed** with `:fabric:test --tests '*Vegetation*Test'
  --tests '*WorldDiagnosticsTest' --tests '*VerificationSessionTest'
  --tests '*HeadlessVisualTestTest' --tests '*RegionGenerationTest'` in a
  **72-second** Gradle invocation. The [scan](../../fabric/src/test/java/com/github/intplex/visualtest/WorldDiagnosticsTest.java),
  [classification/encoding](../../fabric/src/test/java/com/github/intplex/visualtest/VegetationDiagnosticsTest.java)
  and [observer](../../fabric/src/test/java/com/github/intplex/visualtest/VegetationProbeTest.java)
  fixtures preserve legacy ground/tree-cover decisions and reject missing FULL
  coverage. Local JUnit temporary storage was selected by the retained
  `test-init.gradle` to avoid sandbox access restrictions.
- `python scripts/visualtest/cli.py check --group gradle` passed compatibility,
  publication and finalization checks in **28 seconds**. The
  [CI workflow](../../.github/workflows/visualtest-verification.yml) includes
  vegetation fixtures on Windows/Ubuntu and Java checks on Ubuntu, without
  starting Minecraft or accepting a EULA. That configuration is not measured
  Linux runtime acceptance.

The bounded pilot used `lake-como-z10-vanilla`, seed `7123456`, zoom **10**,
half-open bounds **[6528,-37616,6560,-37584)** and halo **1**. Settings, packs,
generation toggles and structure generation were inherited from the retained
preview. The fresh numeric preview measured **1,024 valid samples**, zero
missing, **1,023 degraded-source** samples and complete water inputs in
**104.031 seconds**. Degraded source support remains explicit; this test does not
establish geographic correctness or identical consumed geographic bytes.

```powershell
python scripts/visualtest/cli.py preview --scenario lake-como-z10-vanilla --block-bounds 6528 -37616 6560 -37584 --layers none --output documentation/visualtest/evidence/vegetation-implementation-20261226/preview-002

$env:JAVA_TOOL_OPTIONS = (($env:JAVA_TOOL_OPTIONS + ' -Djava.io.tmpdir=C:/SSD-dev/github-repos/terrarium-expanded/documentation/visualtest/evidence/vegetation-implementation-20261226/java-temp').Trim())
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/vegetation-implementation-20261226/preview-002 --block-bounds 6528 -37616 6560 -37584 --halo-chunks 1 --vegetation --output documentation/visualtest/evidence/vegetation-implementation-20261226/vegetation-002
```

The existing workspace-local Java temp directory avoids a sandbox restriction on
opening temporary JARs in the Windows system temp directory. Use a new output ID
for another run; the paths above identify retained evidence.

World `verify-dfbaea4e99a345f593110ff161093732-primary` completed **16/16 requested
FULL chunks**, its Squaremap render, active/persisted settings checks, save and
normal shutdown. Verification completed in **182.829 seconds**, with vegetation
captured at server tick/game time **146** in the common initial observation
phase. Both dimension/noise resource hashes matched the preview. Other probes
were `not-requested`.

All **1,024 scored columns** had known ground and generated surface biome
`minecraft:taiga`. The scan measured **587 leafy columns / 1,024 eligible
columns = 57.32421875% cover**, **1,356 leaf voxels**, **191 woody voxels in 28
columns**, **2 flower voxels**, and **86 other land-plant voxels in 67 columns**.
There were **627 planted columns**, **397 bare columns**, no unmatched cover,
and no aquatic, sapling or waterlogged plant voxels. Canopy height ranged from
**1 to 12 blocks**. Category counts overlap and do not count individual trees.

The retained maps were visually inspected. The independent
`documentation/visualtest/evidence/vegetation-implementation-20261226/check_raw_vegetation.py`
recomputed every global/biome denominator and voxel total, checked seven evidence
references, and verified **all 1,024 pixels in each map** against the retained
highest block IDs and legend. Its receipt is
`vegetation-002/raw-vegetation-acceptance.json`. This establishes retained-row/map
agreement; rows do not retain every voxel ID for an independent whole-world
rescan. Offline `inspect --probe vegetation --at 6543 -37616` retained spruce
leaves at Y 77, spruce logs up to Y 75, ground at Y 68, canopy height 9 and both
category counts. The lookup is retained as `vegetation-002/inspect-overlap.json`.
The final compact evidence occupies about **4.51 MB**, including that lookup.

Earlier attempts remain intact: `preview-001/` rejected checkout edits during
sampling, and `vegetation-001/` was interrupted before world loading after the
system-temp JAR access failure. The first broad Python run also exposed Windows
path-length failures from an unnecessarily deep local fixture temp directory;
rerunning with the normal short temp location passed all 653 tests. No failed
attempt was overwritten or counted as acceptance.

Linux generated-world acceptance remains pending. Runtime vegetation acceptance
is limited to this Windows forest window; synthetic fixtures establish aquatic,
waterlogging, missing-ground and overlapping-tag cases not present in that world.
