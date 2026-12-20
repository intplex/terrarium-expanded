# 11 · Analysis tools for AI agents

**Status** — Implemented for saved single/regional previews and comparisons, with fixture readers for future parity/verification producers. The [operator guide](../visualtest/agent-analysis.md), [response schema](../visualtest/schemas/inspection-v1.schema.json) and [verification status](#implementation-verification--2026-12-20) describe the installed behavior and acceptance limits. Requires [03](03-java-preview.md), plus [10](10-before-after.md) for change queries. Read the [handoff index](README.md), [contract](contract.md) and [diagnostics guide](../visualtest/diagnostics.md).

## Outcome

Give an agent deterministic, bounded queries over saved previews and changes. It should be able to explain a cliff, find newly dry samples and select a small Minecraft follow-up using numeric records alone. All queries run offline with Python's standard library.

## Interface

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
  "units": {"effectiveSolidTopY": "block-y", "mappedWaterSurfaceY": "block-y"},
  "phase": "preview",
  "status": "observed"
}
```

## Acceptance

Test subprocess JSON parsing with normal and debug logging. Cover negative coordinates, empty results, a coarse off-grid point, clipped bounds, a transect across a missing tile, duplicate ranks and a changed index between pages. Recompute one changed region by hand. Include a pass, a failure and an unresolved expectation on the same fixture with different checks. Verify deterministic ordering, bounded output and zero network or game calls. Add a worked example to the agent workflow that moves from summary to coordinates to an explicitly selected follow-up.

## Implementation verification — 2026-12-20

The public `inspect` command reads retained single/regional previews and
aligned comparisons offline using Python's standard library. The
[reader](../../scripts/visualtest/lib/inspect_data.py) checks versions, frozen
ownership, receipts and input identities, restricting regional numeric reads
to requested cell owners. Comparison gzip streams have bounded decoding and
exact length/hash validation. Sample pages retain only the selected page
positions; full-window caches have a 128 MiB total byte cap. Parents remain
unchanged.

The [query engine](../../scripts/visualtest/lib/inspect_query.py) emits exactly
one JSON object at normal and debug logging levels. Summary, point, transect,
half-open rectangle and ranked selection preserve actual sampled coordinates,
missing reasons, units, coverage, parent outcomes and hashes. Pages return at
most 1,000 records; continuation pins both query and parent digest. New output
directories retain exact arguments, JSON, a Markdown observation table and
coordinate-linked SVG. Point diagrams fit their containing retained cell.

The [ranking engine](../../scripts/visualtest/lib/inspect_ranks.py) scans at
most 262,144 selected retained cells. Eight selectors cover adjacent bed steps,
equal mapped heads, observed ocean boundaries, absolute bed shifts and
directional ocean/water/biome transitions. Four-neighbour components join across
seams with deterministic score/Z/X ordering and explicit sample or neighbour
denominators. Height rank scores use `block Y`; retained heights use `block-y`
and comparison deltas `block-y-delta`. Coarse leads suggest finer sampling first.
No suggestion executes a producer or establishes a physical cliff, drained
lake, placed-fluid change or geographic correctness claim.

[Shared outcome handling](../../scripts/visualtest/lib/outcomes.py) evaluates
allowlisted inclusive numeric bounds, exact optional units and minimum sample
support. Returned-page metrics and complete selected-rank-population metrics
have distinct explicit scope. Missing support or an uncontrolled descriptive
comparison cannot pass a required conclusion. Required conclusions return 0
passed, 1 invalid/error, 2 insufficient support/no checks or 3 failed. Ordinary
queries retain observations and all parent outcomes.

Focused [CLI](../../scripts/visualtest/tests/test_inspect_cli.py),
[traversal/query](../../scripts/visualtest/tests/test_inspect_query.py),
[reader](../../scripts/visualtest/tests/test_inspect_data.py),
[ranking](../../scripts/visualtest/tests/test_inspect_ranks.py),
[result](../../scripts/visualtest/tests/test_inspect_results.py) and
[inspection outcome](../../scripts/visualtest/tests/test_inspect_outcomes.py)
suites cover
normal/debug subprocess JSON, negative/coarse coordinates, clipped/empty
selections, transects crossing gaps, duplicate scores, changed-index
continuation, unsupported versions, corruption, sparse-page memory bounds,
unchanged parents and zero network/launcher calls. The hand-computable change
fixture joins deltas **+1 and +5** into **2** samples with peak score **5**,
ahead of an isolated **−2** shift. The same fixture exercises passing, failing
and unresolved checks. The final maintenance run passed **534 Python tests in
108.782 seconds**; the focused inspection suites contain **60** passing tests.
The legacy outcome suite also passes. The complete command, stdout and stderr
are retained as `python-check.json`, `python-check.stdout.log` and
`python-check.stderr.log` in the pilot evidence directory below.

The [result adapters](../../scripts/visualtest/lib/inspect_results.py) accept
versioned fixtures for cave paths, structure starts, fluid intervals, water
placement, aquifer/vegetation observations and parity records. Matching probe
IDs, supporting hashes, world IDs, evidence phases and appropriate clocks are
required. Missing/unrequested probes stay unobserved and failed parent
world/shutdown outcomes stay visible. Real producer integration with plans 12
and 19 remains pending.

A bounded Windows pilot read the previously retained Java regional preview
`regional-preview-20261219/small-single-verified` and controlled comparison
`comparison-10-20261219/java-forward-verified`. Fresh `status --offline`
reported the supported/enabled Fabric Minecraft 1.21.11 profile. All five
queries returned `observed`, exit 0, without running Java or a game:

| Query | Seconds | Returned records |
| --- | --- | --- |
| Summary | 0.379 | 0 |
| Coarse point | 0.374 | 1 |
| Transect | 0.405 | 16 |
| Height-step ranks, limit 3 | 0.406 | 3 |
| Comparison bed-shift ranks | 0.313 | 1 |

The point requested **(-3967,-28319)** and returned sample
**(-3964,-28316)** with `exact: false` at spacing eight. Preview coverage was
**256/256** valid samples, with **480** eligible neighbour pairs and four
height-step regions. Its largest step was **9 block Y over 8 blocks**. The
comparison's one bed-shift component contained **256** pairs with peak score
**7**. The five products occupied **75,948 bytes** at the pilot clock. Exact
commands, hashes, values, timings and diagrams are retained locally under
`documentation/visualtest/evidence/plan11-analysis-20261220-111ed74e/`, including
`pilot.json`.

A final paged query against the real comparison returned two retained samples,
both with effective-bed delta **+7**, and a deterministic continuation token;
`comparison-page/finding.json` retains that result. The
[published JSON schema](../visualtest/schemas/inspection-v1.schema.json) passed
development-only `jsonschema.Draft202012Validator` checks against all six
retained pilot findings and five verification/parity fixture CLI responses,
including water placement, a fluid interval, parity, a sparse missing point and
a result summary. The **11** passing validations are recorded in
`schema-validation.json`; schema validation adds no runtime dependency.

The local viewer copies actual-sample point queries for PowerShell and POSIX
sh, including from comparison reports. Chrome 158 direct-file acceptance
passed **13 checks in 3.766 seconds**, with no remote requests; its receipt is
`plan11-analysis-20261220-111ed74e/browser-shells.json`. These Windows checks do
not establish Linux execution acceptance. Linux CI/runtime, real parity and
verification producer integration and terrain correctness remain unestablished.
The [worked agent example](../visualtest/agent-workflow.md#worked-example-saved-model-numbers-to-one-selected-follow-up)
moves from the measured summary to ranks, a coordinate and one explicitly
selected finer preview.
