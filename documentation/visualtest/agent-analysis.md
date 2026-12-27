# Offline queries for terrain agents

Use `inspect` to read saved preview numbers, aligned changes or retained probe
records. It needs Python 3.11+ and its standard library. It opens no Minecraft
client, server or world, invokes no Java worker and downloads no geographic
data. The [JSON response schema](schemas/inspection-v1.schema.json) describes
the version 1 result envelope and its sample and ranked-region records.

## Select a bounded query

Run commands from the repository root:

```console
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --at -1 0
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --transect -24 0 23 0 --fields terrainY,effectiveSolidTopY,mappedWaterSurfaceY
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --block-bounds -24 -16 24 16 --limit 100
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/delta-ab --rank water-loss --limit 10 --output documentation/visualtest/evidence/water-review
```

A directory must contain one supported entry point: `preview.json` for a
single or regional preview, or `comparison.json` for aligned changes. Their
schema versions, frozen plan, receipt references, hashes, numeric shapes and
validity policies are checked before values are exposed. The result readers
for `verification.json` include installed [cave geometry](cave-drainage.md)
and [paired aquifer](aquifer-behavior.md) observations, plus
[vegetation](vegetation.md), [structures](structures.md),
[timed fluids](fluid-updates.md) and [water placement](water-placement.md).
`parity.json` reads the installed [preview parity](preview-parity.md) producer
and preserves historical embedded fixture records. The
[verification runner](minecraft-verification.md) dispatches only explicitly
selected installed measurements.

With no selection, `inspect` returns a summary, available fields and ranks,
coverage and parent outcomes. It returns no sample records. `--at`,
`--transect` and `--block-bounds` are mutually exclusive. `--rank` can be
restricted by `--block-bounds`; it cannot accompany a point or transect.
Rectangles use half-open `[X0,X1) × [Z0,Z1)` bounds and are clipped to the
parent footprint. Empty intersections return empty records, including an
explicit outside-footprint reason for a point.

`--limit` defaults to 100 and accepts 1–1,000 returned records. Rank scans
accept at most **262,144 selected retained cells**; restrict a larger area with
`--block-bounds`. Transects also have a 262,144-cell traversal budget. A
rectangle is paged directly in row-major order, without visiting preceding
pages. Regional reads check the complete ownership and input inventories but
verify and decode numeric payloads only for selected cell owners. Comparison
gzip streams are checked in bounded chunks. Paged sample queries retain only
their returned cell positions; full-window readers have a 128 MiB total cache
budget. Large sparse rectangles can therefore return a small page without
allocating the global plane or their containing rectangle.

Stdout contains exactly one JSON object, including for an invalid query.
Operational messages go to stderr, at both `--output-level normal` and `debug`.
No installed operation executes a returned suggestion.

## Coordinates, fields and missing observations

Coordinates are integer block positions, X east and Z south. The shared global
grid uses the clamped cell-centre rule, including negative coordinates and
clipped edge cells. A point between retained samples returns its containing
`cell.blockBounds`, the actual `sampled` X/Z and `exact: false`. It never labels
a nearby sample as an exact observation. For X bounds `[-5,5)` at spacing four,
the retained X positions are **−3, 1 and 4**; a requested X of −4 belongs to the
first cell and was not sampled exactly.

Transects visit each intersected cell once in line order. Endpoint cells are
retained; a cell touched only at an intermediate corner is excluded. Missing
tiles remain records with missing values rather than being bridged or skipped.
Rectangle records follow Z, then X. Spacing is returned as `blocksPerPixel`;
even complete coverage at spacing above one describes samples, not every block.

| Field | Preview value and units |
| --- | --- |
| `terrainY` | Refined production terrain height, `block-y` |
| `effectiveSolidTopY` | Effective mapped bed height, `block-y` |
| `inlandWaterY`, `mappedWaterSurfaceY` | Applicable mapped candidate heads, `block-y` |
| `oceanMask`, `inlandWaterInterior` | Accepted classifications, integer 0/1 with `boolean` units |
| `waterBodyKind` | Decoded `NONE`, `LAKE` or `RIVER`, `enum` |
| `waterDataComplete`, `inlandWaterEnabled` | Snapshot support and enabled state, integer 0/1 with `boolean` units |
| `sourceWaterDataAvailable`, `sourceWaterPixelKnown` | Retained source-support flags, when available, `boolean` |
| `biomeId` | Decoded surface-source namespaced registry ID, `registry-id` |

