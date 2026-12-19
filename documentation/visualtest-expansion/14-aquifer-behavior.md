# 14 · Aquifer behavior

**Status** Proposed. Read the [handoff index](README.md) and implement the
[verification runner](12-minecraft-verification.md) first.

## Goal

Which underground fluid states change when aquifers are toggled? Show the location and
magnitude of the difference, including water that persists with aquifers disabled.

Proposed invocation for a preview containing these columns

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
