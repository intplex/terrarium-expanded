# Shared contract for the expansion

**Status** — The single-tile numeric preview is implemented by plan 03. Plan 04 adds surface biome IDs, their map and offline `render`. Plan 05 adds height, slope, hillshade and default topography with a static report. Plan 06 adds ocean classification, water types, mapped heads and ocean bathymetry with uncertainty overlays. Plan 07 adds [source quality](../visualtest/source-quality.md) and bounded production replay. Plan 08 adds [bounded regional planning and resume](../visualtest/regional-previews.md), shared Java batches and partial regional rendering. Plan 09 adds the [offline map viewer](../visualtest/map-viewer.md) with bounded local assets and shared coordinate inspection. Plan 10 adds [retained comparisons](../visualtest/comparisons.md); plan 11 adds [offline agent queries](../visualtest/agent-analysis.md) with a [versioned response schema](../visualtest/schemas/inspection-v1.schema.json). Plan 12 installs the [Minecraft verification runner foundation](../visualtest/minecraft-verification.md) with synthetic lifecycle observers; plan 13 adds bounded cave geometry records and plan 14 adds [paired aquifer observations](../visualtest/aquifer-behavior.md); plan 15 adds [placed vegetation](../visualtest/vegetation.md) and plan 16 adds [actual structure starts](../visualtest/structures.md). Plan 17 adds [timed fluid observations](../visualtest/fluid-updates.md), and plan 18 adds [water placement observations](../visualtest/water-placement.md). Plan 19 implements [offline exact preview parity](../visualtest/preview-parity.md), with controlled-input checks and independent placement observations; historical fixture adapters remain readable. Other operations below remain proposals until their feature plans ship. The [operator guide](../visualtest/java-preview.md), [relief guide](../visualtest/relief-maps.md) and [water guide](../visualtest/water-maps.md) describe the current format and limits. These conventions let independent producers and readers interoperate. Preserve historical evidence formats.

## Command boundaries

All examples extend [the existing CLI](../../scripts/visualtest/cli.py). Expose a feature once its implementation is available. Reject unsupported combinations before expensive work.

| Operation | Input and result | May create a world? |
| --- | --- | --- |
| `preview --scenario ID-OR-PATH --output DIR` | One scenario or an explicit area, numeric samples and requested maps | Never |
| `preview --resume DIR --max-tiles N` | Continue a frozen regional plan | Never |
| `render PREVIEW --output DIR` | Redraw from stored numbers and create a local report | Never |
| `compare BEFORE AFTER --output DIR` | Compare two preview bundles | Never |
| `inspect BUNDLE` | Query a preview, comparison, parity report or verification and emit JSON | Never |
| `parity PREVIEW --run RUN --output DIR` | Compare with a closed diagnostic bundle | Never |
| `verify PREVIEW --block-bounds X0 Z0 X1 Z1 --output DIR FLAGS` | Installed cave geometry, paired aquifer, vegetation, structures, timed fluid and water placement probes | Only with implemented, explicit probes |
| Existing `run` and `survey` | Real world evidence with backend selection in 01 | Execution only |

Keep seed as a signed decimal string. Require a new output directory for each independent product. Local examples use `documentation/visualtest/evidence/`. Derived reports record immutable parent IDs and hashes. Keep logs on stderr for JSON operations. Use argument lists and portable paths.

## Coordinates and sampling

- Use the production [Earth projection](../../common/src/main/java/com/github/intplex/earth/EarthProjection.java) and test [survey conversions](../../scripts/visualtest/lib/survey_plan.py) against it. Geographic bounds are west, south, east, north in degrees. Record requested, projected and chunk-aligned working bounds separately. Score only the projected rectangle. Use half-open block bounds, floor division at negative coordinates, X east and Z south. North is up.
- Earth zoom 8–12 sets world scale. `--blocks-per-pixel S` selects **retained sample spacing** from 1, 2, 4, 8, 16, 32 or 64. Default to 1 for a single scene. Anchor the grid once to the projected minimum, including across tile seams.
- Match the [survey centre rule](../../scripts/visualtest/lib/survey_png.py). For output column `u` use `x = min(maxXExclusive - 1, minX + u*S + floor(S/2))`. Apply the same rule to Z and row `v`. Width and height use ceiling division. For X in `[-5,5)` with S=4 the samples are −3, 1 and 4. A clipped edge sample has a shorter neighbour distance.
- Retain actual coordinates or enough metadata to recover them exactly. At S>1 gaps can hide narrow features. Label measurements in **samples**. Full output coverage at coarse spacing does not imply every block was observed. Extra renderer neighbours never enter scored counts. Never interpolate missing coverage.

