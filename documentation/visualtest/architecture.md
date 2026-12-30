# Architecture and maintenance

The standalone worker and dedicated server share production Earth sampling.
Python owns command validation, bounded orchestration and independent evidence
verification. Java owns production model decisions and Minecraft observations.
Images are derived presentations; lossless values and receipt chains are the
measurement boundary.

The editable `visualtest` package separates commands, previews, analysis, maps,
surveys, verification and shared runtime services. The
[module map](../../scripts/visualtest/README.md) identifies each owner.
`scripts/terrain_tools/` shares standard-library ecoregion utilities with other
maintenance tools. Console, module and checkout-wrapper entry points all dispatch
to the same command layer.

```mermaid
flowchart TD
    A[Scenario and effective Earth preset] --> B[Production terrain services]
    B --> C[Standalone Java preview worker]
    C --> D[Verified numeric tiles]
    D --> E[Python maps, queries and comparisons]
    E --> F[Selected bounds and explicit probes]
    F --> G[Fabric dedicated server]
    B --> G
    G --> H[Block observations, Squaremap and lifecycle receipts]
    D --> I[Offline parity]
    H --> I
```

## Production sampling boundary

[`TerrainService.chunkViewAt(x,z)`](../../common/src/main/java/com/github/intplex/earth/terrain/TerrainService.java)
returns a read-only `TerrainChunkView` over the same cached 16×16 snapshot used
by generation. Acquire once per touched chunk, clip the requested rectangle,
consume typed accessors and release the view. Acquisition creates no wrapper;
column reads allocate no objects. Arrays stay private. Views remain stable after
builder scratch reuse or cache eviction; retaining many views keeps that memory
live outside the cache's weight budget.

Coordinates are world blocks, including negatives. Snapshot storage is X-major
(`localX * 16 + localZ`), distinct from image row order. `containsBlock` checks the
chunk rectangle; `inBounds` also checks Earth coverage. Invalid terrain/bed reads
return `EarthGenConfig.MIN_Y - 1`; public scalar methods retain their established
fallback. Check validity rather than interpreting sentinels as observations.
`terrainY` is accepted refined height, despite the historical snapshot field name
`rawTerrainY`; it is not decoded source elevation.

`MappedWaterPolicy` shares surface arithmetic and placement eligibility with
Minecraft adapters. `TerrainChunkView.mappedInlandWaterY` applies coverage,
feature state and water kind once for the shared candidate decision. Minecraft's
inland-water passes bind one view per chunk per pass. Preview and diagnostic
readers use the same method. The biome encoder resolves the first selected
column in each horizontal 4×4 quart and reuses that registry ID within the
quart. It preserves unselected columns and sorted dictionary order.
Terrain fixes belong upstream in production sampling,
refinement or water analysis, with fixtures. Consumers should not reconstruct
those algorithms or substitute the pre-refinement `EarthSamplingFacade` result.
Minecraft adapters retain block writes, carving, collision checks, biome holders
and ticking. The public integration API is unchanged.

Required elevation failure throws. Missing required seasonal-water support can
disable snapshot inland analysis while retaining valid fallback terrain.
Completeness describes required halo/lake inputs; availability and pixel-known
flags retain finer uncertainty. Disabled inland water needs no water input:
completeness is true, while default availability/known flags prove no tile read.

## Preview bundle contract

JSON entry points carry `schemaVersion: 1`, `kind` and ID. Seeds remain signed
64-bit decimal **strings**. Bounds are half-open, X east/Z south, with floor
division for negative chunks. Projection uses production `EarthProjection`.
Geographic bounds are west, south, east, north; requested/scored and outward
chunk-aligned working bounds are separate.

New requests use `generationMode: dense-block-columns-v1`; regional native grids
use spacing one and `storagePolicy: tiled-block-columns-v1`. Sampling consumes
production 16×16 snapshots without creating Minecraft chunks or a world.
`overviewGrid` and `overviewMinimumSpacing` describe only the bounded static
presentation, capped at 1,048,576 pixels. Native planes and pyramid levels stream
through bounded tiles, using NumPy for array processing. Large regions do not
allocate a full native raster. Older sampled bundles retain their mode and gaps.

