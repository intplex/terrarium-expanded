# Previews and maps

`preview` samples the production Earth profile in a standalone JVM. Use `image`
to inspect a rectangle or `render` to rebuild a full report. Both read verified
planes offline. All three commands work without a Minecraft world. Start with
the [setup guide](README.md).

## One bounded scene

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --blocks-per-pixel 4 --layers topography,water,biomes,quality --output documentation/visualtest/evidence/preview-a
python scripts/visualtest/cli.py render documentation/visualtest/evidence/preview-a --layers topography,height,hillshade,slope --output documentation/visualtest/evidence/relief-a
```

Omit explicit bounds to use the scenario's geographic region. Add
`--block-bounds -32 -32 32 32` to sample that rectangle at the projected world
origin instead. Scenarios accept catalogue IDs or JSON paths and retain their
exact seed and preset. Captures and Minecraft expectations are archived inputs
and remain unexecuted.

Supported recipes are the bundled preset (`auto` resolves to vanilla), vanilla
`server-earth`, and equivalent schema-validated scenario-relative `presetFile`
inputs. Unsupported integrations, additional packs, dimensions/noise settings
and expected-startup-failure cases reject explicitly. Effective settings include
the production mountain-height cap. Required elevation failures fail the worker;
they do not produce invented terrain.

Single-scene bounds span at most 512 blocks per axis. Larger explicit scenes
and regional options select the regional workflow below. New previews sample
every block column through virtual 16×16 terrain chunks by default, without
a Minecraft client or server. `--blocks-per-pixel` chooses the minimum static
overview spacing:
1 by default, accepting 1, 2, 4, 8, 16, 32 or 64. It increases automatically to
keep the overview within 1,048,576 pixels; it never thins native data. Coordinates
run east along X and south along Z.

Use `--sample-percent P` for an optional random selection, with `0 < P <= 100`
and default 100. The world seed fixes the selection within each virtual chunk;
zooming and resume never choose new points. The percentage is frozen with the
plan; actual random counts vary per chunk. Unselected columns stay unobserved.
Below 100%, coarse colors and water majority are observed-sample estimates,
not measured full-area coverage. A selected chunk still generates its complete
256-column snapshot, so CPU savings are not proportional to the percentage;
a chunk with no selected columns can skip generation.

New outputs retain exact inputs, effective settings, input inventories, immutable
numeric attempts, hashes, statistics and worker outcomes. Normal generation
trusts the Java producer's completion receipts and reads metadata and numbers
needed for maps; it does not run Python payload hashing or full terrain
validation. Java correctness is checked through the maintained tests. Explicit
offline readers audit retained evidence when requested. Failed workers stay
failed, and a completed preview does not certify geographic truth. See the
[bundle contract](architecture.md#preview-bundle-contract) for consumer details.

`--workers N` sets both the terrain snapshot pool and geographic I/O pool to
N workers (1–32; default one or the frozen plan's count). This single setting
works for one scene and regional batches without changing the Earth recipe,
sample grid or bundle kind.

Downloaded sources use an isolated disk cache, pruned after completed tiles to
`--source-cache-mb` (default **256 MiB**). In-flight downloads can temporarily
exceed that limit. After launcher exit, cleanup acquires the runtime OS lease
and holds it through inventory and removal. Downloaded files are removed by
default, including after a closed failed batch; numeric results, configuration,
source hashes, maps and logs remain. `--keep-source-cache` retains the bounded
cache for a later resume; `--no-keep-source-cache` restores cleanup. A held lease
or a missing legacy lease file defers cleanup. Shared caches and unrecognized
files are preserved. The cleanup receipt is recorded with the command/batch
outcome;
hashes cannot reconstruct removed bytes.

## Region images

For quick visual inspection by an agent or a person, select any rectangle in a
saved single-scene or regional preview. These examples use the Gibraltar scene
above. Each export writes one aligned PNG per layer, `image.json` and a
local `report.html` with the same pan and zoom controls as the preview.

```console
python scripts/visualtest/cli.py image documentation/visualtest/evidence/preview-a --block-bounds -4000 -28224 -3904 -28128 --scale 6 --layers topography,water,quality --output documentation/visualtest/evidence/coast-a
python scripts/visualtest/cli.py image documentation/visualtest/evidence/preview-a --bounds -5.50 35.92 -5.30 36.08 --layers topography,biomes --output documentation/visualtest/evidence/strait-a
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --at -3968 -28192
```

Read the JSON printed to stdout. Agents can open the absolute paths under
`images` directly. For interactive exploration open the `report` path in a
browser and keep the PNGs alongside it. Drag to pan, scroll to zoom, click to
pin a cell, or switch layers without losing your position. Zooming magnifies
the existing image. For finer detail, export a smaller rectangle from the
parent preview and use `inspect` there for numeric values.
Export runs offline without starting Java or a browser.
For new areas, run `preview` first. Use `--layers none` there to skip report
building when you only need these images. Request `biomes` during sampling if
you will need biome IDs. All other [layers](#map-layers) can be drawn later.

- Omit bounds for the full footprint. Block bounds are half-open. Geographic
  bounds use west, south, east, north at the parent's zoom. The image covers
  their intersection with the preview. Disjoint rectangles and selections
  with no completed tile fail explicitly.
- The default is one pixel per block. `--scale N` repeats each native block
  into an N×N square (1–16). Alternatively, `--blocks-per-pixel N` sets minimum
  overview spacing. Overview spacing increases as needed to fit 1,048,576
  pixels. Oversized magnifications fail. Historical coarse grids need `render`.
- Images start at the clipped northwest corner. Pixel `(u,v)` in the first
  example maps to `X = -4000 + u // 6`, `Z = -28224 + v // 6`. For any export,
  use `minX + (u // pixelScale) * cellBlocks` and the same rule for Z. Coarse
  pixels represent whole footprints, clipped at the east and south edges.
  Confirm a suspected feature with `inspect --at X Z` on the original preview.
