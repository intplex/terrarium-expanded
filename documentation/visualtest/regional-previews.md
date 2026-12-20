# Regional terrain previews

Plan one geographic sampling grid, then execute a bounded batch without a Minecraft
client, dedicated server or world. The Java worker calls production terrain
sampling and keeps one Earth profile and its production caches for the whole batch.
Each completed tile retains independently verified numeric evidence.

```console
python scripts/visualtest/cli.py preview --preset canadian-arctic --zoom 8 --blocks-per-pixel 8 --layers topography,water,biomes --plan-only --output documentation/visualtest/evidence/arctic-preview
python scripts/visualtest/cli.py preview --resume documentation/visualtest/evidence/arctic-preview --max-tiles 1
```

Planning is offline and creates no geographic tile cache. Inspect its workload
before executing: projected block columns, retained samples, touched 16 by 16
snapshots, tile count and estimated memory and encoded bytes. Estimates state their
assumptions; geographic neighbourhood reads and production refinement still happen
at coarse spacing. Measure one tile before choosing a larger batch. Execution
defaults to at most one tile, and a successful bounded batch may leave pending
coverage.

New plans default to compact maps: PNGs, small JSON summaries and a local report.
The verified compressed numeric planes retain the sample values without copying
them into every map's JSON and HTML. The [common map viewer](map-viewer.md) adds
layer switching and sample inspection through bounded local data chunks,
independent of the per-layer detail option. Choose optional detail output when planning:

| Option | Generated map detail |
| --- | --- |
| `--map-details none` (default) | Compact bounds/grid/legend/coverage JSON; no standalone layer inspector |
| `--map-details json` | Full per-sample map JSON; no standalone layer inspector |
| `--map-details html` | Standalone layer inspector with embedded values; compact JSON summary |
| `--map-details all` | Full per-sample JSON and offline inspector |
| `--uncertainty-overlay off` | Omit water uncertainty PNGs; retain uncertainty counts |

Enabled uncertainty overlays have a **Show source uncertainty** checkbox in the
report. Pink marks uncertain observed samples; pending tiles remain transparent.
The report initially shows model colours with this checkbox unchecked; source-support
counts and warnings stay explicit. `--layers none` omits all derived maps and
retains numeric evidence.

The report initially fits its view to the extent of sampled tiles, with holes
inside that extent left visible. **Show entire planned area** switches to the full
rectangle. The PNGs retain full planned dimensions and global alignment. A single
completed pilot tile therefore contains only that tile's terrain; additional
coverage requires another explicit batch budget.

Choose one area with `--preset canadian-arctic`, `--bounds WEST SOUTH EAST NORTH`
or `--block-bounds MIN_X MIN_Z MAX_X_EXCLUSIVE MAX_Z_EXCLUSIVE`. Omit these to
inherit the scenario's region. A geographic preset selects the area; `--scenario`
selects the Earth generation recipe. Area-only requests use the survey's vanilla
server-earth template. Zoom is inherited from that recipe unless `--zoom` is
supplied. Changing zoom requires an editable server-earth template;
bundled and external preset files are preserved. One frozen scenario, including
spawn and all generation settings, applies to every tile.

`--tile-blocks` defaults to 512 and accepts multiples of 16 from 16 to 512.
`--blocks-per-pixel` accepts 1, 2, 4, 8, 16, 32 or 64. The grid is anchored to the
projected requested minimum, including when bounds are negative or unaligned.
Samples use the same clamped cell-centre rule as the
[single preview](java-preview.md). Physical boundary tiles are clipped, each
retained sample belongs to one tile, and empty sample tasks are omitted. Sampling
more coarsely than a tile edge therefore creates fewer tasks. Coarse coverage
still leaves unsampled blocks; it does not certify every column.

The initial limits are 4,096 retained tiles and 16,777,216 overview samples.
Increase `--blocks-per-pixel` to reduce image size, or split the area to reduce the
generation footprint. A small output image can still touch many production
snapshots. `--workers` accepts 1 to 8 and bounds concurrent snapshot work; it does
not start a separate JVM or change the preset for each tile.

Batch measurements separate startup and steady work, retained bytes and snapshot
acquisitions. Peak heap is the sum of JVM heap-pool peaks, which need not occur
at the same instant and excludes Gradle and native memory. Source-origin counts
describe distinct consumed keys observed in memory, on disk or from the network;
they are not request counts. Production snapshot cache-hit counters and actual
wire download totals are unavailable and are labelled as such. Compare cold and
warm observations with matching settings and source identities before drawing
performance conclusions.

`lastBatch` separates sampling/launcher time from rendering time and reports their
sum as controller time. Retained-byte measurements distinguish the temporary peak
while replacement overviews coexist from the current bytes after replacement.
`selectedTiles` is the batch budget used; `attemptedTiles` counts tasks actually
started. If the worker stops at its first failure, untouched selected tasks remain
pending and can execute later without a failed-task retry.