`samplePercent` defaults to 100; `samplingSeed` retains the signed world seed as a
decimal string. Lower percentages select block columns deterministically within
each virtual chunk, with the same mask on retry and at every zoom. Grid spacing
stays one; unselected entries retain validity zero. Coarse partially sampled
products normalize observed support and report an estimate rather than measured
block-area coverage. An observed chunk still needs its whole snapshot.

For historical spacing S, global sample column u is
`min(maxXExclusive - 1, minX + u*S + floor(S/2))`; rows use the same Z rule.
Width/height use ceiling division. A regional `globalGrid` anchors all tile
`sampleWindow` offsets once. Physical boundary owners are clipped, empty owners
omitted, and each planned sample has exactly one owner.

```text
request.json                        original invocation and scenario digest
plan.json                           immutable inputs, grid, policies and code identity
inputs/                             scenario, preset, effective settings and inventories
tiles/<id>/<attempt>/tile.json      complete numeric receipt
tiles/<id>/<attempt>/*.bin.gz       lossless fields and validity masks
worker-result.json                  worker outcome (single scene)
preview.json                       published coverage index
status.json                        controller outcome
images/, report.html               derived maps and viewer
```

Regional roots use kind `preview-regional-plan` for `plan.json` and
`preview-regional` for `preview.json`. Each `tiles/<id>/attempt-<id>/` contains
one single-scene request/result/numeric tree. `batches/<id>/` retains batch
requests and clocks; `renders/<id>/` holds derived generations. Index updates
and overview publication are atomic. Completed numeric attempts are immutable;
downstream analyses pin the exact index digest and referenced receipts.

Generation trusts Java producer receipts rather than running full Python
payload validation. Python ingests completion metadata, checkpoints progress and
reads numeric data needed for presentation; it does not hash/decode all planes
as an integrity audit. Java correctness remains covered by tests. Explicit
offline readers retain strict receipt/payload verification. Neither producer
completion nor an integrity audit establishes geographic truth; the separate
`verify` command launches Minecraft only for selected block observations.

References use contained relative POSIX paths and compressed-file SHA-256.
Explicit offline readers reject escapes/aliases, duplicate JSON keys, invalid enums, nonfinite
numbers, mismatched lengths and malformed numeric values. One gzip stream per
plane stores image row-major `v*width+u` values. `VerifiedPlane.iter_values()`
checks bounded decompression, length, CRC and digest. Offline renderers verify
effective settings before choosing scales; generation uses the Java producer's
retained settings directly.

`VerifiedPlane.read_array()` returns a read-only NumPy view after checking
the entire gzip member. Verification reuses up to 16 decoded planes within
one tile and releases them before the next. Coordinate lookup shares sorted
column intervals between rows with identical ownership. The `image` command
uses this index for relief neighbors. It processes one verified tile slice at a
time, with the same native colors and reduction rules as regional publication.
Only the output grid is allocated per layer. This keeps a regional crop independent
of the original overview resolution and the viewer cache.

| Field | Encoding/meaning |
| --- | --- |
| `terrainY`, `effectiveSolidTopY` | Little-endian signed int32, block Y |
| `inlandWaterY`, `mappedWaterSurfaceY` | int32 applicable inland/combined candidate head |
| `oceanMask`, `inlandWaterInterior` | uint8 accepted classification/eligibility |
| `waterBodyKind` | uint8 codes NONE=0, LAKE=1, RIVER=2 |
| `waterDataComplete`, `inlandWaterEnabled` | uint8 snapshot support and feature state |
| `sourceWaterDataAvailable`, `sourceWaterPixelKnown` | uint8 retained source support |
| `columnValid`, head validity planes | uint8 validity: 0 unobserved, 1 valid, 2 inapplicable |
| Optional `biomeId`, `biomeIdValid` | uint32 dictionary index plus uint8 validity |