- Read `coverage` and the parent's status. Unfinished tiles, unobserved samples
  and outside-Earth columns have separate counts. `degradedColumns` is a subset
  of valid columns. Request `quality` to locate support gaps. At partial sampling,
  native holes remain transparent and coarse colors are estimates. The PNGs
  show the surface model, with no decoration, block updates or camera capture.

The manifest records the parent index digest, selected tile receipt hashes,
seed, zoom, requested and clipped bounds, scale, legends and PNG hashes.
The exporter verifies all regional owner metadata and reads numeric payloads
only for tiles intersecting the rectangle and a one-block margin for relief.
It anchors aggregate pixels to the crop and uses the viewer's original block
colors and water votes. Relief derivatives retain neighbors beyond the crop.

## Regional previews

Freeze one grid offline, inspect the workload, then measure one tile before
increasing the batch budget:

```console
python scripts/visualtest/cli.py preview --bounds -96 80 -93 82 --zoom 8 --blocks-per-pixel 8 --layers topography,water,biomes,quality --plan-only --output documentation/visualtest/evidence/region-a
python scripts/visualtest/cli.py preview --resume documentation/visualtest/evidence/region-a --max-tiles 1
```

Choose one area through `--bounds WEST SOUTH EAST NORTH`, half-open
`--block-bounds X0 Z0 X1 Z1`, `--preset canadian-arctic`, or the scenario region.
A geographic preset selects an area; `--scenario` selects the generation recipe.
Area-only requests use the vanilla server-earth template. Zoom 8–12 is inherited
unless overridden; changing it requires an editable server-earth template.
The Arctic preset is a broad rectangle, longitude -141..-60 and latitude 65..84,
including neighboring territory and seas.

| Option/limit | Meaning |
| --- | --- |
| `--tile-blocks 512` | Physical tile edge; multiples of 16 from 16 to 512 |
| `--workers 1` | Parallel terrain and geographic I/O workers, 1–32 per pool |
| `--source-cache-mb 256` | Downloaded disk-cache budget, in MiB |
| `--keep-source-cache` | Retain the bounded cache after the JVM exits |
| `--max-tiles N` | Strictly positive execution budget; defaults to one tile |
| `--tile ID` | Resume only selected planned tiles; repeatable |
| Maximum plan | 4,096 physical tiles; up to 1,073,741,824 native block columns |
| Static overview | At most 1,048,576 pixels; independent of native storage |
| `--retry-failed` | Fresh immutable attempts for closed failures |
| `--retry-interrupted` | Retry interrupted attempts after their runtime lease is released |

Planning starts no Java and downloads no geographic data. Estimates include
projected columns, retained samples, touched snapshots, memory and encoded bytes.
Production neighborhood/refinement work follows selected virtual chunks; a
coarser static overview does not reduce it. Measure a small tile's time and disk
usage before a large batch. One frozen profile, including spawn,
applies to every tile. The global grid never restarts at a tile boundary; every
retained sample has one owner, including clipped boundary cells.

Resume holds the `.controller.lock` OS lease through the whole invocation,
including map/report publication. PIDs are diagnostic only; abandoned `.run.lock`
token records are archived after acquiring the lease. Leave persistent lease
files in place: file presence does not establish ownership. Resume restores
completed metadata from durable Java receipts without repeatedly hashing or
decoding numeric payloads. It reports observed source versions without auditing
completed output. Producer
launches reject changed code or frozen plan bytes. Use an explicit offline
`render`, `inspect`, `compare` or `parity` when retained payload verification is
needed; those readers validate the selected evidence rather than resampling it.
Complete worker receipts can recover interrupted index publication;
payloads without a complete receipt remain
unfinished. Interrupted attempts still require `--retry-interrupted`; a released
lease does not certify completion. Failed attempts and foreign files stay intact. A
successful bounded batch can have `status: partial` and pending tiles.
Historical coarse plans keep their original sample grid. Neither resume nor
offline rendering invents the columns they did not retain; dense coverage needs
a new preview.

