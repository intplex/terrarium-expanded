# 13 · Cave drainage

**Status** Proposed. Read the [handoff index](README.md) and implement the
[verification runner](12-minecraft-verification.md) first.

## Goal

Does a mapped bed have an opening into an observed cavity? Can a path from actual
surface water reach that cavity under stated height and collision constraints? Give a
reviewer a route they can inspect block by block. Measuring water loss over time
belongs to [fluid updates](17-fluid-updates.md).

Proposed invocation for a preview containing these columns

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