Receipts retain type, units, `[height,width]`, decoded byte count, digest, path
and validity reference. Payload under validity 0/2 is ignored. Biome dictionaries
contain unique namespaced registry IDs; compare decoded names, not dictionary
order. Surface sampling policy, registry and resolved mapping/resource identities
are explicit. Model validity and degraded input support remain separate.

Viewer pyramids use fixed native block positions. Dense topography accumulates
original premultiplied colors and areas before any threshold, then blends
adjacent levels at fractional zoom. Native magnification uses nearest pixels.
Categorical water remains strict majority above 50%, ties land, with physical
clipped-edge weights. The denominator is actual block area at full sampling or
observed sample support for a partial estimate. Missing observations stay
explicit. Neither product uses recursive class votes or chooses another model
column. Historical coarse data cannot establish within-cell water area.

Each changed owner contributes one signed delta to each ancestor level; shared
ancestors are updated once per owner. Standalone and coarse renderers share
immutable raster inputs within one selected layer set and release them afterward.
Height grayscale uses the mountain-capped range recorded in its legend in both
standalone and tiled maps. Derived cache policy changes require a fresh output.

Numeric assets stitch native owner windows into aligned 128×128 chunks, encoded
as deterministic gzip JSON/base64 callbacks for local `file://` loading. One
script/decompression runs at a time, bounded to 8 MiB compressed and inflated;
the original uncompressed callback remains readable. Spatial buckets locate
chunks, and owner IDs select the exact retained evidence for a block. Sparse PNG
inventories preserve missing coverage. A 64-image cache and bounded viewport
surfaces permit deterministic zoom levels without cache-driven coarsening.
While a chunk is incomplete, the disposable SQLite cache stores compressed
integer arrays and metadata. This avoids parsing and regenerating viewer JSON
for every contributing tile. Completed chunks and published callbacks retain
the existing format. Earlier gzip JSON cache entries remain readable.

New producers retain `sourceQuality` references to generation and optional replay
inventories. Scope is `conservative-batch`; `perTileEqualitySupported` and
`reconstructsBytes` are false. Regional readers allow differing versions of the
derived recovery-registry lookup cache, whose contents grow with lookup history.
Its provenance and inventory receipt checks remain intact; geographic inputs and
configuration bytes still require matching versions. Controlled comparisons and
parity retain conservative cache identity checks.
Code identity includes actual source changes;
URLs, branch names and provider configuration are insufficient source identity.
Regional resume uses `preview-production-v2`: production/preview Java, the Python
package and viewer assets, datapacks, Gradle inputs/wrapper and `pyproject.toml`,
excluding documentation and tests. A source edit during execution prevents
publication. Older receipts retain their recorded policies; readers do not
silently upgrade their identity scope.


Preview timing uses monotonic clocks and is emitted for every invocation in
`timings.json`, with a compact CLI summary and phase table in map reports. Python
and nested Java measurements remain separate. Elapsed phases may overlap. Python
phase CPU measures the calling thread; Java phase CPU measures the whole JVM,
including its worker threads. Process totals remain separate. Neither
measurement is a correctness check or an estimate of geographic coverage.

Comparison bundles pin both parents and store signed int64 `after-before` deltas,
uint32 directional transition dictionaries and uint8 validity. Int64 avoids
int32 subtraction overflow. Four-connected changed regions cross verified tile
seams; IDs derive from field and ordered global row spans. Measurements preserve
unchanged pairs and explicit exclusions. See [analysis](analysis.md).

## Runtime isolation and ownership

The CLI launches subprocesses using argument lists and propagates failures.
Normal console output keeps outcomes, warnings and crashes; debug streams full
diagnostics. Full Gradle logs remain under
`build/visual-test-config/command-logs/`. JSON queries emit one object on stdout
and operational messages on stderr.

