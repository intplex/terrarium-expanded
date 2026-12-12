# Stage 2 implementation handoff

The local scenario runner is implemented and **Stage 2's exit gate passed on December 11, 2026 (America/Halifax)**. The reviewed bundles below include bundled defaults, edited player packs, three geographic scenes, a precise negative-setup case, and a matching warm repeat. A deliberate generation timeout also verified failure retention. Run directory timestamps use UTC, so these local evening runs have December 12 prefixes. No terrain or image baseline is approved.

Stage 1's accepted evidence remains in [its handoff](01-foundation-handoff.md). Stage 2 reuses the same official Fabric client GameTest, safe fresh-world destination, pinned Minecraft 1.21.11 runtime and vanilla Earth generator. Stages 3 and 4 remain separate work.

## Run one scenario

From the repository root in PowerShell:

```powershell
.\scripts\region-review.ps1 bundled-defaults
.\scripts\region-review.ps1 edited-vanilla
.\scripts\region-review.ps1 gibraltar-z10-vanilla
.\scripts\region-review.ps1 lake-como-z10-vanilla
.\scripts\region-review.ps1 grand-canyon-z10-vanilla
.\scripts\region-review.ps1 invalid-player-option
```

The [launcher](../../scripts/region-review.ps1) accepts a catalogue filename with or without `.json`, or an existing scenario path:

```powershell
.\scripts\region-review.ps1 -Scenario 'C:\terrain-investigations\my-scenario.json'
```

Use Java 21 or newer, a graphical desktop and an **already accepted** Minecraft EULA file. The launcher defaults to the test-only acceptance file `build/visual-test-config/eula.txt` used by Stage 1. Supply another accepted file with `-EulaFile 'C:\path\eula.txt'`. The runner copies the file; it does not accept the EULA itself. Files under `build` are removed by a normal Gradle `clean`, so retain valuable evidence before cleaning.

Optional launcher arguments are `-JavaHome`, `-GradleUserHome` and `-Offline`. It can use a suitable JDK on `PATH` when inherited `JAVA_HOME` is too old, and restores the previous environment on exit. A workstation with cached Gradle dependencies can use:

```powershell
.\scripts\region-review.ps1 bundled-defaults -GradleUserHome 'C:\Users\Emu\.gradle' -Offline
```

`-Offline` is Gradle's dependency-resolution mode. **It does not disable Minecraft tile-network access.** Scenarios use normal online tile services and valid cached bytes in `online-cache` mode.

The equivalent direct task is:

```powershell
.\gradlew.bat --console=plain --no-problems-report :fabric:regionReview '-PregionScenario=fabric/src/gametest/resources/scenarios/bundled-defaults.json' '-PvisualTestEulaFile=build/visual-test-config/eula.txt'
```

The original `:fabric:runClientGameTest` foundation invocation remains available when `regionScenario` is absent. Region seeds come from scenario JSON; edit its `seed` string instead of using the foundation-only `visualTestSeed` property. Every invocation creates a new `build/visual-tests/<UTC timestamp>-<UUID>/` directory. Neither command reopens an earlier save.

## Scenario and player-setting contracts

The canonical input is [scenario.schema.json](../../fabric/src/gametest/resources/scenario.schema.json); [ScenarioDefinition](../../fabric/src/gametest/java/com/github/intplex/visualtest/ScenarioDefinition.java) also enforces its cross-field constraints and the shipped [player schema](../../datapacks/server-earth/schema/earth-world-preset.schema.json).

- `schemaVersion` is `1`; `id` is stable; `seed` is a signed 64-bit **decimal string**, including values beyond JavaScript's exact integer range. Requested, actual and saved seeds remain strings in evidence.
- `settings.base=bundled` reads the real production resource, forbids preset overrides and installs no replacement Earth preset. The original `auto` integration is preserved, while runtime checks require vanilla biome IDs and a clean core mod inventory.
- `settings.base=server-earth` copies the complete actual starter pack and recursively merges `presetOverrides` only into the overworld `biome_source`. Nether, End and other wrapper fields survive. Customized profiles require `biome_integration=vanilla`.
- `settings.presetFile` is a complete scenario-relative player preset. It excludes `base` and `presetOverrides`; the source bytes are preserved and copied into an editable starter-pack copy.
- `additionalDatapacks` accepts scenario-relative folder or ZIP packs with stable IDs and metadata compatible with data pack format 94.1. The runner restricts these packs to the vanilla height and resource-priority testing scope. Production schema support for other biome integrations does not make them supported runner requests.
- `datapackOrder`, when supplied, lists **every installed runner pack ID once**, from lower to higher priority. For `server-earth` and `presetFile` modes this includes the implicit `server-earth` ID: for example `["server-earth", "height-test"]`. Without an explicit order, the starter copy precedes additional packs in declaration order. Required built-in packs are retained; actual selected player-pack order is checked after creation.
- `expectedStartupFailure` declares `stage: "schema"`, a recognized configuration `code`, and a nonempty literal `messageContains` discriminator. The negative scenario passes only when that configuration error matches. An unrelated crash, successful normal world or missing screenshot cannot satisfy it.

