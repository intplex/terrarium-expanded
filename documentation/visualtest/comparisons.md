# Before-and-after preview comparisons

Use `compare` to locate changes between two retained Java previews without Java,
Minecraft, geographic downloads or writes to either parent. It accepts complete
single-scene previews and complete or partial regional previews. Different tile
partitions are supported when they share the same retained global grid.

```console
python scripts/visualtest/cli.py compare documentation/visualtest/evidence/preview-a documentation/visualtest/evidence/preview-b --allow-change code --output documentation/visualtest/evidence/delta-ab
python scripts/visualtest/cli.py compare documentation/visualtest/evidence/preview-a documentation/visualtest/evidence/preview-b --allow-change preset.terrain_fixes --require-controlled --output documentation/visualtest/evidence/delta-fixes
```

Generate the parents independently from the intended builds and frozen inputs.
The comparison command never changes branches, reruns a producer or refreshes a
source cache. Require a new output directory outside both parent bundles. Keep
the parents beside the derived comparison when retaining evidence; parent IDs,
index SHA-256 hashes and tile references are recorded in `comparison.json`.

## Input attribution and exit codes

The command verifies parent receipts, compressed numeric hashes, decoded lengths,
validity masks and dictionary indexes before measuring changes. Projection,
Earth zoom, bounds, origin, spacing, sample rule, row order and field units and
sampling policies must match. Images are never resized to create alignment.
Missing optional biome fields are reported and do not prevent shared fields
from being compared.

| Classification | Meaning | Exit code |
| --- | --- | --- |
| `controlled` | Recorded inputs match except exact declared changes | 0 |
| `descriptive` | Grids align, but unknown or different inputs prevent attribution | 0, or 2 with `--require-controlled` |
| `incompatible` | Spatial grids or field policies block aligned measurements | 2 |
| Failed input verification or execution | The result cannot be used | 1 |

An incompatible or strict-rejected comparison retains a machine-readable
explanation in `comparison.json` and produces no aligned delta planes. A
successful comparison can contain many changes; this command evaluates no
terrain expectations and approves no baseline.

Inputs default to equality. Repeat `--allow-change` for each intended change.
`code` permits differing recorded code identity. Exact paths beginning with
`preset.`, such as `preset.terrain_fixes` or `preset.inland_water.enabled`, refer
to settings in the resolved Earth biome source. Broad path prefixes and unknown
paths are rejected. Declaring a code change does not permit seed, resource,
pack or geographic byte changes. Each mismatch records its path, both values,
allowance and reason. Presentation differences are listed separately.

Control requires available production code, runtime, effective settings, retained
pack/resource identities and generation-time source inventories. Actual consumed
terrain, water, coastline, biome and OSM inputs participate in that comparison;
provider URLs alone establish no byte identity. Unstable or missing source
records remain unresolved. Different generation read sets currently remain
descriptive: the preview format does not retain frozen-source proof covering
their union. A later cache or optional source replay cannot supply that proof.
Matching source inventories establish observed conservative batch equality,
without proving geographic accuracy or reconstructing source bytes.
Build receipts identify recorded source bytes and runtime versions; compiled
artifacts and transitive dependency bytes are not attested. Historical regional
attempts without pinned startup configuration remain descriptive.

## Measurements and retained products

Both inputs are read in global row spans. Signed numeric changes are **after
minus before**, in block Y, for `terrainY` and `effectiveSolidTopY`. Applicable
mapped and inland water heads are compared separately using the existing
production mapped-water eligibility policy. A dry-to-wet sample counts as new
water; it does not enter the head-delta denominator. Lost water and directional
ocean-mask flips have separate counts.

Water kinds retain `NONE`, `LAKE` and `RIVER`; biome transitions compare decoded
registry IDs, independently of dictionary order and palette. Coverage transitions
and source-support transitions are separate fields. A recovered missing sample
is a coverage change. Valid model values with degraded support remain measurable
and their support state remains visible. Missing and inapplicable samples never
become zero-valued terrain or dry land.

Every field records planned samples, valid pairs, changed/unchanged pairs,
excluded samples and change fraction. Numeric summaries include signed mean,
mean absolute change, nearest-rank absolute percentiles (50, 90, 95 and 99),
signed extrema and their coordinates. Unchanged valid pairs enter these
denominators. Counts measure retained samples; spacing above one can miss narrow
features and does not certify every block in the bounds.

| File | Content |
| --- | --- |
| `comparison.json` | Classification, attribution, parents, grid, measurements, regions and product references |
| `planes.json` and `planes/*.bin.gz` | Hashed row-major lossless signed int64 deltas, uint32 transition indexes and uint8 validity masks |
| `transitions/*.csv` | Directional category transition counts, referenced by `comparison.json` |
| `regions.json` | Stable ranked four-connected changed components and exact global row spans |
| `images/` | Signed symmetric diverging PNGs, transition maps, change overlays and legends |
| `report.html` and local viewer assets | Offline layer switching, coordinate inspection, linked panes and static evidence links |

Numeric PNG scales are symmetric about zero and record their actual extrema in
the legend. Transition-only overlays leave unchanged and unmatched samples
transparent. The report uses the bounded [local map viewer](map-viewer.md), with
exact delta/transition labels and a static fallback. Both panes share this
comparison's grid and layer scales. It does not synchronize unrelated grids or
launch Minecraft.

Each changed region has a stable ID derived from its field and ordered global
row spans, a half-open retained-cell bounding box, sample count, peak and
representative coordinate. Four-neighbour adjacency crosses tile seams. Ranking
uses sample count descending, absolute numeric peak descending, then the first
row and column ascending. Reversing parents preserves the component IDs while
reversing signs and transition directions. Regions group changed retained
samples; their bounding boxes are not measurements of continuous block coverage.

To review a lead, find its global `rowSpans` in `regions.json` or
`comparison.json`, then use the recorded grid and parent tile sample windows to
locate the original numeric rows. `reviewLocations` records the largest stored
field component's original plane hashes and local row/column offsets. The report
links those compressed parent planes and both original preview indexes.
Keep mapped surface decisions separate from actual generated blocks, structures,
carvers, decoration and elapsed fluid observations, which require Minecraft
verification. Machine query commands remain part of plan 11.

## Automated verification

```console
python -m unittest discover -s scripts/visualtest/tests -p test_preview_compare.py -v
python -m unittest discover -s scripts/visualtest/tests -p test_preview_identity.py -v
python -m unittest discover -s scripts/visualtest/tests -p test_comparison_report.py -v
python -m unittest discover -s scripts/visualtest/tests -p test_comparison_math.py -v
```

The [integration fixture](../../scripts/visualtest/tests/test_preview_compare.py)
retains four paired height changes of −2, 0, +1 and +5, plus a missing fifth
sample, wet/dry and ocean transitions, reordered biome dictionaries and real
regional repartitioning across seams. The identity and product tests separately
exercise strict attribution and lossless map/report outputs. Runtime acceptance
and measured evidence are recorded in
[plan 10's verification status](../visualtest-expansion/10-before-after.md).