`common/src/preview/` contains standalone workers and optional source observers.
Terrain-only workers discover Minecraft version metadata without bootstrapping
its registries. Requested biome layers initialize the real registries and retain
their resource identities; terrain sampling uses the same production services.
`scripts/visualtest/java/` contains shared test-tool helpers. Fabric's
`serverVisualTest` source set contains server observers, with an explicit set of
server-safe helpers from `gametest`. The graphical GameTest source set and its
client-only tests stay disabled on Minecraft 1.21.1. The dedicated launcher selects `nogui`, headless AWT and no Xvfb, excludes
client GameTest dependencies and checks classes for client references. Test tools,
Squaremap and observers are excluded from distributed mod JARs. Normal gameplay
installs no provenance collector or visual observer.

The test-only `terrarium-visual-observer` entrypoint supports bounded
`beforeWorldLoad` and server-thread `afterFull` observations. Selected probes share
`server-post-tick-after-full-v1` while FULL generation tickets remain held.
Snapshots copy observed values before later encoding, maps, save and shutdown.
Source generation inventories freeze before model-reference reads; the two
inventories and clocks remain separate. Finalizers verify process exit, normal
save/closure, saved settings and outcome receipts. A retained observation does
not erase a later failure.

Plans and exclusive owner locks protect resumable output. Cleanup applies only
to newly owned runtimes after verified publication and normal closure. Existing
evidence, failed attempts and unverifiable publications stay intact. Publication
budgets, ownership and schema checks are part of correctness, not optional
presentation. Keep missing observations explicit throughout readers and reports.

Regional controllers hold the `<output>/.controller.lock` OS lease for their
whole invocation. Single-scene and regional Java workers hold
`<runtime-data>/worker.lock` through shutdown and terminal publication.
Batch tokens bind requests to the held controller lease;
PIDs are diagnostic only. The OS releases leases on exit or crash, while their
files persist. Leave these files in place. Abandoned `.run.lock` JSON is archived
after acquiring the controller lease; incomplete attempts still require an
explicit retry.

Preview execution settings are independent of the terrain model. One `workers`
count (1–32, default one) sets both snapshot and geographic I/O pools. New plans
record `workers`, `sourceCacheMb` and `keepSourceCache`. Historical `ioWorkers`
values are a fallback only when `workers` is absent; explicit execution settings
win without rewriting stored plans or receipts. Missing cache settings default
to 256 MiB and cleanup enabled. Worker overrides remain in memory rather than
changing retained production configuration bytes. The worker bounds its isolated download cache after completed tiles.
After launcher exit, Python holds the runtime lease while checking the owner
marker and removing known downloads, unless retention was requested. A held lease
or a missing legacy lease file defers cleanup. Foreign owners, redirects,
unknown files and shared caches are preserved. Numeric planes,
configuration, receipts and source identities are retained independently; source
hashes do not recreate removed downloads.

Keep commands thin, readers responsible for schema/receipt validation, algorithms
focused on validated values and presentation independent of producers. Lifecycle
code owns processes, locks and publication order. Aim for modules below 500 lines;
the layout check enforces a 700-line ceiling for maintained Python, including
tests. Import concrete owners through `visualtest.*` or package-relative imports,
and patch those owners in tests. Avoid forwarding facades and library import-path
mutation.

## Compatibility and checks

Use `visualtest status` before runtime work. It writes
`fabric/build/reports/visualtest/support.json` and reports actual/validated
versions, supported/enabled policy, reason, configured source sets/backends and
separate preview support. `:common:javaPreviewStatus` reports the worker alone.
Read the current successful result; stale files are not a fresh compatibility
decision.

`visualTests=auto|false|true` is enforced before version-specific configuration.
Disabled builds omit visual/preview source sets and their dependencies/tests,
including stale compiled visual tests. Explicit requests fail clearly, including
aliases, transitive requests and dry runs. Unrelated production tasks remain
available. Another Minecraft version needs an implemented and validated backend;
a flag does not change mappings, APIs or datapack formats.