The runner loads player packs using the world-creation screen's real datapack selection and registry reload before selecting the Earth preset and finalizing level data. It verifies the winning complete Earth resource, active generator IDs, decoded profile, integration, exact seed, dimension limits and generated vanilla biome IDs. After normal save and close it reads `level.dat` independently to verify the seed, Earth profile, complete dimension settings and saved pack configuration. Saved `auto` and explicit `vanilla` remain distinct.

The pinned official dedicated-server builder deletes its fresh target before the settings callback, and its `onCreate` mixin writes `level.dat` while skipping vanilla's normal datapack copy. The adapter therefore copies the already archived packs into the new owned save during that callback, after the UI registry reload and before server startup. A separate containment check requires the destination still to be absent. The editable archive remains outside the cleared save. Actual installed pack bytes, winning resources, live pack order and saved pack order are all checked; a decoded profile alone is insufficient proof that the server loaded its packs.

## Coordinates, generation and captures

[RegionBounds](../../fabric/src/gametest/java/com/github/intplex/visualtest/RegionBounds.java) defines half-open interior block bounds:

```text
[minX,maxXExclusive) × [minZ,maxZExclusive)
pixel(u,v) = world column(minX+u,minZ+v)
east = +X; south = +Z; north = top
```

A geographic center uses production projection helpers at the active Earth zoom. Its containing chunk uses mathematical floor division, including negative coordinates. For width `w`, `minChunkX = centerChunkX - floor(w/2)`, with the equivalent Z rule. Evidence retains the projected anchor, exact rectangle, center and centering offsets. `region.blockBounds` alternatively supplies `minX`, `minZ`, `maxXExclusive`, `maxZExclusive`; nonaligned edges request all containing chunks.

The initial scenes use 16 × 16 interior chunks and a two-chunk halo: 256 interior chunks and 400 declared requests. Inputs are bounded to 32 chunks or 512 interior columns per axis, halo 0–8 chunks and concurrency 1–8. Two halo chunks are a workload choice; edge independence has not been demonstrated.

`sequential` uses an ascending Z-major/X-minor scan with one outstanding declared request. `reversed` is its exact reversal. `bounded-parallel` submits that ascending scan in bounded batches, defaulting to four requests. Tickets are added with each batch and retained through capture/save. The framework advances ticks while futures finish; it never blocks the server thread waiting for work that needs that thread. Vanilla startup searches, neighboring dependencies and client view distance can generate chunks beyond the declared requests, so the concurrency setting is a bound on runner submissions rather than all Minecraft generation work.

Generation evidence records exact interior/halo bounds, order, concurrency, start/end server ticks, duration, per-chunk FULL/failure state and completion totals. The runner does not replace failed Earth data with fabricated terrain.

Optional `deadlines.generationTicks` and `deadlines.renderTicks` bound framework waits. The Gradle game task also has an independent fifteen-minute wall-clock limit; scenario tick deadlines cannot extend it. Termination remains an infrastructure failure/incomplete result, never a terrain pass.

Captures use the official client pose, chunk-download/render waits, window resizing and screenshot helpers. Each capture supplies an absolute `y` or a `surfaceOffset` above its center column's actual world surface. Initial scenes request a 1600 × 900 overhead view and a 1280 × 720 oblique view. Captures retain actual pose/framebuffer dimensions, readiness observations, ticks, PNG dimensions and SHA-256.

An overhead Minecraft screenshot is a perspective view of part of the scene. It does not establish coverage of the full 256 × 256 region. Stage 3 adds the matched north-up regional map, block-derived diagnostics and report.

## Retained bundle and result interpretation

All evidence belongs to the unique run directory. The official builder's destructive fresh-creation path is restricted to its new `runtime/earth-world` child; editable packs and evidence are staged elsewhere first.