The Arctic rectangle spans longitude -141 to -60 and latitude 65 to 84 at zoom 8.
Projected requested bounds are X `[-25669,-10922)`, Z `[-30757,-15712)`, giving
1,844 by 1,881 retained samples at spacing eight. Outward chunk alignment gives
X `[-25680,-10912)`, Z `[-30768,-15712)` and the survey's documented 1,846 by
1,882 overview. Regional previews score the requested rectangle; the wider aligned
rectangle is recorded separately as working bounds.

## Resume and retained evidence

`preview --resume DIRECTORY --max-tiles N` reuses the immutable plan. `N` must be
strictly positive. Verified tiles are skipped. The executor refuses another live
writer, changed code or settings, altered plan bytes and corrupt published
payloads. It verifies effective profiles, resources and compatible observed source
identities across tiles. Conflicting versions of an observed source key fail the
job. A conservative source inventory cannot establish equality for inputs that
were never observed; missing identities remain explicit.

Plans freeze `mapDetails` and `uncertaintyOverlay` under `renderOptions`. Resume
inherits them and rejects map-option edits. Plans created before those fields
retain full (`all`) inspectors and enabled uncertainty overlays. Use offline
`render` into a new directory to change presentation settings for existing evidence:

```console
python scripts/visualtest/cli.py render documentation/visualtest/evidence/arctic-preview --layers topography,water,biomes --map-details none --uncertainty-overlay off --output documentation/visualtest/evidence/arctic-compact
```

Failed and unfinished attempt directories remain intact. Use `--retry-failed` to
create a fresh attempt for a closed failure. Use `--retry-interrupted` only after
the recorded local process has stopped; stale lock records are retained. Unknown
or foreign-host owners require inspection and cannot be dismissed as dead. A
fully written, valid worker receipt can be recovered after an interrupted index
publication. Payloads without a complete receipt do not count as completed work.
Retries never overwrite a published tile or reuse a failed attempt's directory.

```text
plan.json                              immutable regional request and global grid
inputs/scenario.json                   one shared generation recipe
preview.json                           verified tiles and machine-readable coverage
batches/<id>/                          batch request, outcome and measurements
tiles/<id>/attempt-<id>/request.json     frozen attempt request
tiles/<id>/attempt-<id>/worker-result.json
tiles/<id>/attempt-<id>/tiles/...        numeric planes and tile receipt
renders/<id>/images/                   immutable derived regional map generation
report.html                            offline map viewer and static evidence links
```

Partial overviews retain holes. Relief uses observed neighbouring samples across
completed tile seams and recalculates derivatives when neighbours arrive. Border
reads do not increase scored sample counts. Offline
`render DIRECTORY --output NEW_DIRECTORY` redraws the verified regional coverage
without Java or source downloads. No missing terrain is interpolated.

The published index references one render generation. New plans record
`derivedOverviewRetention: current-only-v1`: after a successful replacement index
and report are published, the executor releases the previous published overview
only when its ownership marker matches the plan. Numeric attempts remain
immutable. Foreign, orphaned and failed render directories remain intact, and
older plans without this policy retain their overviews. A failed render does not
release the previous one. A resume that has no work preserves its existing index
and render files. Use offline `render` into a new directory before resuming when a
particular visual product needs to remain frozen. `--tile ID` restricts a resumed
batch to planned tile IDs and can be repeated.

Opt-in detailed map JSON and inspectors store arrays spanning the planned grid,
including unobserved cells. The earlier full-detail Arctic pilot retained about
1.7 GB after rendering one tile; compact output avoids those duplicate arrays.
The plan's encoded plane estimate excludes derived maps. Raster rendering still
uses memory proportional to full image dimensions, so measure memory as well as
retained storage before expanding. A replacement overview can temporarily coexist
with its predecessor. Select smaller bounds or `--layers none` when needed;
full standalone layer inspectors remain an explicit storage choice. The common
viewer uses its own bounded data chunks and tiled raster pyramids; its additional
derived storage grows with observed samples and selected layers, while its browser
caches stay bounded during navigation.

Windows acceptance verified identical decoded samples between cold Arctic and
warm cropped coverage, and identical decoded planes and completed topography,
water and biome PNGs between one scene and four resumed tiles with different
worker counts. The warm crop retained 3,969 samples in about 2.8 MB; the small
Gibraltar single tile retained 256 samples in about 0.76 MB. Both Arctic cases
have incomplete water support at every retained sample, so their valid model
values do not establish supported water classification. See
[plan 08 verification](../visualtest-expansion/08-regional-previews.md#implementation-verification--2026-12-19)
for measured clocks, source observations, preserved Windows long-path failures
and environment limits. Linux runtime acceptance remains pending.

Regional source-provenance replay is currently rejected; the
[single-tile replay](source-quality.md) remains available. This avoids resetting
the plan-wide replay cap at tile boundaries. Retained numeric values describe the
production surface model, without placed blocks, caves, structures, vegetation or
elapsed fluid observations. Use the [server survey](surveys.md) for actual
Minecraft maps at selected bounds.
