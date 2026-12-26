# 14 · Aquifer behavior

**Status** Implemented with automated checks and a successful controlled Windows
paired-world smoke test. Linux generated-world acceptance remains pending.
The [operator guide](../visualtest/aquifer-behavior.md)
describes the paired capture, controlled-input comparisons and retained maps.
Requires the [verification runner](12-minecraft-verification.md). Read the
[handoff index](README.md).

## Goal

Which underground fluid states change when aquifers are toggled? Show the location and
magnitude of the difference, including water that persists with aquifers disabled.

Invocation for a preview containing these columns

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --aquifers --output documentation/visualtest/evidence/aquifers-a
```

Budget **two fresh worlds**. The preview's configured aquifer mode determines which
world serves as the primary observation.

```mermaid
flowchart TD
    P[Resolved preview settings] --> A[Primary world]
    P --> T[Toggle generation.aquifers]
    T --> B[Control world]
    A --> M{Inputs and coverage verified?}
    B --> M
    M -->|Yes| D[Compare fluid intervals by coordinate]
    M -->|No| U[Preserve runs and explain mismatch]
```

## Implementation

1. Prepare separate scenarios from the exact resolved preset. Preserve the primary. In
   the control invert only `generation.aquifers`, keeping `generation.lava_aquifers`,
   caves, structures, seed, packs, bounds, halo and request order fixed. Show the
   effective modes using
   [EarthAquiferMode](../../common/src/main/java/com/github/intplex/earth/terrain/EarthAquiferMode.java).
   Review
   [NoiseBasedChunkGeneratorMixin](../../common/src/main/java/com/github/intplex/mixin/NoiseBasedChunkGeneratorMixin.java)
   and
   [NoiseChunkMixin](../../common/src/main/java/com/github/intplex/mixin/NoiseChunkMixin.java)
   before deciding which changes are plausible.
2. Generate sequentially. Verify both live and persisted settings with
   [EarthWorldEvidence](../../fabric/src/gametest/java/com/github/intplex/visualtest/EarthWorldEvidence.java).
   Archive the expected configuration patch and compare decoded presets, pack order
   and contents allowing only that edit. Check runtime, source byte identities and
   indexed FULL coverage. Explain every mismatch. Keep the existing strict same-input
   comparison unchanged.
3. Capture the same pre-probe observation phase in each world, before any optional
   extra ticks. Other requested probes operate on the primary only. Join
   [fluid intervals](../visualtest/artifacts.md) by X, Z and half-open Y spans. Count water,
   lava, waterlogged, flowing and source states separately, including transitions to
   and from dry cells. Split results above, at and below the modeled bed. Record
   actual tick ages where observable and remaining timing uncertainty. A surviving wet
   cell can reflect ocean repair, inland submersion or subsequent flow.

## Deliverables and acceptance

Write `probes/aquifers/result.json` with both run IDs, modes, comparisons, excluded
cells, transition counts and links to signed per-column change maps and exact changed
intervals. Label direction as enabled minus disabled even when the primary is
disabled. An unmatched source or unexpected preset difference prevents a controlled
conclusion. A failed world fails the experiment and preserves both attempts.

Test all three effective modes, reversed primary direction, an unchanged wet cavity, a
missing interval and a mismatched seed. Use the
[existing cave scenario](../../fabric/src/gametest/resources/scenarios/issue7-cave-water-z10.json)
for a bounded paired smoke test. Check totals against raw intervals and verify that
omitting the flag schedules no control.

## Implementation verification — 2026-12-20

Verified on Windows with Java 22 and Python 3.12 using the supported Fabric
Minecraft 1.21.11 backend. No EULA acceptance, version override, client or
screenshot was requested.

- The full Python suite passed **637 checks in 232.723 seconds**. The
  [interval fixtures](../../scripts/visualtest/tests/test_aquifer_behavior.py)
  cover all three modes, reversed primary direction, unchanged wet cells,
  missing intervals, mismatched seed/source inputs and exact accounting.
  The [paired lifecycle fixtures](../../scripts/visualtest/tests/test_verification_aquifers.py)
  exercise the actual evidence loader, pack audit, closed-world validation,
  comparison and offline inspection, including deep Windows paths, paired cave
  publication, failed worlds and omission of the flag.
- The Java selection passed **35 Fabric and five common checks in 33 seconds**:
  `:fabric:test --tests '*VerificationSessionTest' --tests '*HeadlessVisualTestTest' --tests '*RegionGenerationTest' --tests '*Cave*Test' --tests '*Aquifer*Test' --tests '*EarthWorldEvidenceTest' :common:test --tests '*EarthAquifer*Test'`.
  [Aquifer capture](../../fabric/src/test/java/com/github/intplex/visualtest/AquiferProbeTest.java),
  [pre-launch source setup](../../fabric/src/test/java/com/github/intplex/visualtest/AquiferSourceBootstrapTest.java)
  and active/persisted profile checks remain test infrastructure outside the
  production JARs. Gradle compatibility, publication and finalization checks
  passed in **55 seconds** through `python scripts/visualtest/cli.py check --group gradle`.
- The [CI workflow](../../.github/workflows/visualtest-verification.yml)
  configures Python checks on Windows/Ubuntu and Java/compatibility checks on
  Ubuntu. It starts no Minecraft world and accepts no EULA. This configuration
  does not establish Linux generated-world acceptance.

The bounded pilot starts from `issue7-cave-water-z10`, seed `7123456`, zoom 10,
half-open bounds `[-97008,-71056,-96992,-71040)` and halo 1. Its fresh
`preview-002` sampled **256 valid columns**, zero missing, 128 degraded-source
columns and 256 complete water-input observations in **48.453 seconds**,
retaining **669,700 bytes**. Degraded source support is retained explicitly and
does not become geographic truth or preview/block parity.

```console
python scripts/visualtest/cli.py preview --scenario issue7-cave-water-z10 --block-bounds -97008 -71056 -96992 -71040 --layers none --output documentation/visualtest/evidence/aquifer-implementation-20261220/preview-002
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/aquifer-implementation-20261220/preview-002 --block-bounds -97008 -71056 -96992 -71040 --halo-chunks 1 --aquifers --output documentation/visualtest/evidence/aquifer-implementation-20261220/paired-002
```

The controlled pair `verify-eaa091628b584947a85a0045740f3a6d-primary` and
`verify-eaa091628b584947a85a0045740f3a6d-control` completed in **408.000 seconds**
(primary 217.891, control 189.672). Each world completed nine indexed FULL
chunks, its map, live/persisted settings verification, save and normal shutdown.
All **eight controlled-input comparisons matched**. Primary mode was
`water_only`, control `off`, with `generation.lava_aquifers=false` preserved.
Each generation inventory retained **1,484 stable decoder-input records**, zero
changed or missing keys. The model-read scopes were explicitly empty and
accepted alongside those complete matching generation inventories. The test-only
pre-launch observer includes startup classpath source bytes; conservative
speculative/shared read scope and missing individual fluid ages remain explicit.
Loom's temporary common-pack ID is canonicalized only with a verified marker,
loaded-code origin and code/resource fingerprints; original orders are retained.

Across **256 columns / 98,304 block cells**, the comparison found **174 changed
cells in 62 columns**, all below the modeled bed, and **zero excluded cells**.
Aquifers enabled retained 197 water source cells; disabled retained 23. All 23
were unchanged wet cells. No lava, flowing or waterlogged cells were observed.
The snapshots used the common pre-probe phase at server tick/game time **154**
for the primary and **144** for the control. Observed chunk inhabited times were
zero; exact generation and fluid tick ages remain unobserved.

The retained report and exact interval/maps are under
`documentation/visualtest/evidence/aquifer-implementation-20261220/paired-002/`,
including `report.html` and `probes/aquifers/result.json`, with **8,049,801 bytes**
retained. The independent raw acceptance script
`documentation/visualtest/evidence/aquifer-implementation-20261220/check_raw_intervals.py`
expanded all 98,304 voxel states and verified 174 exact changed states/spans,
23 unchanged wet cells, all 256 signed per-column water deltas and all 17 result
reference hashes. Its receipt is `raw-interval-acceptance.json` in that evidence
folder. Offline `inspect --probe aquifers --at -97006 -71056` reported a water
delta of two cells, two changed fluid cells and one unchanged wet cell without
launching a world. The north-up 16-by-16 water delta map was visually inspected:
positive blue, zero white, no negative water deltas.

The original `preview/` failure remains retained because the checkout changed
during sampling. `paired-001/` also remains failed: both producer worlds
completed, but a deep Windows retained-pack path broke the audit, and separate
inspection found two startup source records lacking byte identity. Those
failures led to extended filesystem-path handling and the pre-launch source
observer; no failed evidence was overwritten or promoted into a controlled
result.

Linux generated-world acceptance remains pending. This bounded Windows pair
establishes the observed aquifer toggle difference for its matched conservative
source batches; it does not certify equal fluid ticking ages, wider cave
containment, actual fluid movement or geographic correctness.
