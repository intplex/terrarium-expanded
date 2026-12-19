# 16 · Structures

**Status** Proposed. Read the [handoff index](README.md) and implement the
[verification runner](12-minecraft-verification.md) first.

## Goal

Count actual structure starts and show which bounding boxes cross the selected
terrain. The boolean `verify --structures` requests observation only. Preserve
the preview's generation settings, including `generate-structures` and village
policy. The existing `run` and `survey plan` option `--structures on|off|scenario`
keeps its separate meaning. No other probe is required.

Proposed invocation for a preview containing these columns

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --structures --output documentation/visualtest/evidence/starts-a
```

## Implementation

1. Register `structures` with the runner. Check the actual server setting and
   [EarthWorldgenToggles.allowsStructure](../../common/src/main/java/com/github/intplex/earth/terrain/EarthWorldgenToggles.java)
   against the requested profile. Record disabled generation explicitly and
   preserve any unexpected starts. Fail a settings mismatch.
2. Reuse [WorldDiagnostics.snapshot](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java)
   and its `data/structures.json`. On the server thread, verify every required
   interior and halo chunk reached FULL. Collect valid `getAllStarts()` entries,
   deduplicated by registry ID and start chunk X/Z within one world. Preserve
   inclusive bounding boxes and fail conflicting duplicate records. Avoid extra
   chunk loads, placement queries and structure generation.
3. Apply the following independent tests. Use the containing chunk's minimum
   block coordinates even when bounds are negative or unaligned.

| Start chunk origin inside half-open bounds | Box overlaps scored X/Z | Use |
| --- | --- | --- |
| Yes | Either | Count once in the census |
| No | Yes | Show crossing box and keep as a possible neighbor |
| No | No | Keep as a possible neighbor only |

4. Factor the observation logic in [monument_analysis](../../scripts/visualtest/lib/investigate.py)
   for same-type nearest neighbors. Include halo candidates, mark edge-censored
   distances and retain null when no neighbor is observed. Preserve resolved
   placement and biome tag evidence for monuments. Avoid inferring eligibility
   from a single biome sample or density from a single start.

## Deliverables and acceptance

Write `probes/structures/result.json` with per-ID counts, scored area, surveyed
footprint, generation switches and links to the start records. Add a north-up
overlay with distinct symbols for scored origins and crossing boxes. Boxes
indicate possible overlap. Starts beyond the observed halo remain unknown.

- Test duplicate starts, two IDs at one origin, an invalid start, negative
  coordinates, exclusive upper edges, a halo-only intersection and missing FULL
  chunks. Check a known pair one chunk apart yields 16 blocks.
- Compare a bounded run against its diagnostic records. Distinguish disabled
  generation from enabled generation with zero observed starts. Verify old
  structure overrides still work and omitted probes produce no probe output.