From the activated [`.venv`](README.md#set-up-once):

```console
visualtest check --group lint
visualtest check --group python
visualtest check --group powershell
visualtest check --group gradle
```

The default runs all groups. Lint runs Ruff linting and `format --check` across
`scripts/` and `tools/`; Pyright checks maintained runtime packages and selected
maintenance/validation tools, excluding tests and optional native GIS builders.
Root `pyproject.toml` defines both. The Python group runs unittest fixtures,
including package-layout checks. PowerShell checks need `pwsh`. Gradle script
checks need Java, disable the visual backend and create no world. Enabled
`:common:test` and `:fabric:test`
exercise production sampling, worker and observer fixtures. A disabled suite is
not runtime acceptance.

Native GIS builders have separate optional
[tool requirements](../../tools/README.md); visualtest does not need them.

Optional viewer browser acceptance uses its separate development requirements:

```console
python -m pip install -r scripts/visualtest/requirements-browser.txt
python -m playwright install chromium
python scripts/visualtest/tests/check_map_viewer_browser.py --fixture-dir "documentation/visualtest/evidence/viewer fixture" --output documentation/visualtest/evidence/viewer-check.json
```

Use fresh paths. `--report FILE` checks an existing report;
`--browser-executable FILE` selects an installed Chromium. Linux CI uses
`playwright install --with-deps --only-shell chromium`. The checker tests `file://` reports,
navigation, numeric values, bounded caches and static views, rejecting remote
requests and script errors. Browser downloads are test setup, not report usage.

The [verification workflow](../../.github/workflows/visualtest-verification.yml)
uses one Ubuntu job with Python 3.12 and Java 21. On pull requests it selects
the offline suite, browser checks and Gradle tests from the files changed
across the PR. Relevant pushes to `main` and `mc-1.21.11` run the full job.
Manual runs default to the full job. Select `windows` to run just the Python
and PowerShell checks on Windows.

These synthetic checks run without accepting the EULA or accessing geographic
services. Inspect the job steps and receipts before claiming CI passed. The private
`tests/check_verification_server.py` helper explicitly launches a fresh server
for synthetic observer lifecycle acceptance; it needs a retained preview, bounded
selection and accepted EULA and cannot establish a scientific terrain conclusion.

## Validation scope

Historical Windows acceptance below used Java 22.0.1 and Python 3.12 on
**Minecraft 1.21.11**. Those observations do not validate the 1.21.1 port. The table preserves the material limits of those retained observations;
it is not a claim that the current checkout reran every pilot.

| Area | Recorded runtime evidence and remaining limits |
| --- | --- |
| Headless Squaremap | Windows 128×128 Gibraltar map, 144 FULL chunks including halo, verified compact export/cleanup/resume; Linux display-free launch and matched client/server comparison pending |
| Standalone/regional preview | Windows sampling, biomes, cold/warm numeric equality and single/split/resumed tile equality; Arctic water support remained degraded |
| Offline maps/queries/comparisons | Windows numeric and local-browser checks plus synthetic fixtures; source attribution can remain descriptive |
| Verification lifecycle | Windows combined synthetic observers and retained observer/shutdown failure paths |
| Caves | Windows capture of 2,949,120 voxels; bounded search remained incomplete at unobserved edges; positive paths established by fixtures |
| Aquifers | Windows two-world controlled smoke experiment; timing/causal limits remain |
| Vegetation | Windows forest window; aquatic, snow, unknown-ground and overlap cases established by fixtures |
| Structures | Windows completed empty census; nonzero starts, crossing boxes and censoring established by fixtures |
| Timed fluids | Windows 256-column, one-tick unchanged source window with 98,304 resolved voxel pairs; longer/nonzero transitions established by fixtures |
| Water placement | Windows inland-water capture/accounting; independent generation-version identity remains unavailable |
| Preview parity | Windows 256 points/1,792 exact model comparisons, but incomparable source/code identity; a real controlled strict pass remains pending |

**Linux generated-world and standalone-worker runtime acceptance remain pending.**
Configured Ubuntu CI and passing synthetic fixtures do not establish that runtime
result. Local raw logs/receipts remain under ignored `evidence/`; preserve their
original outcomes. Historical policies and failed attempts must not be relabeled
as current passes.