Reports preserve holes and recompute relief across completed seams. They initially
fit observed tile extents; **Show entire planned area** reveals the full grid.
During a running batch, `progress.json` carries live coverage; `preview.json`
and `report.html` reflect the last published batch until the next batch finishes.
New plans freeze layer/detail/overlay choices; resume rejects edits. Historical
plans without render options retain full detail and enabled uncertainty overlays.
Use `render` into a new directory to change presentation.
Execution settings are recorded as defaults and may be overridden on resume:
`--workers`, `--source-cache-mb` and cache retention. Existing plans keep their
stored worker default; cache settings absent from old plans use 256 MiB and
cleanup enabled. No frozen inputs are rewritten.

Only the current published derived overview is retained by new plans after a
successful replacement with matching ownership. Numeric attempts remain immutable;
failed, orphaned and foreign render directories are preserved. Freeze an old
visual product with offline `render` before resuming if needed. A no-work resume
preserves the existing index and render.

Batch measurements separate startup, sampling, rendering, retained bytes and
snapshot acquisitions. JVM heap-pool peaks exclude Gradle/native memory and need
not coincide. Source-origin counts are distinct consumed keys, not wire requests;
source-operation counters separately record observed reads, requests, retries and
bytes. Production snapshot-cache hits remain unavailable. Detailed maps and full-grid
raster rendering can still consume substantial memory and storage. Measure both.
Regional provenance replay is unsupported; use one bounded scene for replay.


## Phase timings

Timing is always recorded; no profiling flag is needed. `timings.json` keeps
elapsed and CPU measurements for planning/resume, staging, the launcher, metadata
ingestion, cache cleanup, maps/viewer and publication, together with the Java
worker's phase measurements. The command summary includes phase elapsed times;
map reports show the measured phase table and link the full JSON.

```console
visualtest preview --resume documentation/visualtest/evidence/region-a --max-tiles 64 --workers 8
```

Use the table to distinguish Java sampling/encoding work from Python presentation
and launcher overhead. Phases can be nested or overlap, especially metadata reads
while Java runs; do not add their durations. Python phase CPU measures the calling
thread; Java phase CPU measures the JVM process, including its worker threads.
Overall process CPU is recorded separately. A phase with zero calls was not
run, rather than measured as instantaneous. Timings describe the current invocation
and do not replay or audit completed tiles.

## Map layers

Omitting `--layers` selects `topography`. `none` retains numeric planes alone;
`all` selects these ten installed layers and no Minecraft probes or replay.

| Layer | Meaning |
| --- | --- |
| `topography` | Effective mapped bed, shaded elevation and eligible mapped water |
| `height` | Effective mapped bed Y, including submerged beds |
| `slope` | East/south bed derivatives, 0–90 degrees |
| `hillshade` | Northwest illumination of the same derivatives |
| `coastline` | Accepted ocean classification, independently of wet-band eligibility |
| `water` | Model dry/ocean/LAKE/RIVER; support uncertainty remains separate |
| `water-height` | Eligible combined mapped surface Y |
| `bathymetry` | Eligible ocean surface minus effective bed, in blocks |
| `biomes` | Optional surface biome-source registry IDs |
| `quality` | Original source support and optional observed replay recovery |

All selected layers retain aligned north-up overviews, legends, bounds/grid
metadata and coverage counts. New interactive maps retain native raster tiles
at one pixel per model block column; static PNGs summarize their footprints.
Historical spacing-32 bundles retain one centre column per 32×32-block cell,
rather than its water area. Annotations live outside the image, preserving
overlay alignment. Missing/inapplicable native values are
transparent; a valid fallback can still have degraded support. Rendering never
fills missing inputs or launches a producer. In particular, offline `biomes` or
`all` requires retained biome planes.

Dense maps always retain bounded numeric chunks and layer legends. Optional
details reuse those chunks, avoiding duplicate full-region arrays:

| `--map-details` | Dense tiled extras | Legacy renderer extras |
| --- | --- | --- |
| `none` (default) | None | Compact metadata |
| `json` | Per-layer metadata linking shared numeric chunks | Full decoded arrays |
| `html` | Per-layer links to one shared coordinate inspector | Inspector with embedded values |
| `all` | Both | Both |