Comparison fields keep the producer's field names. Numeric heights contain
signed **after − before** deltas with `block-y-delta` units. Categorical fields
decode directional strings, such as `wet → dry` in `waterPresence`,
`ocean → land` in `oceanMask` or two namespaced IDs in `biomeId`; their returned
units are `transition`. `coverage` and `sourceSupport` retain the comparison's
directional support classifications. Read `availableFields` and `units` rather
than treating a delta as an absolute elevation.

`--fields` selects unique comma-separated names. Unknown names are invalid.
A known field absent from the bundle remains present with null value,
`validity: unavailable` and a reason. Per-field validity separates `valid`,
`unobserved`, `inapplicable` and `unavailable`. Inapplicable water is an observed
dry or otherwise inapplicable model value, not missing coverage. A valid model
value can still have degraded source support; retain its support fields and
parent outcomes when interpreting it.

The envelope carries `parent.id`, `parent.kind`, the parent entry-point path and
`parent.indexSha256`, along with `inputHashes`, `parentOutcomes`, `coverage` and
`phase`. It preserves seeds as decimal strings and coordinates as JSON integers.
Summary phase identifies preview, comparison, verification or parity. An
observed verification/parity point preserves its supporting record's precise
phase, for example `post-full-end-of-tick` or
`post-generation-production-replay`; read its clock alongside that phase.
Consumers must preserve integer precision, including values above 2^53. Every
sample record has its cell, sampled coordinate, fields, validity, missing
reasons, observation status and evidence links. Point responses also expose
that record's fields at the top level for convenience. A sparse verification
gap has `sampled: null` and no exact observation.

This excerpt from the retained Java pilot separates the requested position
from its coarse sample and keeps an inapplicable water candidate explicit:

```json
{
  "kind": "point",
  "requested": {"x": -3967, "z": -28319},
  "sampled": {"x": -3964, "z": -28316},
  "blocksPerPixel": 8,
  "exact": false,
  "fields": {"terrainY": 63, "effectiveSolidTopY": 63, "mappedWaterSurfaceY": null},
  "units": {"terrainY": "block-y", "effectiveSolidTopY": "block-y", "mappedWaterSurfaceY": "block-y"},
  "validity": {"terrainY": "valid", "effectiveSolidTopY": "valid", "mappedWaterSurfaceY": "inapplicable"},
  "phase": "preview",
  "status": "observed"
}
```

## Rank investigation leads

| Input | Rank | Selection and score |
| --- | --- | --- |
| Preview | `height-step` | Adjacent effective-bed samples differ by at least four block Y; score is the largest observed step |
| Preview | `water-plateau` | At least two connected applicable mapped heads have exactly equal elevation; score is sample count |
| Preview | `ocean-boundary` | Observed neighbouring ocean classifications differ; score is the connected candidate sample count |
| Comparison | `bed-shift` | Nonzero effective-bed deltas; score is the maximum absolute block Y delta |
| Comparison | `ocean-flip` | Directional ocean classification changes; score is sample count |
| Comparison | `water-gain`, `water-loss` | Respectively `dry → wet` and `wet → dry` eligible mapped-water changes; score is sample count |
| Comparison | `biome-transition` | Changed decoded surface biome IDs; score is sample count |

Ranked cells join by four-neighbour connectivity across tile seams. Missing or
inapplicable samples split regions. Equal-head plateaus and directional
transitions join only matching groups. Region order is descending score, then
representative Z, representative X and stable ID. Rank height scores use the
literal unit **`block Y`**, while count scores use `samples`; expectation units
must match the returned metric exactly.

Each lead includes `rank`, `score`, `units`, `sampleCount`, `sampled`,
`blockBounds`, `blocksPerPixel`, evidence and either `denominatorPairs` or
`denominatorSamples`. `queryCoverage` records planned, scanned and eligible
samples, missing support, eligible neighbour pairs and the scan cap. Adjacent
height observations include their actual sample distance. These select
questions to investigate; they do not establish a physical cliff, drained lake,
placed-fluid change or geographic error.

`suggestedFollowup` includes a representative sample, a clipped rectangle of at
most 33 × 33 blocks, and an argument list that reproduces the point query. For
coarse inputs, `nextStep: finer-sampling-first` requests spacing one first.
At spacing one it includes suggested verification arguments, marked
`integrationStatus: pending-plan-12`. This retained status label predates the
runner foundation; cave follow-ups are available explicitly through `--caves`.
Water leads can include `--water-placement` for the installed
[mapped-band/block observation](water-placement.md). Suggestions do not
authorize or launch a game; the user or agent must explicitly invoke the
verification runner with the selected bounds and probes.