| Path below the run directory | Contract |
| --- | --- |
| `scenario.json` | Original request bytes; schema version and seed string retained. |
| `manifest.json` | Run/code/runtime identity, settings, active/saved world observations, region, cache provenance, captures, comparability and artifact inventory. |
| `results.json` | `passed`, `failed`, `incomplete` or `unsupported`; assertions with expected/observed values and evidence; explicit failure details/category. |
| `configuration/resolved-earth-preset.json` | Complete resolved winning Earth preset. |
| `configuration/source-identity.json` | Original and staged pack identities/hashes/order and winning preset source. |
| `configuration/datapack/` | Editable actual starter/player pack and retained declared test packs. |
| `configuration/scenario-catalogue.json`, `configuration/player-option-coverage.json` | Catalogue and schema-derived coverage ledger with setup and behavior coverage kept separate. |
| `captures/<id>.png`, `captures/<id>.json` | Real official framebuffer image, pose, readiness, dimensions, tick and hash. |
| `cache-session.json` | Conservative source-isolated cache snapshot before/after the run, restore source and hashes. |
| `launch.json`, `launch-status.json`, `logs/`, `crash-reports/` | Host/framework/runtime evidence, including startup or premature termination. |
| `runtime/earth-world/` | Retained actual save; failed runs can retain a partial save. |

A successful ordinary run requires `results.json` to say `passed` **and** `launch-status.json` to say `success`. A screenshot can exist in a failed run. Expected schema-failure scenarios have their matching assertion and intentionally produce no world or image. They are setup tests, not terrain observations.

Results reserve failure categories `terrain`, `configuration`, `infrastructure` and `capture`. Current Stage 2 checks exercise configuration, infrastructure and capture outcomes; terrain quality thresholds belong to subsequent measured evidence. Baseline comparison stays `not-requested`. A request outside the vanilla suite is `unsupported`, not evidence that production rejects that setting. A process that exits before finalization cannot become a pass.

Manifest schema version 1 is the Stage 2 extension point. Existing identity, settings, bounds and result fields must be preserved by Stage 3; incompatible changes require a version change. Artifact inventories hash retained files outside `runtime/`, omit the self-referential manifest/results hashes, and are refreshed by the Gradle finalizer after the JVM closes so final logs are covered. Runtime/world/cache identities have their own evidence. File presence and a hash do not establish that the owning stage passed.

## Cache reuse and repeat comparability

The shared local cache is `build/visual-test-cache/<source-identity>/`. Source identity comes from normalized terrain, ecoregion and surface-water endpoints. Snapshots preserve tile bytes, known-missing markers and recovery dependencies; hashes are checked before a completed shared snapshot is restored. Compatible completed Stage 1 caches can seed the first run. Earlier run directories are retained.

The manifest labels cache evidence conservatively. It includes restored, prefetched, startup and recovery files; it does not claim an exact list of consumed tiles, request counts or acquisition times. A snapshot hash change makes repeat inputs nonidentical even when the same scenario was supplied. A larger cache can also prevent a conservative identity match despite unchanged consumed inputs.

Comparability records same seed/profile, structures, bounds/halo, packs and their order/content, actual runtime/resource bytes, dimension limits and conservative cache-file hashes. Matching prior passed runs are recorded; this is input comparability evidence. It neither approves image differences nor proves request-order independence. No baseline is automatically accepted.

## Catalogue, coverage and remaining stage boundaries

[scenario-catalogue.json](../../fabric/src/gametest/resources/scenario-catalogue.json) preserves all nine gallery anchors, the subsequent discovery scenes and boundary/lifecycle cases. Entries distinguish a specified input from feature bounds needing discovery, and incomplete issue reproduction from verified metadata. The reviewed Grand Canyon rectangle contains a local canyon segment with steep terracotta slopes and a water channel; entire-canyon alignment and precise geographic masks remain unverified. Gibraltar's center capture shows open water and submerged vegetation; Como shows forested slopes and water. Their complete geographic outlines still need Stage 3 maps. The Canadian coast and ocean-monument leads are not exact reproductions of issues #7 and #6.

[player-option-coverage.json](../../fabric/src/gametest/resources/player-option-coverage.json) is derived from every leaf option in the shipped player schema and records the schema hash. The broader value/combinations matrix remains incomplete; active/saved setup checks do not prove behavior. Later measurements cover water, caves, materials, structures, mode mappings and boundary continuity. Same-test reopening, preset-edit persistence and controlled terrain-order comparisons remain named cases rather than completed coverage.

Stage 3 receives the runner, schema, manifest/results, retained settings, exact bounds and successful run bundles. Squaremap, numeric rasters, terrain thresholds and the report are not required for this Stage 2 gate. Stage 4 adds live follow-up captures and focused issue investigations after those observations exist.

## Validation record

Final checks used Java 22.0.1 and this workstation's existing dependency cache:

