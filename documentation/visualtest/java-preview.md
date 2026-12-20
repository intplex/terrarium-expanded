# Standalone terrain preview

Use `preview` to sample production Earth terrain without a Minecraft client,
server, game loop or saved world. Java loads Minecraft libraries and bootstrap
registries, then calls the same read-only terrain snapshots as generation.
This produces model values for terrain, mapped water and optional surface biomes. It does not observe
placed blocks, caves, decoration, structures or fluid ticks.

```console
python scripts/visualtest/cli.py status
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --block-bounds -32 -32 32 32 --output documentation/visualtest/evidence/preview-a
```

The scenario supplies the exact seed and Earth preset. Explicit half-open bounds
replace only the sampled rectangle. Omitting them uses the scenario's region and
production geographic projection. Captures and Minecraft expectations in a
scenario template are retained as inputs and remain unexecuted. No EULA is
required for this worker.

Java 21+ and the normal Gradle dependencies are required. No PowerShell, display,
GPU or virtual display is required. `--java-home`, `--gradle-user-home`, `--offline`
and `--visual-tests` select the existing build environment. `--offline` controls
Gradle dependency resolution; production geographic sources still use their
normal network/cache and retry rules.

The first implementation accepts the bundled preset (`auto` resolves to vanilla),
the vanilla `server-earth` preset, and an equivalent schema-validated `presetFile`
resolved relative to the scenario. Other integrations, additional datapacks,
unsupported dimensions/noise settings and expected startup failure cases are
rejected explicitly. Preview uses the same mountain-height cap as the production
generator. Requested preset bytes and the effective decoded profile are distinct
records.

The original single-scene command is limited to 512 blocks per axis.
For larger areas or bounded resumable work, use the
[regional preview workflow](regional-previews.md): `preview --plan-only` freezes
the global grid and `preview --resume DIRECTORY --max-tiles N` executes a batch.
`--bounds`, `--preset`, `--zoom`, `--tile-blocks`, `--workers` and `--max-tiles`
also select regional production. A scenario with explicit bounds larger than
512 blocks per axis selects it automatically. Every tile keeps the same preset,
including spawn. Planning needs only Python and downloads no geographic data.

`--blocks-per-pixel` accepts 1
(default), 2, 4, 8, 16, 32 or 64. These are retained samples, not continuous block
coverage: narrow features can fall between samples. The north-up grid runs east
along X and south along Z, with each sample at its cell centre, clipped to the
requested rectangle on the last row or column. For `[-5,5)` and spacing 4, X is
sampled at -3, 1 and 4.

Supply a new output directory. The bundle keeps the request, exact scenario,
resolved preset and effective settings, a single immutable tile attempt, numeric
planes and hashes, and the worker's result. Python independently verifies the
receipt, compressed hashes, decoded lengths, field values and statistics before
atomically publishing `preview.json`. A failed worker or verification leaves its
evidence inspectable and has no successful index. Existing outputs are never
overwritten.

Base planes contain refined terrain Y, effective solid top Y, ocean and inland
classification, inland head, mapped water candidate, water-input completeness and
validity. Heights are signed little-endian 32-bit integers; masks and stable enum
codes are bytes. Each plane is one gzip stream. A validity byte of 0 means
unobserved, 1 valid and 2 observed but inapplicable. Dry land and missing water
support remain distinct. Required elevation download failures propagate instead
of producing invented samples. A valid fallback model value can still have
degraded source support.

The default retains numeric terrain and water planes and renders `topography`.
Use `--layers topography,height,hillshade,slope` for all relief views, or
`--layers none` for numeric planes alone. Add `--layers biomes` to retain surface
biome IDs and render their map. `--layers coastline,water,water-height,bathymetry`
selects the [water maps](water-maps.md). `--layers quality` adds
[source coverage and recovery evidence](source-quality.md); `--layers all` selects
all ten installed layers. Regional resume is available; strict before/after
comparison remains a later plan. An unavailable requested layer fails before sampling.

## Choose map detail output

New `preview` and offline `render` commands default to `--map-details none`:
selected PNGs, small JSON summaries with bounds/grid/legends/coverage, and a
compact `report.html`. Lossless numeric planes stay in the verified parent
bundle. The default omits duplicate per-sample coordinates and values from map
sidecars, and omits the standalone coordinate inspector pages. The report's
[common map viewer](map-viewer.md) has layer switching, linked panes and coordinate
inspection using its own bounded, lazily loaded chunks in every detail mode.

| `--map-details` | Per-layer JSON | Per-layer HTML inspector |
| --- | --- | --- |
| `none` (default) | Compact summary | Omitted |
| `json` | Full coordinates and sample values | Omitted |
| `html` | Compact summary | Full values embedded for offline inspection |
| `all` | Full coordinates and sample values | Full values embedded |

Choose `json` for a consumer that requires decoded map arrays, or `html` for
additional standalone layer inspection. `all` retains both detailed copies and can be large
for regional grids. These options do not change PNG pixels or production
sampling. `--layers none` disables maps altogether while retaining base planes.