## Preview bundle v1

```text
plan.json                         immutable request, grid, tile IDs and policies
inputs/                           scenario, resolved preset, resource inventory
preview.json                      atomically published index of verified receipts
tiles/<id>/<attempt>/tile.json    bounds, grid offsets, fields, hashes, statistics
tiles/<id>/<attempt>/*.bin.gz     lossless numeric planes and validity masks
images/                           derived north-up PNGs and legends
report.html                       local view when a renderer is installed
```

Use this layout even for one tile. Every JSON entry point carries `schemaVersion`, `kind` and a stable ID. Validate paths under the bundle root, lengths, hashes, enums, finite ranges and required fields. Keep published attempts immutable. Write temporary files before atomic publication. Resume may replace the index and derived overview atomically. Pin downstream analyses to the index digest and referenced immutable receipts.

Plan 08 retains that single-tile format within each immutable regional attempt.
Its root `plan.json` has kind `preview-regional-plan`; `preview.json` has kind
`preview-regional`, a matching plan reference and `tiles` records containing
`id`, `request` and `workerResult` references. Attempt-local references resolve
under `tiles/<id>/attempt-<id>/`, with the original worker's numeric files under
that attempt's `tiles/0000/attempt-1/`. Batch requests/results live under
`batches/<id>/`; derived overviews live under immutable
`renders/<id>/images/` generations selected by the published index.

New regional plans declare `derivedOverviewRetention: current-only-v1`. After
publishing a successful replacement index/report, the producer may release only
the previous published render generation with a matching plan owner marker.
Numeric attempts remain immutable; foreign/orphaned/failed renders are preserved.
Plans without this policy retain earlier render generations. Offline `render`
creates a separate retained visual product; analyses requiring an old image must
retain that product rather than relying on a replaced producer overview.

Regional `globalGrid` records scored `blockBounds`, width, height and spacing.
Each tile's `sampleWindow` records `minColumn`, `maxColumnExclusive`, `minRow`
and `maxRowExclusive`; tile-grid anchors refer to the global minimum. Boundary
owners are physically clipped and may have fewer samples than a locally restarted
grid. Consumers recover sample positions from global indexes and clamp against
the global maximum. Empty owners are omitted, and every planned sample has
exactly one owner. `alignedBlockBounds` records outward chunk working bounds
separately from scored requested bounds.

Coverage records planned/complete/failed/interrupted tiles and planned/completed/
valid/missing samples. Index `status: partial` is valid for a successful bounded
batch. Observed source versions, effective settings and runtime/resource identities
must remain compatible; missing source identity supplies no equality proof. Resume
uses an exclusive local owner lock and never rewrites a completed numeric attempt.

New plans freeze `renderOptions` with `mapDetails: none|json|html|all` and boolean
`uncertaintyOverlay`. New public previews/renders default to `none` and enabled
overlays. An absent `renderOptions` in a historical regional plan means
`mapDetails: all`, `uncertaintyOverlay: true`; resume must preserve that policy.
Map options change derived presentation only, keeping the retained numeric planes
and sample ownership unchanged. Resume rejects new map settings; offline `render`
can select another policy in a new output directory.

Record exact scenario bytes, effective settings, requested and effective biome integration, seed, dimension limits, sea level, structure option, pack order and hashes, runtime versions, production code identity including local changes, input tile identities, sampling policy, layers, clocks and component outcomes. Mark unavailable identities explicitly. A Git branch or URL alone cannot establish matching inputs.

