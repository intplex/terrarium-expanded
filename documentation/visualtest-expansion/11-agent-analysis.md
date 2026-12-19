# 11 · Analysis tools for AI agents

**Status** — Proposed. Requires [03](03-java-preview.md), plus [10](10-before-after.md) for change queries. Read the [handoff index](README.md), [contract](contract.md) and [diagnostics guide](../visualtest/diagnostics.md).

## Outcome

Give an agent deterministic, bounded queries over saved previews and changes. It should be able to explain a cliff, find newly dry samples and select a small Minecraft follow-up using numeric records alone. All queries run offline with Python's standard library.

## Proposed interface

```console
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --at -1 0
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --transect -24 0 23 0 --fields terrainY,effectiveSolidTopY,mappedWaterSurfaceY
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/delta-ab --rank water-loss --limit 10 --output documentation/visualtest/evidence/water-review
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/check-a --probe water-placement --at -1 0
```

## Implementation

1. Add `inspect` to [the CLI](../../scripts/visualtest/cli.py). Detect supported manifest kinds and validate versions before reading planes. Default to a summary. Support a point, a line segment, a half-open rectangle or ranked regions. Accept `--fields`, positive bounded `--limit` and deterministic continuation with the parent digest. An optional new output directory retains exact query arguments, `finding.json`, readable Markdown and a coordinate-linked image. Emit one JSON object on stdout. Put operational logs on stderr.
2. Publish a schema and examples for returned field names, units, status, input hashes, coverage, missing reasons, parent links, sampled coordinates, values, ranks and continuation. Preserve integer precision for coordinates and string seeds. A point between retained samples returns its containing cell and actual sampled X/Z with `exact=false`. Never return a nearby sample as an exact observation. For transects traverse intersected grid cells once in order and retain gaps.
3. Derive preview leads for adjacent height steps, constant mapped water elevations and ocean boundaries. Add change queries for absolute bed shifts, ocean flips, water gains/losses and biome transitions. Reuse [geographic analysis](../../scripts/visualtest/lib/geography.py) where semantics match. Do not infer a physical cliff, a drained lake or a geographic error without appropriate evidence. Report spacing and denominator. Cluster across seams with stable sorting by score, then Z and X. Restrict work to requested tiles and cap returned records.
4. Include a small suggested block rectangle clipped to the parent footprint, sample coordinate, evidence links and a reproducible follow-up query for each lead. For a coarse preview suggest finer sampling first. Where new block evidence would help, return suggested arguments for [verification](12-minecraft-verification.md). Never execute those suggestions.
5. Share [outcome handling](../../scripts/visualtest/lib/outcomes.py) for `--expectations FILE` and `--require-conclusion`. Validate an allowlist of metrics, comparators, units, support and minimum sample counts. Publish `availableMetrics`. Default findings are observations. With a required conclusion use 0 for passed, 1 for invalid input or execution error, 2 for insufficient support or no checks, 3 for a failed check. Keep unknowns, missing layers and uncontrolled comparisons visible.
6. Add readers for [parity](19-preview-parity.md) and [verification](12-minecraft-verification.md) as those formats become available. Test against fixtures in the meantime. Accept `--probe ID` only for a matching result. Return observations with world ID, evidence phase, clock and paths to the supporting records. A cave path, a structure start and a changed fluid interval need different record types. Expose a missing or unrequested probe without starting it. Keep all parent outcomes visible.

## Example point response

This abbreviated fixture shows a coarse observation. An agent can tell which column was actually sampled before using it in a follow-up.

```json
{
  "schemaVersion": 1,
  "kind": "point",
  "requested": {"x": -1, "z": 0},
  "sampled": {"x": -2, "z": 2},
  "blocksPerPixel": 4,
  "exact": false,
  "fields": {"effectiveSolidTopY": 58, "mappedWaterSurfaceY": 62},
  "units": {"effectiveSolidTopY": "block Y", "mappedWaterSurfaceY": "block Y"},
  "phase": "preview",
  "status": "observed"
}
```

## Acceptance

Test subprocess JSON parsing with normal and debug logging. Cover negative coordinates, empty results, a coarse off-grid point, clipped bounds, a transect across a missing tile, duplicate ranks and a changed index between pages. Recompute one changed region by hand. Include a pass, a failure and an unresolved expectation on the same fixture with different checks. Verify deterministic ordering, bounded output and zero network or game calls. Add a worked example to the agent workflow that moves from summary to coordinates to an explicitly selected follow-up.