## Continue a result and retain evidence

When a page has more records, `continuation` contains an opaque token pinned to
the parent index digest and the query selection, field list, limit and probe.
Repeat the same query with `--continuation TOKEN`. Changed query arguments or a
regional index updated by resume are rejected; start a new query against the
new index. Rankings are recomputed deterministically over the same bounded
selection, then paged. Duplicate scores do not duplicate or omit locations.

Optional `--output DIR` requires a new directory separate from the parent. It
retains `query.json` with the exact invocation and resolved selection,
`finding.json`, readable `finding.md` and a north-up `coordinates.svg`. The SVG
links its selected cells or regions to the finding; it is a coordinate diagram,
not a Minecraft image. Prior evidence and parent records remain unchanged.
The Markdown report includes returned values, parent outcomes and declared
checks. New local viewers can copy point-query commands for PowerShell and
POSIX sh using the selected retained coordinate. Copying is passive and does
not execute a command.

## Declare a supported check

Without expectations, status is `observed`; it is not a terrain correctness
decision. A supplied version 1 expectation document follows the shared
[diagnostics outcome policy](diagnostics.md#declare-a-falsifiable-check).
`availableMetrics` lists the exact allowlist for this query. Each metric records
its `value`, `units`, `supportSamples`, `minimumSamples` and, when relevant,
`supported: false`. Null or unsupported measurements cannot pass a check.

For points, transects and rectangles, `query.metricScope` is `returned-page`:
`query.returnedSamples`, `query.validSamples` and numeric
`field.NAME.minimum`/`maximum` describe only this returned page. An observed
record can still contain an inapplicable field; field metrics count their own
valid numeric values. Summary metrics use retained parent coverage. For ranks,
scope is `selected-rank-population`: `rank.regionCount`, `rank.selectedSamples`,
`rank.maximumScore` and `rank.eligibleSamples` describe the complete selected
rank population before output pagination. Rank support uses eligible neighbour
pairs for pair-based ranks, otherwise eligible retained samples.

Checks require a unique lowercase/hyphen ID, allowlisted metric, inclusive
finite `min` and/or `max`, and a nonblank explanation. Optional `units` must
match exactly. Optional `minSamples` is an integer from 1 to 16,777,216 and
defaults to one. Empty populations cannot satisfy a zero-defect check. An
uncontrolled descriptive comparison keeps observed changes visible but marks
its check metrics unsupported; a conclusion needs a controlled comparison.

For a particular returned page that must contain at least ten observed records:

```json
{
  "schemaVersion": 1,
  "description": "This selected page must contain ten observed retained samples.",
  "checks": [
    {
      "id": "enough-observations",
      "metric": "query.validSamples",
      "units": "samples",
      "minSamples": 10,
      "min": 10,
      "explanation": "The selected page needs enough observations for this review."
    }
  ]
}
```

```console
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --block-bounds -24 -16 24 16 --expectations documentation/visualtest/evidence/page-check.json --require-conclusion
```

| Exit | Meaning |
| --- | --- |
| 0 | Observation returned; with `--require-conclusion`, all checks passed |
| 1 | Invalid input, unsupported version, corrupt receipt or execution/publication error |
| 2 | A conclusion was required but there are no checks or support is insufficient |
| 3 | A conclusion was required and at least one declared check failed |

The finding retains `expectationEvaluation`; its statuses are `not_requested`,
`passed`, `incomplete` or `failed`. Parent producer outcomes stay visible even
when a later observation or check succeeds. A failed parent is never rewritten
as successful.

## Scientific result producers

`inspect BUNDLE --probe ID --at X Z` reads only a matching retained verification
probe. Missing, unrequested or unselected probes are explicit and never start
work. Fixture readers preserve world IDs, producer outcomes, evidence paths,
record type and evidence phase. A `cave-path`, `structure-start`,
`water-placement`, `aquifer-observation` or `vegetation-observation` carries its
tick and game time. A `fluid-interval` requires increasing start/end ticks and
both game times. Parity retains `model-parity` observations with separate
placement details; historical `placement-difference` records remain readable.
Its explicitly unknown diagnostic clocks remain null. These records do not substitute
for one another. The verification runner's synthetic lifecycle evidence does
not establish those scientific records. Plans 13–18 provide the installed
measurement producers; read each plan's verification status for measured
generated-world cases and environment limits. The
[parity producer](preview-parity.md) compares existing closed diagnostics and
never dispatches a verification run. Fixture coverage is separate from scientific
runtime acceptance.
