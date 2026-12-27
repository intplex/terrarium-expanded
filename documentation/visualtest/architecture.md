# Architecture and maintenance

The framework has three execution paths sharing production Earth sampling.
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
    A --> J[Graphical client for camera requests]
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
Minecraft adapters. Terrain fixes belong upstream in production sampling,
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

At spacing S, global sample column u is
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
preview.json                       independently verified published index
status.json                        controller outcome
images/, report.html               derived maps and viewer
```

Regional roots use kind `preview-regional-plan` for `plan.json` and
`preview-regional` for `preview.json`. Each `tiles/<id>/attempt-<id>/` contains
one single-scene request/result/numeric tree. `batches/<id>/` retains batch
requests and clocks; `renders/<id>/` holds derived generations. Index updates
and overview publication are atomic. Completed numeric attempts are immutable;
downstream analyses pin the exact index digest and referenced receipts.

References use contained relative POSIX paths and compressed-file SHA-256.
Readers reject escapes/aliases, duplicate JSON keys, invalid enums, nonfinite
numbers, mismatched lengths and malformed numeric values. One gzip stream per
plane stores image row-major `v*width+u` values. `VerifiedPlane.iter_values()`
checks bounded decompression, length, CRC and digest. Effective settings are
verified before a renderer chooses scales.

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

New producers retain `sourceQuality` references to generation and optional replay
inventories. Scope is `conservative-batch`; `perTileEqualitySupported` and
`reconstructsBytes` are false. Code identity includes actual source changes;
URLs, branch names and provider configuration are insufficient source identity.
Regional resume uses `preview-production-v2`: production/preview Java, the Python
package and viewer assets, datapacks, Gradle inputs/wrapper and `pyproject.toml`,
excluding documentation and tests. A source edit during execution prevents
publication. Older receipts retain their recorded policies; readers do not
silently upgrade their identity scope.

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
`scripts/visualtest/java/` contains shared test-tool helpers. Fabric's
`serverVisualTest` source set contains server observers, with an explicit set of
server-safe helpers from `gametest`; the graphical source set contains camera
work. The dedicated launcher selects `nogui`, headless AWT and no Xvfb, excludes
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
`playwright install --with-deps chromium`. The checker tests `file://` reports,
navigation, numeric values, bounded caches and static views, rejecting remote
requests and script errors. Browser downloads are test setup, not report usage.

The [Python/Java verification workflow](../../.github/workflows/visualtest-verification.yml)
and [viewer workflow](../../.github/workflows/visualtest-viewer.yml) run synthetic
checks without accepting the EULA or accessing geographic services. Inspect actual
job receipts before claiming CI passed. The private
`tests/check_verification_server.py` helper explicitly launches a fresh server
for synthetic observer lifecycle acceptance; it needs a retained preview, bounded
selection and accepted EULA and cannot establish a scientific terrain conclusion.

## Validation scope

Historical Windows acceptance used Java 22.0.1 and Python 3.12 on the supported
profile. The table preserves the material limits of those retained observations;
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