```powershell
.\gradlew.bat --console=plain --no-problems-report --offline -g C:/Users/Emu/.gradle :fabric:test :common:test :fabric:remapJar
```

Fabric: **45 tests, 0 failures/errors, 3 skipped** because this Windows account cannot create the tested symlinks. Common: **354 tests, 0 failures/errors**, up to date because production generation code did not change. Both production Fabric JARs were inspected: visual-test classes, outage-test classes and the test Mixin configuration are absent. Focused checks cover destination preservation, schema/ledger drift, decimal seed precision, recursive settings, exact expected-error matching, folder/ZIP pack priority, bounds/order, cache source isolation/integrity and generated-mod hash normalization.

The [independent verification record](../../build/visual-test-config/stage2-verification.json) checked every retained artifact hash, PNG signatures/dimensions, compressed `level.dat` seeds/hashes, and the actual Anvil `Status` of all **400 declared chunks in each of seven successful worlds**: **2,800 saved FULL chunks** total. The reviewed worlds retain fourteen official PNGs. Complete Gradle console logs were additionally archived into each acceptance bundle's `logs/gradle-console.log` during this audit; ordinary task finalization retains Minecraft logs and launch status.

| Required evidence | Status / retained run |
| --- | --- |
| Compilation and relevant automated tests | Passed; [final Gradle output](../../build/visual-test-config/final-checks.log). |
| Bundled defaults: active/saved profile and seed, FULL region/halo, captures, save | Passed in [20261212-014102-71ece5e8](../../build/visual-tests/20261212-014102-71ece5e8/) and [repeat 20261212-014429-5583b873](../../build/visual-tests/20261212-014429-5583b873/). Original zoom 8 and `auto`, resolved vanilla; seed string `7123456`. |
| Edited actual player pack: changed setting active/saved | Passed in [20261212-012006-7959e9c5](../../build/visual-tests/20261212-012006-7959e9c5/) and [20261212-013802-43cdd6de](../../build/visual-tests/20261212-013802-43cdd6de/). Zoom 9, explicit `vanilla`, installed pack bytes verified; all 22 ledger options match active/saved values. |
| Gibraltar, Lake Como and verified canyon/mountain bounds | Passed: [Gibraltar](../../build/visual-tests/20261212-012612-93d13273/), [Como](../../build/visual-tests/20261212-013022-c4400061/), [Grand Canyon](../../build/visual-tests/20261212-013331-a9707f13/). Each has 400 saved FULL chunks, two PNGs and retained settings. |
| Expected invalid setup matches its precise configuration failure | Passed in [20261212-013711-fe6da604](../../build/visual-tests/20261212-013711-fe6da604/): exact unknown `inland_water.min_water_month` diagnostic; no world or PNG created. |
| Repeat run reuses valid cache, preserves both runs and records comparability | Passed: `20261212-014429-5583b873` names `20261212-014102-71ece5e8` in `comparability.matchingPriorRuns`. All 4,213 conservative cache-file hashes and the seed/settings/bounds/packs/runtime/resource identity match. No image baseline accepted. |
| Incomplete generation cannot pass | Verified in [20261212-014739-934976d4](../../build/visual-tests/20261212-014739-934976d4/): a 20-tick deadline on 1,296 sequential requests times out at 0 complete; `failed` / `infrastructure`, nonzero launcher exit, retained partial save/settings/logs, no PNG. This is intentionally a failed world run. |
| Final evidence/log hashes and normal launch/shutdown results | Passed for the seven ordinary worlds and precise negative setup; verified artifact inventory and saved chunk/seed evidence in the independent record above. |

Verified half-open interiors (each has a two-chunk halo):

| Scene | X interval | Z interval |
| --- | --- | --- |
| Bundled defaults | `[5904,6160)` | `[-224,32)` |
| Gibraltar | `[-4048,-3792)` | `[-28256,-28000)` |
| Lake Como | `[6464,6720)` | `[-37728,-37472)` |
| Local Grand Canyon segment | `[-81776,-81520)` | `[-28352,-28096)` |

The [Grand Canyon overhead](../../build/visual-tests/20261212-013331-a9707f13/captures/overhead.png) visibly contains canyon slopes and water within these bounds. This is feature-presence review, not a precise geographic shape mask or a full-region raster.

Earlier failed runs remain retained. They exposed an initial test Mixin package conflict, omitted-default codec fields in evidence reading, and the official dedicated builder's missing datapack copy. The checks rejected those runs instead of accepting a matching profile echo or an image alone. The adapter and decoded-profile observations above resolve those findings.
