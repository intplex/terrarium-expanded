# 15 · Vegetation

**Status** Proposed. Read the [handoff index](README.md) and implement the
[verification runner](12-minecraft-verification.md) first.

## Goal

Show where leaves, woody blocks and other plants occur above the measured ground
in a generated world. A reviewer should be able to select a patch where the
rendered surface obscures the terrain and see what grew or was placed there.
Only `verify --vegetation` requests this probe. It works independently of other
probes. Leave ordinary previews and world generation unchanged.

Proposed invocation for a preview containing these columns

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