Use one gzip stream per plane with row-major order `v*width+u`, little-endian signed 32-bit block heights, unsigned 8-bit masks and enum codes, unsigned 32-bit dictionary indexes for namespaced biome IDs. Store shape, primitive type, units, dictionary, compressed SHA-256 and exact decoded length in the tile receipt. Bound decompression by validated dimensions. Use a byte validity plane per nullable field, shared when identical. Code 1 means valid, 0 unobserved, 2 observed but inapplicable. Ignore payload bytes for codes 0 and 2. Retain reasons for degraded input.

| Stored field | Meaning |
| --- | --- |
| `terrainY`, `effectiveSolidTopY` | Refined terrain and effective mapped bed in block Y |
| `oceanMask`, `inlandWaterInterior` | Accepted classification and interior eligibility |
| `waterBodyKind` | Stable names NONE, LAKE, RIVER with an explicit code table |
| `inlandWaterY`, `mappedWaterSurfaceY` | Applicable inland head and combined surface candidate |
| `waterDataComplete` | Production snapshot's required water inputs were available, with disabled distinguished |
| `biomeId` | Optional surface-source registry ID at the documented quart coordinate |

Plan 04 writes `biomeId` as `uint32` with `units: registry-id-index`, a sorted
per-tile `dictionary` of fully qualified names and `validity: biomeIdValid`.
Readers accept other dictionary orderings and compare decoded IDs. A biome tile
requires the versioned `biomeSampling` surface-only policy, floor-divided quart
coordinates, quart Y zero and no underground delegate. Registry and resolved
mapping digests are retained under `input-inventory.json.surfaceBiomes` alongside
the mapping CSV and temperature resource identities. Missing resources fail the
component with affected bounds or sample coordinates; no replacement biome is invented.

Distinguish missing inputs, observed dry columns, disabled features and out-of-range coordinates. A fallback may have a valid model value and degraded source support simultaneously. Retain both facts. Keep source metres, mapped block Y, placed blocks and elapsed observations distinct.

## Layers and results

Plan 19 publishes `preview-parity` v1 through `parity PREVIEW --run CLOSED-RUN
--output NEW-DIR`. Every retained parent-grid coordinate inside the scored
intersection is required; coarse spacing and regional pending tiles retain
their original ownership and gaps. Diagnostic arrays are streamed through a
bounded disk-backed join. `parity.json` separates exact model fields, source
identity, placement observations and their clocks. Hashed gzip JSONL observations
and mismatch records retain both values and applicability for offline inspection.
An unsupported historical policy keeps raw discrepancies without granting verified
equality. Exit 0 requires controlled nonempty complete exact support; invalid
inputs return 1, incomplete or uncontrolled results return 2, and complete
controlled mismatches return 3. Placement differences do not change model parity.
No parity or inspection operation invokes a producer or opens a saved world.

The installed layer set is `topography,height,hillshade,slope,water,water-height,coastline,bathymetry,biomes,quality`; `--layers all` selects all ten. Omitting layers selects `topography`; `preview --layers none` retains base numeric planes without maps. Always retain base planes. Unavailable names fail before sampling. Quality uses recorded evidence from 07. Even `all` excludes Minecraft probes, screenshots and extra provenance replays. Rendering a missing plane explains the missing requirement without launching a producer: offline `all` requires retained biome planes. `render` handles a verified single-tile or regional preview, publishes `render.json` with its parent ID/index digest, and preserves the parent numeric bundle.

Selected layers always retain their aligned PNG and compact JSON metadata with
bounds, grid, legends/conventions and coverage. `--map-details none` omits map
coordinate/value/validity arrays and standalone inspector HTML. `json` writes
full map JSON without inspector HTML; `html` embeds full values in the inspector
and retains a compact JSON sidecar; `all` writes both full products. A legend's
`data` references its JSON metadata, and `report` is present only when an inspector
was generated. Compact grid anchors, spacing, bounds and the clamped cell-centre
rule recover the coordinates without storing repeated X/Z lists. Dense detailed
products can be large even when most planned samples are unobserved.

Plan 09's common `report.html` viewer is independent of `mapDetails`: it retains
bounded local sample scripts and raster pyramid tiles instead of duplicating full
per-layer inspector arrays. Numeric chunks contain at most 128 by 128 samples;
raster tiles contain at most 256 by 256 pixels. Its local manifest records the
verified global grid, sample windows, layer legends and coverage. Browser caches
are bounded to eight numeric chunks and 64 raster tiles. Script dictionaries and
embedded metadata are encoded safely, labels and links are escaped, and loading
works directly under `file://` without remote requests. The report also retains
a static overview and plain native PNG/JSON/legend links.

