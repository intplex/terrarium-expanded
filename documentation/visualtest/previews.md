# Previews and maps

`preview` samples the production Earth profile in a standalone JVM. `render`
verifies stored numeric planes and redraws maps with Python alone. Neither
creates a Minecraft world. Start with the [setup guide](README.md), then run
`preview --help` or `render --help` for the full argument list.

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
and regional options select the regional workflow below. Spacing
`--blocks-per-pixel` is 1 by default and accepts 1, 2, 4, 8, 16, 32 or 64.
Coordinates run east along X and south along Z. Samples are cell centres,
clamped at the last edge: X `[-5,5)` at spacing four samples **-3, 1, 4**.
Coarse pixels do not establish continuous block coverage.

New outputs retain exact inputs, effective settings, input inventories, immutable
numeric attempts, hashes, statistics and worker outcomes. Python independently
verifies receipts, hashes, decoded lengths, values and counts before publishing
`preview.json`. Failures remain inspectable. See the
[bundle contract](architecture.md#preview-bundle-contract) for consumer details.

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
| `--workers 1` | In-flight snapshot work, 1–8, inside one JVM per batch |
| `--max-tiles N` | Strictly positive execution budget; defaults to one tile |
| `--tile ID` | Resume only selected planned tiles; repeatable |
| Maximum plan | 4,096 retained tiles and 16,777,216 overview samples |
| `--retry-failed` | Fresh immutable attempts for closed failures |
| `--retry-interrupted` | Retry only after recorded local owners have stopped |

Planning starts no Java and downloads no geographic data. Estimates include
projected columns, retained samples, touched snapshots, memory and encoded bytes.
Coarse sampling still performs production neighborhood/refinement work; a small
PNG can have a large sampling footprint. One frozen profile, including spawn,
applies to every tile. The global grid never restarts at a tile boundary; every
retained sample has one owner, including clipped boundary cells.

Resume holds an exclusive local lock. It skips verified tiles and refuses changed
code, settings, plans, corrupt receipts and conflicting observed source versions.
Unknown/foreign owner records require inspection. Complete worker receipts can
recover interrupted index publication; payloads without a complete receipt remain
unfinished. Failed attempts, stale locks and foreign files stay intact. A
successful bounded batch can have `status: partial` and pending tiles.

Reports preserve holes and recompute relief across verified seams. They initially
fit observed tile extents; **Show entire planned area** reveals the full grid.
New plans freeze layer/detail/overlay choices; resume rejects edits. Historical
plans without render options retain full detail and enabled uncertainty overlays.
Use `render` into a new directory to change presentation.

Only the current published derived overview is retained by new plans after a
successful replacement with matching ownership. Numeric attempts remain immutable;
failed, orphaned and foreign render directories are preserved. Freeze an old
visual product with offline `render` before resuming if needed. A no-work resume
preserves the existing index and render.

Batch measurements separate startup, sampling, rendering, retained bytes and
snapshot acquisitions. JVM heap-pool peaks exclude Gradle/native memory and need
not coincide. Source-origin counts are distinct consumed keys, not wire requests;
cache-hit and download totals remain unavailable. Detailed maps and full-grid
raster rendering can still consume substantial memory and storage. Measure both.
Regional provenance replay is unsupported; use one bounded scene for replay.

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

All selected layers retain aligned north-up PNGs, legends, bounds/grid metadata
and coverage counts. One PNG pixel is one retained sample. Annotations live
outside the image, preserving overlay alignment. Missing/inapplicable values are
transparent; a valid fallback can still have degraded support. Rendering never
fills missing inputs or launches a producer. In particular, offline `biomes` or
`all` requires retained biome planes.

| `--map-details` | Per-layer JSON | Standalone layer inspector |
| --- | --- | --- |
| `none` (default) | Compact metadata | Omitted |
| `json` | Full decoded arrays | Omitted |
| `html` | Compact metadata | Full embedded values |
| `all` | Full decoded arrays | Full embedded values |

These settings affect duplicate presentation products only. Lossless planes and
the common viewer's bounded sample data remain available in every mode.
`--uncertainty-overlay on` generates separate water uncertainty PNGs by default;
`off` omits them while retaining support counts. Pink marks uncertain observed
samples, never pending tiles. The report's **Show source uncertainty** toggle is
initially unchecked; detailed layer inspectors initially show generated overlays.

Relief uses fixed scales from the verified profile, rather than tile extrema.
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
and Escape. Linked panes share one verified grid. The sample panel separates
cursor coordinates from actual sampled positions and reports validity/support.
Geographic coordinates require verified zoom and Earth coverage. Copyable
PowerShell/POSIX queries are passive suggestions.

Numeric chunks contain at most 128×128 samples, raster tiles at most 256×256
pixels; browser caches retain at most eight numeric chunks and 64 raster tiles.
No server, external library, network request or special browser file-access flag
is needed. Static overviews, native images and legends remain available without
JavaScript. Browser tiling bounds navigation memory; it does not remove Python's
full-raster rendering costs. See [maintenance checks](architecture.md#compatibility-and-checks)
for browser acceptance.
