# Stage 3 — Maps, diagnostic layers, and local review artifacts

Status: **Implemented; Stage 3 exit gate passed on December 11, 2026 (America/Halifax).** Minecraft **1.21.11**, using Fabric's official client GameTest framework. See the [implementation handoff](03-maps-and-artifacts-handoff.md) for commands and verified success/failure bundles, and [artifact contracts](03-artifact-contracts.md) for schemas and sampling policies. The plan below remains the implementation specification.

## Prerequisite and handoff

Complete [Stage 2 — world scenarios and settings](02-world-scenarios.md) before starting this stage. Its exit gate supplies a local `region-review` runner that reads `scenario.json`, loads actual Earth player settings, verifies a vanilla-only generation runtime, generates the scored region plus halo, and records a minimal manifest and initial fixed client captures. [Stage 1](01-minecraft-test-framework.md) has already established the official client GameTest lifecycle and screenshot APIs.

This stage extends that runner with squaremap, block-derived diagnostic layers, numeric measurements, complete `manifest.json` / `results.json`, and an offline local report. Implement these additions in the numbered order below. The live agent request loop and focused investigations of GitHub #6 and #7 are added afterward in [Stage 4](04-implementation-handoff.md); they are not prerequisites for this stage.

## Scope

Generate terrain with Terrarium Expanded and vanilla Minecraft biomes, blocks, fluids, features, and structures. Keep the actual Earth preset and the player options from Stage 2. The generation runtime contains Terrarium, Fabric Loader/API, Architectury, and the test harness. Squaremap is added here as an observation tool; do not install biome, world-generation, structure-spacing, or other terrain-altering addons.

Use Minecraft 1.21.11, Fabric API `0.141.3+1.21.11`, Fabric Loader `0.18.5`, Architectury API `19.0.1`, and Java 21+ from [repository properties](../../gradle.properties). All execution and outputs are local. Continue using normal online tile services and valid cached tiles.

## Implementation order

1. **Adopt the Stage 2 run identity and snapshot.** Reuse its scenario, actual profile/seed, core dependency inventory, resolved interior/halo bounds, and completed chunks. Record extraction and capture tick counts. Do not create another world merely to render the maps.
2. **Integrate squaremap and prove completion.** Add the pinned Fabric mapping tool only to the test runtime, configure a bounded render, and establish both a render-completion condition and a durable PNG-write barrier while the GameTest remains active.
3. **Collect a correctly aligned surface raster.** Decode full-detail map tiles, reject missing coverage, stitch across tile boundaries using floor division, and crop to the Stage 2 interior bounds. Verify orientation and negative coordinates before adding more layers.
4. **Export actual world diagnostics.** Snapshot generated blocks, fluids, biome IDs, and structure starts on the server thread. Encode the defined layers and lossless data off-thread where appropriate. Use the same bounds and documented sampling rules for every layer.
5. **Evaluate measurements and collect fixed screenshots.** Run meaningful scenario assertions against the generated output. Reuse the Stage 1/2 official screenshot and render-wait helpers for the fixed poses declared by the scenario; do not build a screenshot framework.
6. **Finalize a local review bundle.** Write results, inventory, provenance, images, logs, and `report.html` on success and failure. Preserve the save and complete bundle before allowing the test to finish. Demonstrate a readable failed-run report before declaring this stage complete.

```mermaid
flowchart TD
    A[Stage 2 scenario and completed Earth region] --> B[Bounded squaremap render]
    A --> C[Server-thread snapshot of generated state]
    A --> D[Existing fixed client capture helpers]
    B --> E[Render and PNG write barriers]
    E --> F[Stitch and crop surface image]
    C --> G[Diagnostic rasters and lossless measurements]
    D --> H[Framework rendering wait and screenshot]
    F --> I[Results and local report]
    G --> I
    H --> I
    I --> J[Stage 3 exit gate]
    J --> K[Stage 4 agent review and issue investigations]
```

## 1. Snapshot and client rendering policy

Keep the same local Fabric world and client GameTest used by the Stage 2 runner. Preserve the production generator and decoded profile. The framework's consistency defaults must already have been overridden where they conflict with the scenario's actual player settings, including Earth selection and structures.

