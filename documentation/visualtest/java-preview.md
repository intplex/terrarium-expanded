# Standalone numeric terrain preview

Use `preview` to sample production Earth terrain without a Minecraft client,
server, game loop or saved world. Java loads Minecraft libraries and bootstrap
registries, then calls the same read-only terrain snapshots as generation.
This produces model values for terrain and mapped water. It does not observe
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

Each scene is limited to 512 blocks per axis. `--blocks-per-pixel` accepts 1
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

This milestone provides numeric bundles and a renderer extension interface.
Map images, layer implementations, regional resume and strict source identity
comparison are delivered by the later expansion plans. An unavailable requested
layer fails before sampling; it never starts another producer.

See the [bundle contract](../visualtest-expansion/contract.md) and
[shared sampling boundary](shared-terrain-sampling.md) for field semantics.

## Bundle v1 for consumers

Every JSON entry point contains `schemaVersion: 1`, `kind` and `id`. Receipts use
relative POSIX `path` plus compressed-file `sha256` references under the bundle
root. Redirected paths, aliases, malformed enums, duplicate JSON keys and
nonfinite numbers are rejected. `preview_bundle.read_preview(Path(...))` returns
the verified index and a `VerifiedTile`; each `VerifiedPlane.iter_values()` streams
integers with bounded gzip decompression, exact length, CRC and hash checks.

| File | Kind and required content |
| --- | --- |
| `request.json` | `preview-request`: absolute worker arguments, scenario digest, spacing, optional bounds and source identity |
| `plan.json` | `preview-plan`: frozen request/scenario references, seed, requested bounds, grid policy, tile ID, layers and code identity |
| `inputs/scenario.json` | Exact original scenario bytes, retaining its existing scenario schema |
| `inputs/resolved-preset.json` | Exact supplied preset bytes, or recursively resolved server-earth JSON, retaining the player schema |
| `inputs/effective-settings.json` | `preview-effective-settings`: explicit decoded defaults, effective height cap, requested/effective integration and unexecuted evidence components |
| `inputs/input-inventory.json` | `preview-input-inventory`: JVM/Minecraft versions, pack priority/hashes, retained registry resources, isolated cache files/config and source identity scope |
| `tiles/0000/attempt-1/tile.json` | `preview-tile`: complete status, scored `blockBounds`, `grid`, `fields`, `statistics`, timing and source-support interpretation |
| `worker-result.json` | `preview-worker-result`: complete/failed status, verified tile/input references, counts, timing and retained bytes; failure includes its error |
| `preview.json` | `preview`: independently verified index, parent references, seed, effective bounds/grid/statistics, component outcomes and measured clocks |
| `status.json` | `preview-status`: CLI outcome, child exit status and wall time; a failed attempt has no published index |

Tile `grid` records width, height, `blocksPerPixel`, `anchorX`, `anchorZ`,
`sampleRule: clamped-cell-centre-v1` and `rowOrder: z-south-x-east`. Each field
records `type` (`int32` or `uint8`), `units`, `[height,width]` shape,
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

Source identity includes Git commit, dirty state and a digest of actual tracked
and nonignored source bytes, including local changes. Missing Git identity is
explicit. The output directory is excluded from that digest. Changes to the
source tree, scenario, request or plan during execution prevent publication.
Cache inventory certifies the retained bytes after sampling; per-column input
usage and recovery attribution await plan 07. Published attempts stay immutable.