The viewer preserves centre, zoom and pinned global cell when changing layers.
Cursor block coordinates and the actual clamped retained-sample position are
separate; geographic coordinates require verified Earth zoom and in-Earth bounds.
Missing, inapplicable and pending values stay distinct from dry land or ocean.
Linked panes share one verified grid and each layer's existing numeric scale.
Plan 10 adds [verified cross-bundle comparisons](../visualtest/comparisons.md)
with signed deltas, transitions and changed regions on one compatible grid.
Plan 11 supplies copyable PowerShell and POSIX sh point-query commands against
the retained preview or comparison. Commands use actual sampled coordinates and
never execute during report interaction. Evidence links preserve the source inventory's conservative batch
scope, and interaction never launches a producer or game.

Regional indexes may record `observedSampleWindow: [column,row,width,height]`
enclosing completed tile windows. The report initially fits this extent and can
toggle the entire planned grid; PNGs retain full dimensions and holes. Fitting
the display does not expand observed coverage.

Relief consumes the verified effective settings attached to `VerifiedTile.settings`
and the stored `effectiveSolidTopY`, `terrainY` and mapped-water planes.
Full detail output carries explicit X/Z coordinates, unmodified ground and
pre-bed heights, optional derivatives/slope/illumination, stored and displayed
water heads/depths, exact versioned stops, conventions and coverage. Raw PNGs
retain sample alignment; report annotations live outside them. Missing relief
does not remove a valid topography base colour. The shared raster supports
aligned adjoining tiles, recalculating one-sample seam neighbours as coverage
changes; public regional production/resume is implemented by plan 08. Full bounds are
required when absent outer tiles must remain gaps.

Water maps consume those same verified settings and retained water planes.
Their full detail output preserves the accepted masks, inland head, combined candidate,
eligible surfaces, ocean-only depth, production kind codes, validity and source
support. Enabled separate aligned `NAME-uncertainty.png` overlays mark uncertain
observed samples and leave pending tiles transparent. The report displays them
with a toggle; `--uncertainty-overlay off` omits their files while counts and
uncertainty conventions remain explicit. Coast outlines use observed neighbouring masks across tile seams;
they never enclose the map frame or absent coverage. Bathymetry uses the
independent eligible ocean surface even when the combined candidate is higher.
Counts distinguish supported and model water types, applicable values,
unobserved support, disabled inland water and rejected candidates. See the
[water guide](../visualtest/water-maps.md) for exact legends and meanings.

Plan 07 adds a `sourceQuality` receipt reference to each new tile and input
inventory. Its `preview-source-quality` record references generation and optional
replay `preview-source-inventory` wrappers containing `source-input-inventory`.
Scope is `conservative-batch`; keys contain dataset, credential-free provider,
source zoom (`-1` for resources), and tile/resource. All observed byte versions,
missing outcomes and cache origins remain explicit. Code and source hashes stay
separate. `stableBatchIdentity` describes observed batch identities only;
`perTileEqualitySupported` and `reconstructsBytes` are false.

Optional `sourceProvenance` freezes `provenanceSampling` in the request and plan:
`retained-grid-stride-v1`, at most 4,096 parent-grid points with indexes and X/Z.
The separate `preview-source-provenance` has phase `preview-replay` and algorithm
stage `pre-snapshot-refinement`; every point retains a production trace or error.
Generation/replay clocks and consumed inventories remain separate. A failed
replay supplies no original-generation decision claim. Quality coverage comes
from original base validity and snapshot support, while its optional recovery
overlay uses only successful observed decisions. Historical bundles remain
readable without these records. See [source quality](../visualtest/source-quality.md).

Use `not-requested`, `complete`, `partial` and `failed` for new production components. Keep declared checks separate, following [existing diagnostics](../visualtest/diagnostics.md). A successful bounded batch can have pending tiles. Report planned, attempted, complete, failed, valid and missing counts with denominators. Reject incompatible or corrupt inputs and propagate failed jobs. Checks with missing support cannot pass. None of these features implicitly establishes geographic truth.