`--uncertainty-overlay on` (default) generates a separate uncertainty PNG for
water layers. The report has a **Show source uncertainty** checkbox; hiding the
overlay reveals the model colours and preserves uncertainty counts. Use
`--uncertainty-overlay off` to omit those overlay files. Pending regional tiles
stay transparent in the overlay; uncertain observed samples can still be pink.

Regional plans freeze both choices under `renderOptions`; resume inherits them
and rejects edits. Older plans without this field retain `all` details and enabled
overlays. To make a compact view of existing evidence, use `render` with a new
output directory rather than editing its plan or receipts.

## Relief and offline rendering

```console
python scripts/visualtest/cli.py render documentation/visualtest/evidence/preview-a --layers topography,height,hillshade,slope --output documentation/visualtest/evidence/relief-a
```

`render` defaults to `topography`. It verifies the stored preview, then produces
aligned PNGs, exact legends and a local report with the [map viewer](map-viewer.md).
Add `--map-details html` for separate full-detail layer pages. Rendering needs
only Python's standard library. Relief uses effective
ground and mapped water with fixed profile/build-range scales; it retains the
pre-bed terrain value and exposes missing shading coverage. See
[relief maps](relief-maps.md) for palettes, water eligibility and derivative
conventions. `render` also accepts verified regional bundles, preserving pending
holes and recalculating seam neighbours from completed tiles.

Water maps use the same stored fields and shared policy: `coastline` shows
accepted ocean classification, `water` separates dry/ocean/LAKE/RIVER/unresolved,
`water-height` shows the eligible combined mapped head and `bathymetry` measures
the eligible ocean surface above the effective bed. Optional detailed outputs
retain exact numeric values; compact summaries retain source-support counts,
legends and conventions for observed-neighbour coast edges.
See [water maps](water-maps.md) for eligibility, legends and limits.