These settings affect duplicate presentation products only. Lossless planes and
the common viewer's bounded sample data remain available in every mode.
The `quality` layer exposes source support. Water layers also have uncertainty
overlays: `--uncertainty-overlay on` generates them by default; `off` retains
support counts. Pink marks uncertain observations, never pending tiles. Static
cards initially hide overlays; interactive inspectors initially show them.

Relief uses fixed scales from the retained effective profile, rather than tile extrema.
Height caps its upper scale at the effective mountain maximum; water-head scales
use the full build range. Derivatives divide by actual sample distance, use both
neighbors internally and one-sided differences only at true outer edges.
Missing internal neighbors leave relief unavailable. Slope is
`degrees(atan(hypot(dx,dz)))`. Hillshade uses azimuth 315°, altitude 45° and
vertical scale one. Topography keeps its base color where shading is unavailable.
Exact palette stops and policy versions are retained in each legend.

An ocean band requires accepted ocean and bed below `sea_level - 1`; its surface
is `sea_level - 1`. Inland water needs an enabled non-NONE kind, applicable head,
in-range bed/head and bed below head. Interior classification alone creates no
band. Bathymetry uses the independent ocean surface. `RIVER` also labels
oversized/unresolved inland bodies and does not establish geographic river
identity. Coast boundaries join opposite observed neighbors across seams and
never outline missing tiles or the map frame. At coarse spacing their location
lies between samples.

Surface biomes use real vanilla registry holders and production ecoregion
mappings. The source receives `floorDiv(x,4)`, `floorDiv(z,4)`, quart Y zero and
no underground delegate; the containing quart's block origin determines the
sample. Registry/resource hashes and sampling policy are retained. A biome at a
particular generated height or blended boundary can differ; use recorded
diagnostic `sampleY`/quart Y for placed-world comparisons.

## Source quality and replay

Every new preview inventories demanded production inputs: terrain, depth,
coastline, water, ecoregions and configuration/resources when consumed. Keys keep
dataset, credential-free provider, zoom/address, decoder-input hashes, byte
lengths, cache origins and outcomes. Scope is **conservative batch**, including
halo/shared/lake reads; it cannot assign an input to one column or reconstruct
source bytes. A stable inventory needs one successful identified version for
every key and cannot be empty.

The quality map separates valid, degraded, unavailable, outside-coverage and
pending samples. Missing/unknown water support can degrade a valid model value.
Disabled inland water needs no water inputs and remains explicit. Polar source
coverage limits remain relevant even with a working downloader.

For recovery decisions, select `preview --source-provenance --layers quality`.
The immutable request selects at most 4,096 retained coordinates using fixed
grid strides. Its `preview-replay` phase runs separately, before snapshot
refinement in the algorithm, with its own clock and consumed inventory. Each
point retains a trace or error; failed/unexamined decisions never become applied
recovery. A configured recovery rule alone proves no application. The recovery
overlay uses only successful observed decisions. A post-run cache inventory does
not replace original sampling consumption, and replay cannot prove original
generation-time bytes or decisions.

## Offline viewer

Open `report.html` directly under `file://`, keeping its directory and assets
together. Layer changes preserve center, zoom and pinned sample. Drag/wheel to
navigate, enter integer X/Z, or use arrows, Shift+arrows, `+`/`-`, Home, Enter/Space
and Escape. Linked panes share one retained grid. The sample panel separates
cursor coordinates from actual sampled positions and reports validity/support.
Geographic coordinates require recorded Earth zoom and Earth coverage. Copyable
PowerShell/POSIX queries are passive suggestions.

Numeric chunks contain at most 128×128 samples, raster tiles at most 256×256
pixels; browser caches retain at most eight numeric chunks and 64 raster tiles.
All dense zoom levels use the same block positions and retained mask. Topography
averages original colors by area and blends adjacent levels during fractional
zoom; at one screen pixel per block or closer, it preserves native pixels. The
water layer uses strict majority above 50%, with ties on land. At 100% sampling
this is actual model block area; partial sampling estimates it from observed
columns. Clipped edges retain physical weights, and unobserved footprints stay
explicit. Coarse resolution can simplify small lakes; it never selects another
terrain sample. Numeric values and water eligibility stay unchanged. Historical
coarse inputs cannot measure water between their sampled columns.

Dense numeric chunks use local gzip-compressed scripts. Browsers need
`DecompressionStream` for interactive numeric inspection; an unsupported browser
keeps the images usable and directs queries to offline `inspect`. Decoding runs
one chunk at a time, with separate compressed and inflated byte limits.

No server, external library, network request or special browser file-access flag
is needed. Static overviews and legends remain available without JavaScript.
Dense native maps and their pyramid are written tile by tile, avoiding one
full-region raster in Python or the browser. See [maintenance checks](architecture.md#compatibility-and-checks)
for browser acceptance.