Read world state through the framework's server context. Retain chunk tickets through extraction and capture; request required neighbors before snapshotting the scored interior. `FULL` is a generation status, not proof that the client has received or rendered those chunks.

Use `runOnClient` / `runOnServer` for state changes, `TestClientWorldContext.waitForChunksDownload(...)` and `waitForChunksRender(...)` for visible terrain readiness, and `ClientGameTestContext.takeScreenshot(...)` for the framebuffer PNG. Continue advancing the controlled game through framework tick/predicate waits while generation, squaremap, network synchronization, and rendering are pending. Do not block the test thread with a host-style wait that leaves those game threads paused. The exact API/module is documented in [Stage 1](01-minecraft-test-framework.md) and the [official client package](https://maven.fabricmc.net/docs/fabric-api-0.141.3%2B1.21.11/net/fabricmc/fabric/api/client/gametest/v1/package-summary.html).

Define a scenario stabilization policy. Fluid ticks, weather, snow, growth, and entities can change a completed world after generation. Record the relevant tick interval and any presentation controls. Do not silently disable caves, vegetation, structures, or other player generation settings to improve image stability. Treat map, data, and client captures as observations with declared tick counts rather than claiming an unobserved perfectly simultaneous snapshot.

## 2. Squaremap integration and completion

### Candidate version and vanilla appearance

The [squaremap v1.3.12 release](https://github.com/jpenilla/squaremap/releases/tag/v1.3.12) includes `squaremap-fabric-mc1.21.11-1.3.12.jar`. Its [versioned README](https://github.com/jpenilla/squaremap/blob/v1.3.12/README.md) describes a vanilla-style top-down 2D browser map. Pin the selected artifact and checksum after the first successful integration run. The release/source checks do not substitute for running it with the actual scenario runner.

[LevelBiomeColorData](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/data/LevelBiomeColorData.java) reads registered grass, foliage, and water colors. [MapWorldInternal](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/data/MapWorldInternal.java) uses Minecraft map colors for ordinary blocks, and [BiomeColors](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/data/BiomeColors.java) handles the relevant vanilla tint sets. Check representative vanilla grass, leaves, water, ice, snow, sand, and exposed stone in the first rendered region.

A color map does not identify a biome reliably. Export actual generated namespaced biome IDs separately and assert that sampled surface IDs use `minecraft:` under this vanilla-only configuration. Record the complete runtime inventory so an unexpected addon cannot quietly change the output. Keep any renderer color overrides explicit and versioned; do not tune them to conceal terrain differences.

### Bounds and configuration

Use a fresh map output directory per run so an old PNG cannot satisfy readiness. Resolve the dimension identifier, normally `minecraft:overworld`, independently from the save folder or `level-name`. The [v1.3.12 map-world parser](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/command/argument/parser/MapWorldParser.java) accepts dimension keys.

Set rectangular visibility limits to the capture area or a recorded padded area that will be cropped. [RectangleShape](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/visibilitylimit/RectangleShape.java) uses inclusive maxima: convert the runner's exclusive maxima to `maxXExclusive - 1` and `maxZExclusive - 1`.

Use the world's actual height. Disable background map updates during the controlled render and remove player/spawn overlays from reference presentation. Record biome tinting, shading, blending, height limits, and effective settings. The pinned [WorldConfig](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/config/WorldConfig.java) supplies the version-specific options; verify the generated configuration during integration.

The [vanilla snapshot provider](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/util/chunksnapshot/VanillaChunkSnapshotProvider.java) reads completed chunks and returns no snapshot for ungenerated positions. Squaremap does not replace the Stage 2 region generator. Transparent pixels must not be mistaken for ocean or valid generated coverage.

### Render and image-write barriers

The versioned [FullRenderCommand](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/command/commands/FullRenderCommand.java) registers `fullrender` with an optional world argument. After enabling the map and its limits, `squaremap fullrender minecraft:overworld` is the integration candidate. Confirm the actual command result and render state.

Accept a map only after all of the following:

1. The render starts for the current run, without a command error or unrelated already-active render.
2. The bounded render finishes with recorded coverage and no unaccounted renderer failure.
3. Pending image writes drain.
4. Every required full-detail tile decodes successfully and contains the expected scored coverage.
5. The final raster is stitched, cropped, and hashed.

[AbstractRender](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/task/render/AbstractRender.java) queues image saves, while [ImageIOExecutor](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/util/ImageIOExecutor.java) writes asynchronously. Render completion is not a PNG-write barrier. Logged exceptions and a terminal progress message must be considered together with coverage and file validation.

The public [MapWorld API](https://github.com/jpenilla/squaremap/blob/v1.3.12/api/src/main/java/xyz/jpenilla/squaremap/api/MapWorld.java) exposes identity and marker layers, not a documented render-completion/PNG-flush future. Isolate necessary pinned-version completion access behind a narrow squaremap collector. Establish a genuine live write barrier in this stage so Stage 4 can inspect completed maps before ending the test. The image executor's bounded five-second shutdown wait alone cannot establish that every required PNG was written; collecting only after shutdown is insufficient for that later live-review use case.

## 3. Raster coordinates and stitching

Carry the resolved Stage 2 interior bounds unchanged into every raw image:

```text
[minX, maxXExclusive) × [minZ, maxZExclusive)
width  = maxXExclusive - minX
height = maxZExclusive - minZ
pixel (u, v) represents block (minX + u, minZ + v)
east is right (+X); south is down (+Z); north is up
```

Preserve raw lossless images at one pixel per column. Put legends, labels, scales, and chunk-grid lines in separate images or report overlays. Interior bounds, generation halo, map tile extent, and a perspective camera's visible footprint are distinct values.

The versioned [Image implementation](https://github.com/jpenilla/squaremap/blob/v1.3.12/common/src/main/java/xyz/jpenilla/squaremap/common/data/Image.java) writes 512×512 PNG tiles. Full detail is under configured `ZOOM_MAX`, not necessarily directory `0`:

```text
regionX = floorDiv(x, 512)
regionZ = floorDiv(z, 512)
tile = <tilesPath>/<ZOOM_MAX>/<regionX>_<regionZ>.png
localU = floorMod(x, 512)
localV = floorMod(z, 512)
```

Resolve `tilesPath` from effective configuration and parse signed integer tile indices. For example, block X=-1 belongs to region -1, local pixel 511. Verify a rectangle crossing zero and a 512-block tile boundary using known corner samples. Do not rotate the north-up raster to match player yaw.

## 4. Diagnostic definitions

Snapshot generated Minecraft state on the appropriate server thread, then encode the immutable snapshot elsewhere if useful. Rendering the input elevation tiles again is a separately named source-reference image, not a generated-world test. Retain integer heights, namespaced IDs, fluid properties, and unresolved values alongside presentation colors.

| Output | Definition and interpretation |
| --- | --- |
| `surface.png` | Squaremap's north-up surface raster. Trees, snow, structures, ice, and water can hide the ground. |
| `visible-height.png` | Highest visible non-air block under a documented predicate; includes canopy and structures. Store voxel Y and fluid presence. |
| `ground-height.png` | Highest accepted ground block after skipping declared vanilla fluids, plants, leaves, logs, and other cover. Record the predicate/version and unresolved columns; structures can still make a bare-ground inference ambiguous. |
| `height-hillshade.png` | Derived from numeric ground heights with fixed light direction, scale, and scenario color limits. Automatic min/max color scaling can conceal changed relief. |
| `surface-water.png` | Exposed surface water after skipping declared vegetation cover, distinguishing open water, waterlogged cover, ice, dry ground, and unresolved columns. Water below a solid roof is not exposed surface water. |
| `water-surface-height.png` | Top voxel Y of each selected exposed water body; retain source/flowing state and fluid amount. Voxel Y alone is not its fractional rendered height. Distinguish ice-covered water. |
| `water-floor-height.png` | First accepted solid floor below the selected surface water run. Record gaps, waterlogged blocks, other fluids, and depth instead of assuming a continuous water column. |
| `surface-biomes.png` | Actual generated biome IDs sampled at groundY+1 on dry land and water-top Y on exposed water, clamped to build limits. Record sampleY per column and use the completed chunk's biome lookup. |
| `chunk-grid.png` | Presentation copy with the real 16-block grid and coordinate labels; never the raw baseline image. |
| `structure-starts.png` | Actual vanilla structure starts and bounds. Retain namespaced type/start coordinates and deduplicate starts; bright surface pixels are not a structure count. |

`WORLD_SURFACE` includes canopy, and `OCEAN_FLOOR` or a motion-blocking heightmap does not automatically remove every tree or structure. Review the ground predicate against representative vanilla blocks and save an `unknownGround` mask. Use null/unknown distinctly from zero Y, dry ground, or an empty biome ID.

Add fixed-Y horizontal cave/air/fluid masks, water intervals per column, and a selected vertical section. These make buried or submerged discontinuities visible while keeping the main regional maps top-down. They supply the evidence Stage 4 needs for issue #7. Retain vanilla ocean-monument structure starts, bounds, and eligibility context for issue #6; Stage 4 defines the investigation footprint and statistical expectations.

Use a stable palette keyed by namespaced vanilla biome ID, persist `biome-palette.json`, and include an ID legend. Store palette and extraction-policy versions in the manifest. Compare actual `minecraft:` IDs rather than assuming similar colors imply the same biome.

## 5. Results, comparisons, and local report

Stage 2 defines `scenario.json` and the minimal run manifest. This stage extends the manifest and defines the artifact/result contracts below; Stage 4 consumes them.

### Artifact inventory and bundle

```text
build/visual-tests/<run-id>/
  scenario.json
  manifest.json
  results.json
  report.html
  images/
    surface.png
    ground-height.png
    surface-water.png
    surface-biomes.png
    chunk-grid.png
    comparison.png              # when an approved comparable baseline exists
  data/
    columns.json.gz             # lossless numeric/ID measurements
    biome-palette.json
    structures.json
    cave-slices/                # selected Y levels and policy metadata
  captures/
    <capture-id>.png
    <capture-id>.json            # actual pose and readiness evidence
  configuration/
    resolved-earth-preset.json
    datapack/
    squaremap/
  logs/
  world/                        # retained safe save, with its actual location recorded
```

Extend `manifest.json` with an inventory whose entries have role, relative path, hash, completeness, sample policy/version, image dimensions, and relevant block bounds or capture pose. Also record:

- Actual runtime/tool versions and hashes, complete enabled core/tool dependency inventory, datapack order, and visual options.
- Exact resolved player profile and seed, dimension limits, tile/source hashes, recovery rules, biome mappings, and bundled ocean-temperature data hashes from Stage 2.
- Interior/halo bounds, extraction and capture ticks, stabilization policy, ground/fluid predicates, palette, and renderer configuration.
- Required versus optional outputs and reasons for any missing output.

Relative paths must let another agent inspect a copied bundle. Keep report metadata embedded or generate static markup so local `file://` viewing does not depend on browser fetch of JSON. An interactive squaremap browser viewer is optional; `report.html` must work without hosting a site.

### results.json

Use these shared result semantics:

| Field | Contract |
| --- | --- |
| `schemaVersion`, `runId`, `scenarioId` | Match the Stage 2 run and schema identities. |
| `status` | `passed`, `failed`, `incomplete`, or `unsupported`. |
| `failureCategory` | When applicable: `terrain`, `configuration`, `infrastructure`, or `capture`. |
| `stages` | Start/end times, completion evidence, and skip/failure reason for each required stage. |
| `assertions` | ID, expected behavior, observed value, tolerance, result, and linked bounds/artifacts. |
| `comparison` | Independent `passed`, `failed`, `not-comparable`, or `not-requested` status, with input-fingerprint explanation. |
| `missingArtifacts` | Required missing outputs and the stage that failed to produce them. |

Unexpected failure or incomplete required work returns a nonzero process result. Expected invalid-setting cases pass only for their specified diagnostic; any unrelated crash remains a failure. A report written successfully cannot turn an incomplete world or screenshot into a passed terrain test.

### Data provenance and comparisons

Continue Stage 2's `online-cache` behavior. Record actual consumed tile identities and hashes where observable; label a conservative candidate cache set honestly if exact consumption cannot yet be observed. Known-missing markers, an all-ocean tile, a fetch failure, and an empty image are different outcomes. Include lower-zoom recovery data and the fixed ecoregion source zoom.

A source URL alone cannot reproduce an earlier world if its bytes later change. Preserve consumed bytes in a bounded local archive for a failed geographic run where practical. Do not copy an entire global cache into every run. Keep source credentials out of portable output.

Baseline comparison requires matching data, seed, profile, runtime/tool inventory, extractor policy, and rendering configuration. A changed upstream tile hash produces a data-change review, not a claimed deterministic code regression. Continue semantic assertions when an image baseline is unavailable or not comparable, and keep those results separate.

Use numeric checks for height/water continuity, biome identity, structure starts, and boundary alignment where the selected scene establishes an expectation. Real cliffs can be abrupt; do not invent a universal maximum neighbor-height step. Exact raster equality is useful only for matching deterministic inputs. Client images need explicit fuzzy/exact thresholds and pinned graphics settings.

Begin with `takeScreenshot(...)` capture. Fabric image assertions can create a missing template, so check approved template presence before using them. Automatic creation is not acceptance, and a failing run must not overwrite its baseline.

### Report presentation and failed runs

Put status, missing stages, active player settings, and coverage first. Show surface, elevation, water, biome, structure, and selected cave layers at matched bounds. Include fixed Minecraft screenshots, legends, numeric failures, and baseline/current/difference images only when comparable. Display pixel-to-block mapping clearly; Stage 4 adds action buttons or request generation if useful.

Always finalize readable results, logs, and a report on failure. Retain partial images with coverage masks or explicit failure placeholders; a black or transparent tile must not silently count as successful terrain. Record durations and sizes for downloads, generation, rendering, extraction, encoding, and captures.

## 6. Output retention

Retain the run bundle locally until explicit cleanup. Give the official test task a unique runtime directory and set `clearRunDirectory=false`. Preserve output outside any directory the framework can clear. Before finishing the GameTest, save safely, record save completion, and finalize/copy evidence to the bundle.

The dedicated world builder deletes its `level-name` path before fresh creation. Never point it at a player save, earlier run, or retained copy. `clearRunDirectory=false` does not disable this independent deletion. The [world-builder implementation](https://github.com/FabricMC/fabric-api/blob/1.21.11/fabric-client-gametest-api-v1/src/client/java/net/fabricmc/fabric/impl/client/gametest/world/TestWorldBuilderImpl.java) and Stage 1 define the guard needed around fresh creation.

Keep tile-cache retention separate from world retention. A new scenario must not overwrite another run or clear its cache. A build cleanup can remove `build/`, so deliberately preserve selected baselines or issue evidence elsewhere when needed. Reopening a saved world in another process is not required to complete this stage and must not be simulated by creating a fresh world at the old save path.

## Exit gate and delivery to Stage 4

Complete this stage only when all of these checks pass in order:

1. The Stage 2 vanilla runner produces a fully decoded squaremap surface raster at exact resolved bounds, including a case crossing negative coordinates and a map-tile boundary.
2. A live render/write barrier and coverage validation prevent a missing, stale, or partial map from passing.
3. The diagnostic extractor produces aligned ground, water, biome, cave, and vanilla structure evidence, with explicit unknowns and lossless numeric data. A representative tree affects visible height without being misreported as bare ground.
4. Initial fixed screenshots use the official GameTest APIs, identify actual pose/ticks, and refer to the same generated world.
5. A successful run and a deliberately failed/incomplete run both leave an offline report, structured results, manifest inventory, and preserved evidence.
6. Another agent can open those outputs and translate a suspicious image pixel into its absolute world block coordinate without running Stage 4 code.

Hand Stage 4 the working `region-review` command, documented bundle/result schemas, sample completed and failed bundles, verified live map readiness, coordinate mapping, and save/output lifecycle. [Stage 4](04-implementation-handoff.md) then adds live follow-up requests and the focused #6/#7 investigation workflow. No agent request endpoint, capture-session protocol, addon-mod compatibility matrix, or hosted automation is a Stage 3 completion requirement.