## Surface biome source

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --block-bounds -32 -32 32 32 --layers biomes --output documentation/visualtest/evidence/preview-biomes-a
python scripts/visualtest/cli.py render documentation/visualtest/evidence/preview-biomes-a --layers biomes --map-details html --output documentation/visualtest/evidence/preview-biomes-render-a
```

Open `report.html` for the **Surface biome source** PNG, labelled swatches, sample
counts and coverage. With `--map-details html` or `all`, its coordinate inspector
also provides a searchable list of fully qualified registry IDs. Click a retained
sample there to read its ID, world X/Z, quart coordinates and source block origin.
Similar colours can represent different IDs. Unobserved or inapplicable samples
remain transparent.

The default `biomes.json` contains compact map metadata, swatches, counts and
coverage without a repeated grid of dictionary indexes and validity values.
`--map-details json` or `all` includes those full decoded arrays; `html` embeds
them only in the requested inspector and leaves its JSON summary compact. The
parent bundle's lossless `biomeId`, validity plane and per-tile registry-ID
dictionary remain unchanged by these map detail settings. `--layers none` omits
maps and requests no optional surface biome sampling for a new preview.

The worker loads real vanilla worldgen biome holders through the mapped
Minecraft registry bootstrap only when biome sampling is requested. It checks
the production ecoregion mappings and required temperature resource, records
registry value identities, resolved mappings and resource hashes in
`inputs/input-inventory.json`, and rejects unsupported biome integrations or
missing resources explicitly. Numeric-only previews still use the production
ecoregion hints needed by elevation and water sampling.

Biome sampling calls the production `EcoregionBiomeSource` without an
underground delegate. It queries `floorDiv(x,4)` and `floorDiv(z,4)` once per
horizontal quart cell, so the source sees that cell's block origin. Quart Y is
zero and is ignored by this surface-only policy. Ocean depth and temperature,
ecoregion fallbacks and frozen river selection follow production code. A player
can observe another biome at a particular height or a blended boundary. Compare
generated diagnostics using their separate `sampleY` and quart Y; direct source
agreement does not establish final chunk agreement.

`render` verifies the stored preview and redraws into a new output directory.
It uses Python's standard library and never starts Java, downloads inputs or
creates a game or save. Rendering `biomes`, including via `--layers all`, requires
a retained `biomeId` plane; a numeric-only preview cannot acquire biome data
during rendering. The derived `render.json`
records its parent preview ID and index digest. Both commands preserve previous
outputs. The palette version is `vanilla-biome-id-sha256-hsv-v1`, matching the
existing generated-world diagnostic palette; colours depend on IDs rather than
dictionary order.

See the [bundle contract](../visualtest-expansion/contract.md) and
[shared sampling boundary](shared-terrain-sampling.md) for field semantics.

## Bundle v1 for consumers

Every JSON entry point contains `schemaVersion: 1`, `kind` and `id`. Receipts use
relative POSIX `path` plus compressed-file `sha256` references under the bundle
root. Redirected paths, aliases, malformed enums, duplicate JSON keys and
nonfinite numbers are rejected. `preview_bundle.read_preview(Path(...))` returns
the verified index and a `VerifiedTile`; each `VerifiedPlane.iter_values()` streams
integers with bounded gzip decompression, exact length, CRC and hash checks.
After the effective-settings receipt is verified, `VerifiedTile.settings`
contains its decoded `settings` object, including `min_y`, `height`,
`sea_level` and capped `max_mountain_y`. Relief requires this context rather
than inferring a scale from numeric extrema.

Regional bundles use `preview_bundle.read_regional_preview(Path(...))`, returning
the verified regional index and a list of `VerifiedTile` objects. Their receipts
retain `globalGrid` and `sampleWindow` so local row/column offsets recover the same
global coordinates after splitting, reversed execution or resume. See the
[regional guide](regional-previews.md) for its immutable plan and attempt layout.

| File | Kind and required content |
| --- | --- |
| `request.json` | `preview-request`: absolute worker arguments, scenario digest, spacing, selected layers, optional bounds and source identity |
| `plan.json` | `preview-plan`: frozen request/scenario references, seed, requested bounds, grid policy, tile ID, layers and code identity |
| `inputs/scenario.json` | Exact original scenario bytes, retaining its existing scenario schema |
| `inputs/resolved-preset.json` | Exact supplied preset bytes, or recursively resolved server-earth JSON, retaining the player schema |
| `inputs/effective-settings.json` | `preview-effective-settings`: explicit decoded defaults, effective height cap, requested/effective integration and unexecuted evidence components |
| `inputs/input-inventory.json` | `preview-input-inventory`: JVM/Minecraft versions, pack priority/hashes, retained registry resources, isolated cache files/config and source identity scope |
| `tiles/0000/attempt-1/tile.json` | `preview-tile`: complete status, scored `blockBounds`, `grid`, `fields`, `statistics`, timing and source-support interpretation |
| `worker-result.json` | `preview-worker-result`: complete/failed status, verified tile/input references, counts, timing and retained bytes; failure includes its error |
| `preview.json` | `preview`: independently verified index, parent references, seed, effective bounds/grid/statistics, component outcomes and measured clocks |
| `status.json` | `preview-status`: CLI outcome, child exit status and wall time; a failed attempt has no published index |
| `images/biomes.png`, `images/biomes.json` | Selected surface-source image and compact metadata; full decoded IDs require `--map-details json` or `all` |
| `images/NAME.png`, `images/NAME.json` | Selected relief layer (`topography`, `height`, `hillshade`, `slope`), fixed legend, coverage and grid; full arrays require `--map-details json` or `all` |
| `images/NAME.html` | Optional coordinate inspector when `--map-details html` or `all` is selected |
| `report.html` | Compact local map entry point, linking requested inspectors and metadata |

Tile `grid` records width, height, `blocksPerPixel`, `anchorX`, `anchorZ`,
`sampleRule: clamped-cell-centre-v1` and `rowOrder: z-south-x-east`. Each field
records `type` (`int32`, `uint8`, or `uint32` for biome dictionary indexes), `units`, `[height,width]` shape,
`decodedLength`, compressed digest/path and its validity field name. Validity
planes instead have `role: validity` and their explicit code table. Water kind
codes are `0: NONE`, `1: LAKE`, `2: RIVER`.

Fourteen planes are retained: the eight base fields in the shared contract,
`columnValid`, `inlandWaterYValid`, `mappedWaterSurfaceYValid`,
`inlandWaterEnabled`, `sourceWaterDataAvailable` and `sourceWaterPixelKnown`.
Statistics record planned/valid/missing/degraded samples, complete-water and
enabled-water counts, snapshots visited and valid terrain/bed ranges. Disabled
water is complete with no required inputs. Degraded counts apply only to enabled
water with incomplete halo support, unavailable input or an unknown pixel.

Requested biomes add two planes. `biomeId` is a little-endian unsigned 32-bit
index with `units: registry-id-index` and a per-tile `dictionary` of fully
qualified IDs. The producer sorts its dictionary; readers accept other
orderings and compare decoded names. `biomeIdValid` uses the same validity codes
as the base planes. Payload indexes under codes 0 and 2 are ignored. Readers
verify observed dictionary indexes, ID syntax, duplicate IDs, sample counts and
the explicit surface-only sampling policy. Biome statistics include valid,
missing and unique quart-cell counts plus sample counts by registry ID.

Source identity includes Git commit, dirty state and a digest of actual tracked
and nonignored source bytes, including local changes. Missing Git identity is
explicit. The output directory is excluded from that digest. Changes to the
source tree, scenario, request or plan during execution prevent publication.
Regional resume scopes its code digest to production sources, preview tools,
build configuration and datapacks; documentation and tests are excluded.
Each new preview also retains separate conservative consumed-input inventories
for generation and optional `--source-provenance` replay. The immutable plan
selects at most 4,096 retained coordinates; replay uses `preview-replay` before
snapshot refinement in the algorithm. Configuration alone does not establish an
applied recovery, and batch input identities cannot attribute inputs to individual
columns. See [source quality](source-quality.md) for records and coverage states.
The older runtime cache inventory still describes retained files after all phases.
Published attempts stay immutable.