Plan 18's [water placement](../visualtest/water-placement.md) joins one primary
`server-post-tick-after-full-v1` block observation with full-resolution
production references in their separately recorded phase. Original preview
values join only at actual retained sample coordinates. Candidate water cells
use the shared policy's dimension-clipped half-open band; plain water,
waterlogging, ice, other fluids, absent observations and unsupported candidates
keep separate counts. Water below the band is observable context rather than
an automatic defect. Source, profile, generation-version and reference-policy
uncertainty prevents resolved attribution without discarding actual blocks.

Its `probes/water-placement/result.json` links lossless rows, explicit candidate
and matched-preview denominators, bounded discrepancies/transects, a categorical
agreement map and an actual-minus-mapped water-top map with applicable pairs
only. Selecting the flag alone adds no control world or timed second snapshot.
Follow-up probe links are suggestions and never dispatch missing evidence.
The partition of observed candidate cells keeps plain water, waterlogging,
embedded water, ice, other fluids and dry cells separate. Candidate gaps remain
unobserved; `absentPlainWaterCells` includes all observed non-plain substitutes,
while `absentCells` counts only the dry category. The unavailable independent
generation-version identifier remains explicit and prevents resolved
attribution even when the other recorded comparisons match.

## Comparison bundle v1

`compare BEFORE AFTER --output DIR` verifies both retained preview indexes and
their immutable receipt trees offline. Parent IDs, index digests and tile
references are pinned in `comparison.json` (`kind: preview-comparison`). Complete
single-tile and complete/partial regional previews are accepted. Bounds,
projection, zoom, global origin, spacing, sample rule, units and field sampling
policies must match; tile partitions may differ. Optional fields enter a
comparison only where both parents retain them. No producer or geographic fetch
is invoked, and neither parent is modified.

The classification is `controlled` when recorded identities match except exact
declared edits, `descriptive` when aligned changes have unresolved attribution,
and `incompatible` when grids or policies block aligned deltas. Repeated
`--allow-change code` or exact `preset.*` paths declare intended changes.
Settings paths are relative to the resolved Earth biome source. Changed code
does not permit changed seed, runtime, packs, resources or consumed geographic
bytes. Presentation changes are reported separately. Different read sets remain
descriptive until frozen-source proof covering their union is retained; current
inventories do not provide that proof. `--require-controlled` returns 2 for an
uncontrolled request. Incompatible inputs also return 2, invalid input/execution
returns 1, and successful controlled/descriptive products return 0. Rejected
comparisons preserve a JSON explanation without aligned products.

Numeric deltas are `after - before`. Terrain and effective bed are independent
fields; head deltas require applicable mapped water in both parents. Missing or
inapplicable samples do not enter numeric denominators. Water presence, ocean
mask, water kind, decoded biome IDs, coverage and support have directional
transition tables. Counts include unchanged pairs and explicit exclusions.
Summaries retain signed means, mean absolute changes, nearest-rank absolute
percentiles, extrema and global coordinates.

`planes.json` references bounded lossless gzip planes with little-endian signed
int64 deltas (avoiding int32 subtraction overflow), uint32 transition indexes
and uint8 validity codes. Shape, decoded byte length, SHA-256, units and category
dictionaries are retained. `transitions/*.csv` contains directional counts,
referenced by `comparison.json`; `regions.json`
contains four-connected changed samples grouped across tile seams. Region IDs
derive from field and ordered global row spans, preserving identity on reversal.
Regions record half-open cell bounding boxes, count, peak, representative and
exact row spans, ranked by count descending, absolute numeric peak descending,
then representative row/column ascending. Symmetric signed PNGs, categorical
change overlays and a bounded local report/viewer expose the same values.
`reviewLocations` links the largest stored-field components to hashed parent
planes with local row and column offsets. Build attribution uses recorded source
bytes and runtime versions, without attesting compiled artifacts or transitive
dependency bytes. Missing pinned startup configuration leaves historical
regional attempts descriptive.
These are mapped surface-model comparisons, not placed Minecraft observations.
