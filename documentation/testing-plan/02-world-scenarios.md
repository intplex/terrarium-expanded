# Stage 2 — Vanilla Earth scenarios and the local region runner

Status: **implemented; Stage 2 exit gate passed**. See the [implementation handoff](02-world-scenarios-handoff.md) for the working command, canonical contracts, reviewed worlds and validation evidence. The broader behavior/option matrix remains explicitly incomplete. Target Minecraft **1.21.11** with Fabric's official client GameTest framework, Fabric API `0.141.3+1.21.11`, Fabric Loader `0.18.5`, Architectury API `19.0.1`, and Java 21+.

## Prerequisite and outcome

Start after [Plan 01](01-minecraft-test-framework.md) passes its exit gate: an isolated official client GameTest creates a genuine Earth world, verifies its active defaults, and writes an initial Minecraft screenshot. Reuse that working entrypoint, world-creation path, official thread helpers, and safe run-directory handling.

This stage turns the single test into a **local `region-review` runner** driven by a scenario file. It loads actual player settings, generates a declared rectangle of chunks, preserves a minimal run bundle, and captures an initial view. It defines the scenario and coordinate contracts used by the remaining plans.

This exit gate does not require squaremap, diagnostic rasters, an HTML report, or an interactive request loop. [Plan 03](03-maps-and-artifacts.md) adds maps, measurements, and reports to these runs. [Plan 04](04-implementation-handoff.md) then uses that evidence for live agent review and focused investigations of issues #6 and #7.

```mermaid
flowchart LR
    A[Plan 01: working Earth client GameTest] --> B[Plan 02: validate a scenario]
    B --> C[Load actual player settings]
    C --> D[Generate region and halo]
    D --> E[Manifest, results, save, initial PNG]
    E --> F[Plan 03: maps and diagnostic evidence]
    F --> G[Plan 04: agent review and terrain regressions]
```

## Scope: Terrarium with vanilla biomes and features

Use the production `terrarium_expanded:earth` preset, Earth biome source, noise settings, and generation implementation. The runtime contains Terrarium, its required Fabric/Architectury dependencies, and the test entrypoint. Additional biome, terrain, structure-spacing, and world-wrapping mods are outside this plan. Squaremap enters Plan 03 as a visualization tool.

For bundled defaults, retain `biome_integration=auto` and verify that the clean runtime resolves vanilla biome IDs. Customized scenarios use `biome_integration=vanilla`. Other integration selections are outside the current scope; their omission is intentional and must not appear as completed coverage.

Vanilla blocks, biomes, caves, fluids, and structures remain the observed output of Terrarium generation. Do not replace Earth with a flat generator, inject expected geography, paint expected blocks, or set static fields instead of loading the actual preset.

Preserve the complete player preset, including Nether and End, while scoring the declared overworld region. Use normal online tile endpoints and valid cached tiles. Controlled datapacks that change vanilla dimension height or exercise player datapack priority may be used for those specific settings cases; they must not add addon biomes, blocks, structures, or an alternative terrain generator.

## Step 1 — Define and validate `scenario.json`

Use JSON rather than a second terrain-settings language. Implemented scenario resources live in `fabric/src/gametest/resources/scenarios/`; a local investigation can supply a scenario path. Run `.\scripts\region-review.ps1 <scenario-id-or-path>`; the [handoff](02-world-scenarios-handoff.md) records the canonical schema and implemented extensions to this plan's example.

```json
{
  "schemaVersion": 1,
  "id": "gibraltar-z10-vanilla",
  "seed": "7123456",
  "settings": {
    "worldPreset": "terrarium_expanded:earth",
    "base": "server-earth",
    "presetOverrides": {
      "zoom": 10,
      "biome_integration": "vanilla",
      "spawn_latitude": 35.979335,
      "spawn_longitude": -5.368864,
      "inland_water": {
        "enabled": true,
        "min_water_months": 10
      }
    }
  },
  "serverProperties": {
    "generate-structures": true
  },
  "additionalDatapacks": [],
  "region": {
    "center": {
      "latitude": 35.979335,
      "longitude": -5.368864
    },
    "chunks": {
      "width": 16,
      "depth": 16
    },
    "haloChunks": 2,
    "requestOrder": "sequential"
  },
  "data": {
    "mode": "online-cache"
  },
  "captures": [
    {
      "id": "overhead",
      "anchor": "region-center",
      "y": 320,
      "yaw": 180,
      "pitch": 90,
      "width": 1600,
      "height": 900
    }
  ],
  "expectations": [
    {
      "kind": "active-earth-profile"
    },
    {
      "kind": "all-requested-chunks-full"
    }
  ]
}
```

The example establishes a setup and capture, not an approved Gibraltar shoreline or channel mask. Plan 03 adds those behavior checks using generated-world evidence. A perspective overhead camera is not guaranteed to show the whole rectangle; the next stage adds the regional map.

Validation rules:

1. Require a stable ID and a fixed **decimal-string seed**. Validate it as a signed 64-bit Minecraft integer and retain that string through JSON/browser/agent tooling. Never convert it through a JavaScript `Number`.
2. `settings.base=server-earth` copies the complete actual starter pack. Recursively apply `presetOverrides` inside `biome_source`, preserving all other fields and dimensions. Reject unknown or misspelled keys using the player schema.
3. `settings.presetFile` accepts a complete actual player preset unchanged. It is mutually exclusive with `settings.base` and `presetOverrides`; resolve it relative to the scenario and copy it without editing the source.
4. `settings.base=bundled` accepts no overrides and installs no overriding Earth preset. It tests the real bundled resource, not a generated copy asserted to be equivalent.
5. Restrict integration selection to bundled `auto` with no addons, or explicit `vanilla`. A production value outside this suite's scope is an out-of-scope runner request, not proof that the production codec rejects it.
6. `additionalDatapacks` accepts folder/ZIP packs with stable IDs and scenario-relative paths for vanilla-compatible height/priority cases. Optional `datapackOrder` lists supplied IDs from lower to higher priority. Verify actual enabled IDs/order, preserve required built-in packs, and archive supplied pack hashes.
7. Keep orchestration controls separate from player options: region size, halo, request order, image size, and deadlines must not silently change generation settings.
8. Declare expected-startup-failure cases separately. They pass only for the expected configuration error, not any exception, crash, or missing image.

The [starter preset](../../datapacks/server-earth/data/terrarium_expanded/worldgen/world_preset/earth.json), [editor schema](../../datapacks/server-earth/schema/earth-world-preset.schema.json), and [player settings reference](../SERVER_SETUP.md#earth-options) define the real options. Schema checks complement Minecraft's codec and loaded dimension checks.

## Step 2 — Load the actual player configuration

Extend Plan 01's verified creation path in this order:

1. Disable the client GameTest builder's flat-world/consistency defaults for ordinary player coverage. Select Earth, the exact seed, and requested options through the actual world-creation/preset path.
2. Load supplied player datapacks before registry/level-data finalization. Prove it with the starter and one changed setting. A settings callback is not assumed to load an arbitrary pack; verify the supported datapack-selection flow.
3. Respect Plan 01's destination checks. `createServer(Properties)` deletes its target `level-name` directory during fresh creation. Do not put the only pack copy there or target a retained save.
4. Verify active generator, decoded profile, seed, dimension minY/height, enabled pack order, and `[TX-WORLDGEN]` summary. Properties alone are insufficient because the framework preconstructs level data through client world creation.
5. Verify the declared core runtime and vanilla biome IDs. Keep requested `auto` distinct from explicit `vanilla` in the saved profile; report the resolved vanilla outcome separately.
6. Preserve the complete resolved preset and editable player-compatible pack. The [1.21.11 metadata](../../datapacks/server-earth/pack.mcmeta) uses data pack format **94.1** with `min_format` and `max_format`; validate metadata as well as Earth JSON.

Settings persist with a save. A new profile requires a fresh world. Same-test save/reopen and preset-edit persistence are explicit later cases, not an invitation to patch `level.dat` during ordinary setup.

## Step 3 — Generate and identify a bounded region

Resolve geographic centers through production geometry helpers at the active Earth zoom. Also accept explicit block bounds for a well-specified investigation. Screenshot HUD positions alone do not establish zoom or the defect's exact center.

Use half-open interior bounds consistently:

```text
[minX, maxXExclusive) × [minZ, maxZExclusive)
width  = maxXExclusive - minX
height = maxZExclusive - minZ
future raster pixel (u,v) = world column (minX+u, minZ+v)
east is +X; south is +Z; north is at the top
```

For chunk-count input, find the center's containing chunk using mathematical floor division. Set `minChunkX=centerChunkX-floor(width/2)` and the equivalent Z expression, derive block bounds, and record the centering offset. Never round negative coordinates toward zero.

Begin with a **16×16-chunk interior**—256×256 columns—and an initial two-chunk halo. Two is a workload setting, not a universal correctness guarantee; test larger halos for neighbor-dependent features before asserting edge independence. Expand selected scenes to 32×32 chunks only when useful. Fixed block bounds and fixed geographic bounds are different zoom comparisons.

Request chunks through official server-context helpers in bounded batches and retain tickets for interior/required neighbors. Adapt the asynchronous pattern in [WorldOutageRegression](../../common/src/outageTest/java/com/github/intplex/test/WorldOutageRegression.java) to the exact APIs. Keep controlled time advancing through framework waits; avoid blocking a thread needed to finish generation. Preserve genuine failures rather than saving fabricated terrain.

Support `region.requestOrder` values `sequential`, `reversed`, and `bounded-parallel`; fix and record the algorithm and concurrency limit. These internal controls investigate order dependence without another pregeneration mod. Compare outputs only when world/data/settings fingerprints match.

Await required completion for all declared chunks, record tick counts, save, and capture the initial view through official rendering/screenshot helpers. `FULL` does not itself prove client rendering is complete. Plan 03 adds the richer evidence for feature/fluid settling, materials, and map readiness.

## Step 4 — Write a minimal run bundle

Use `build/visual-tests/<run-id>/`, a unique runtime subdirectory, and evidence outside framework-cleared paths. Reuse Plan 01's retention and shutdown checks. Never overwrite an earlier run or a player save.

| Output | Required at this stage |
| --- | --- |
| `scenario.json` | Original validated request and schema version |
| `manifest.json` | Resolved settings, world identity, bounds, runtime/data fingerprints, initial capture, artifact inventory |
| `results.json` | Setup, profile, generation, save, and initial-capture results with explicit failures |
| `configuration/resolved-earth-preset.json` | Complete resolved preset and its source identity |
| `configuration/datapack/` | Editable actual player pack and any declared vanilla-compatible test packs |
| `captures/<capture-id>.png` and `.json` | Initial image and actual pose, dimensions, readiness, tick, and file hash |
| `logs/` and saved world | Host/framework/server evidence and safe retained save paths |

The minimum manifest records:

- Schema/run/scenario IDs, start/end times, code commit, and dirty-worktree indicator.
- Actual Minecraft, Java, Fabric Loader/API, client GameTest module, Architectury, and Terrarium versions; loaded core mod IDs/hashes.
- Requested and saved seed strings; full resolved preset/hash and active profile; vanilla biome resolution; mapping/recovery asset hashes; dimension minY/height.
- Enabled packs/order, supplied pack hashes, and runtime/world/save identities with relative evidence paths.
- Interior/halo bounds, projection/zoom, request order/concurrency, requested/completed chunks, relevant ticks, and durations.
- Dataset source identities, tile z/x/y hashes, known-missing outcomes, and cache/download origin where observable. Label a conservative cache-file snapshot accurately instead of claiming exact consumed tiles. Do not invent request counts or acquisition times.
- Actual camera pose/framebuffer size, readiness observations, and artifact paths, roles, hashes, and completeness.

Start with stable result semantics: top-level `status` is `passed`, `failed`, `incomplete`, or `unsupported`; a failure category identifies `terrain`, `configuration`, `infrastructure`, or `capture` where applicable. Each assertion records expected/observed results and evidence. Baseline comparison is independent and remains not requested until Plan 03 adds comparable outputs. Missing reproduction metadata is never a passing test.

Reuse valid cache in `online-cache` mode. Isolate bytes by source identity when custom endpoints differ; preserve missing markers and lower-zoom recovery dependencies. Distinguish a layer's expected absent coverage from a fetch failure. Missing required input or incomplete generation must not become a terrain pass. A global offline archive is unnecessary.

## Step 5 — Implement the first local selection

Implement these selections in order before expanding the catalogue:

1. **Default Earth:** real bundled defaults, original spawn/settings, clean runtime, fixed seed.
2. **Edited vanilla Earth:** real starter pack, explicit `vanilla`, changed zoom or inland-water setting, verified active/saved values.
3. **Three small geographic regions:** Gibraltar, Lake Como or Montreal, and verified mountain/canyon bounds. Check setup, chunk completion, saving, and initial screenshots. Plan 03 adds precise map/height/water assertions.
4. **Negative setup:** a misspelled/invalid option or intentionally wrong active preset produces the expected configuration failure, not a successful normal world or unrelated crash.
5. **Repeat run:** same seed/settings with reusable cache, both runs retained, and input comparability recorded. Do not auto-accept an image baseline.

Locations remain discovery inputs until feature-containing bounds and expected landmarks are reviewed. This stage prepares scenarios/settings; it does not claim completion of later diagnostics or issue investigations.

## Geographic catalogue for the completed runner

The first nine anchors come from the [vanilla gallery](../vanilla%20%28z=10%29/readme.md). They can be camera positions rather than feature centers. Preserve the original anchor and any revised center; verify the feature fits. This table defines subsequent measurements, not extra exit requirements for this stage.

| ID | Anchor or selection | Later evidence and variants |
| --- | --- | --- |
| GEO-SF-COAST | San Francisco, `37.786374, -122.462042` | Zoom 10; coastal silhouette, connected ocean, shoreline and water heights. |
| GEO-COMO-LAKE | Lake Como, `45.794153, 9.053021` | Inland-water continuity, per-column surfaces, raised sheets/dry holes, inland water on/off. |
| GEO-FUJI-RELIEF | Mt. Fuji gallery, `35.114543, 138.680079` | Discover summit-containing bounds; relief/slopes, mapped maximum, four above-sea modes. The anchor is not asserted to be the summit. |
| GEO-BRISBANE-RIVER | Brisbane, `-27.343835, 153.159104` | Southern-hemisphere orientation, river/coast connectivity, wet/dry transitions. |
| GEO-FERNANDO-ISLAND | Fernando Po, `3.486905, 8.559661` | Island silhouette, surrounding ocean, vanilla tropical mapping and relief. |
| GEO-ADEN-ARID | Aden, `12.745366, 45.011938` | Dry terrain/arid coastline, actual vanilla biome IDs and materials. |
| GEO-GIBRALTAR-CHANNEL | Gibraltar, `35.979335, -5.368864` | Open channel, coast silhouette, rectangular terraces judged against verified geography. |
| GEO-MONTREAL-WATER | Montreal, `45.421641, -73.558653` | Waterways/islands, inland-water thresholds, water surfaces and connectivity. |
| GEO-CANYON-RELIEF | Grand Canyon, `36.096309, -112.121206` | Zooms 10 and 12; connected canyon/alignment, relief, spikes, scale-dependent detail. |
| GEO-CANADA-COAST | Northern Canadian coast from issue #7 leads | Zooms 8–12, recovery boundaries, source zooms, spikes/walls, water/ground disagreement. Exact reproduction needs complete setup. |
| GEO-OCEAN-DEEP | Discover open-ocean/shelf bounds with real depth variation | Ocean temperature tiers, surface/floor heights, four below-sea modes, vanilla ocean biomes. |
| GEO-OCEAN-MONUMENTS | Discover reported west-African marine bounds at zoom 8 | Actual starts, eligible ocean area, spacing and structure overlay; focused issue #6 analysis in Plan 04. |
| GEO-SEASONAL-WATER | Discover seasonal pixels in actual water tiles | Thresholds 1, 6, 10, 12, mapped inclusion and actual water. Do not assume a named river is seasonal at this resolution. |
| GEO-COLD-TRANSITION | Discover a vanilla cold land/water transition | Snow/ice/frozen rivers, biome IDs/temperature, declared generation-time versus later-tick appearance. |
| GEO-CAVE-SURFACE-MATERIAL | Discover a reproducible exposed cave and intact control column | Topsoil/material/height slices below an interior air gap, ground integrity, oblique screenshot. |

Terrarium's [surface-rule guard](../../common/src/main/java/com/github/intplex/earth/terrain/EarthSurfaceRuleGuard.java) and [surface-system integration](../../common/src/main/java/com/github/intplex/mixin/SurfaceSystemMixin.java) motivate the exposed-cave case. Inspect actual blocks below the first underground opening with a solid control column; [focused unit checks](../../common/src/test/java/com/github/intplex/earth/terrain/EarthSurfaceRuleGuardTest.java) do not replace region evidence.

Define a small set of verified landmarks/masks before hard failure thresholds. Real cliffs and canyon walls are legitimate; a universal maximum one-block neighboring step would be wrong. Production sampling called for both expected/observed output can miss a shared bug, so later assertions should also use independently reviewed shapes, landmarks, or physical constraints.

## Boundary and lifecycle cases

Add these after the initial geographic selections. Map/data expectations become executable when Plan 03 supplies the relevant exporters.

| ID | Setup | Expected evidence |
| --- | --- | --- |
| EDGE-CHUNK | Coast/lake/slope crossing X and Z chunk boundaries, including negative coordinates | Complete chunks, aligned output, continuity judged against expected geography. |
| EDGE-TILE | Actual elevation/water boundary and separate reduced-ecoregion boundary | Tile identities/offsets; no missing-data stripe or off-by-one. Ecoregions use source zoom 8 and 1024px reduced tiles. |
| EDGE-PRIME-MERIDIAN | Real terrain/water around X=0 at zooms 10, 11, 12 | Prime-meridian seam patch, neighboring sampling and ground. |
| EDGE-EARTH | Earth edges plus a small outside strip, border off | Implemented out-of-bounds policy and valid addresses; no assumed wrapping. |
| EDGE-BORDER | Border off/on at zoom 8 and 12 | Centered/inset values and save behavior, separately from camera motion. |
| EDGE-POLAR-WATER | Both sides of water-data limits near 60°S and 77°N | Expected absence distinguished from fetch failure and missing required terrain. |
| LIFE-RELOAD | Save/close/reopen a supported singleplayer handle within the same test | Profile, blocks, biomes, and structure identity retained. Fresh creation must not target this save; cross-process opening is not assumed. |
| LIFE-PRESET-EDIT | Saved A after editing an external pack copy, then a fresh B world | Existing world retains A; fresh world loads B through player settings. |
| LIFE-ORDER | Matching seed/profile/tile hashes; sequential/reversed/bounded-parallel requests | Separate ground/biome/structure/feature/fluid comparisons once exporters exist. Investigate order dependence before tolerance. |
| LIFE-CACHE | Cold fetch, warm rerun, optional complete-data replay | Source hashes/input equivalence, preserved valid cache and recovery dependencies. |

See [TerrariumSeamPatch](../../common/src/main/java/com/github/intplex/earth/terrain/TerrariumSeamPatch.java) for the seam location and [offline tile documentation](../../tools/Offline-mode/readme.md) for coverage/recovery dependencies. Keep existing detailed outage/save-reload tests; reuse orchestration patterns rather than replacing their assertions.

## Vanilla player-option coverage ledger

Every option needs both a verified active/saved value and an appropriate behavior case. Stage 2 implements setup/profile checks and records this ledger. Plan 03 supplies measurable output; Plan 04 uses the completed evidence for focused regressions and broader review. Profile echo or screenshot existence alone is insufficient behavior proof.

Derive the ledger from the [shipped schema](../../datapacks/server-earth/schema/earth-world-preset.schema.json). Record whether a diagnostic comes from schema, codec, or runtime dimension checks.

| Field(s) | Required in-scope values | Later behavior / validation |
| --- | --- | --- |
| `zoom` | 8–12 individually; reject 7/13 and non-integers | Projection/span, region layout, recovery; explicit geographic versus block extent. |
| `max_mountain_y`, `ocean_floor_y`, `sea_level` | Defaults 256/0/63; valid compressed/expanded ranges; near-adjacent bounds; equality/out-of-order invalid cases | `floor < sea < mountain`; actual ground/floor/sea. Absolute schema ranges are mountain 2–2031, floor 0–2029, sea 1–2030; loaded limits still apply. |
| Height beyond normal build limits | Mountain 512 with/without a vanilla-compatible height datapack; valid tall profile; invalid resolved sea/max relationship | Requested/saved/resolved values. Runtime can clamp mountain maximum to dimension range; a setting alone does not raise build height. |
| `above_sea_height_mode` | `even_scale`, `sea_level_detail`, `high_elevation_detail`, `compressed_middle_heights` | Mapping shape, monotonicity within each mode, relief within bounds. |
| `below_sea_height_mode` | The same four independently | Shelf/deep-ocean response, stable ocean surface. Cheap checks cover 16 mode pairs; full worlds use a bounded subset. |
| `terrain_base_url`, `biomes_base_url`, `surface_water_base_url` | Defaults/compatible custom endpoints; trailing slash; empty/malformed; transient and known-missing outcomes | Saved endpoints, isolated cache, actual requests, layer-specific retry/missing policy. Geographic runs normally use online sources. |
| `terrain_fixes` | `none` | Reserved supported value persists. Unknown strings are schema-invalid; do not invent strict runtime rejection if constructor normalization accepts them. |
| `world_border` | false/true at low/high zoom | Size/position, saved setting, reapplication on supported reload. |
| `spawn_latitude`, `spawn_longitude` | Default/all hemispheres; valid/near Mercator and longitude endpoints; invalid/out-of-range/non-finite | Correct projection and geographic target versus safe placement. Limits ±85.0511287798066 latitude, ±180 longitude; respect half-open east edge. |
| `biome_integration` | Bundled `auto` with no addons, explicit `vanilla` | Both resolve vanilla IDs while requested/saved modes remain accurate. Other selections/addon aliases are outside this suite. |
| `generation.caves` | false/true alone and with fluids | Cave masks/openings and intact envelope. |
| `generation.canyons` | false/true alone and with caves | Carvers; distinguish them from mapped geological canyon relief. |
| `generation.extra_underground` | false/true alone and with other carvers | Actual underground occupancy at selected levels. |
| `generation.aquifers`, `generation.lava_aquifers` | Off (false/false), water-only (true/false), water+lava (true/true), false/true compatibility input | Cave fluid masks; lava ignored when aquifers are off. Surface/mapped water are separate controls. |
| `generation.villages` | false/true × global `generate-structures` false/true | Eligible village starts; other vanilla structures must not follow a village-only switch. |
| `inland_water.enabled` | false/true in a wet scene | Mapped water follows the setting; oceans and normal vanilla lake features need not disappear. |
| `inland_water.min_water_months` | 1, 6, 10, 12; reject 0/13 | Qualifying seasonal pixels and actual generated water with matching inputs. |
| Omitted/legacy fields | Ordinary fields, `generation`, `inland_water`; explicit defaults | Codec defaults/migration and explicit saved profile, unaffected by later local defaults. |

Also check the complete wrapper, Earth IDs, noise settings, JSON/key errors, pack priority, and actual Earth selection. A fallback normal world must fail setup. The [runtime profile](../../common/src/main/java/com/github/intplex/earth/terrain/EarthGenerationProfile.java) and [height/geometry configuration](../../common/src/main/java/com/github/intplex/earth/EarthGenConfig.java) are the implementation authorities.

Select combinations deliberately: carvers × cave fluids × mapped water; height/sea/modes × dimension limits; inland thresholds × seasonal data; villages × global structures; ocean biomes × monuments; zoom × Canadian recovery boundaries; matching inputs × request order; and settings × fresh/supported-reloaded worlds. Add fixed seeds for caves, decoration, and structures after the first seed works. The Minecraft seed does not choose another continent layout.

## Focused issue leads for the next stages

Only these terrain reports drive the current regression work:

| Lead | Catalogue requirement | Subsequent stage |
| --- | --- | --- |
| [#6 — Ocean monument density](https://github.com/intplex/terrarium-expanded/issues/6) | Vanilla ocean selection/monument starts at zoom 8. A small smoke area is not a census. | Plan 03 exposes structure data; Plan 04 defines bounds, evidence intake, and density comparison. |
| [#7 — Canadian coasts](https://github.com/intplex/terrarium-expanded/issues/7) | Recovery boundaries, spikes/walls, water/ground disagreement. | Plan 03 adds matched map/height/water layers; Plan 04 resolves metadata and runs focused comparisons. |
| [#7 — Cave water](https://github.com/intplex/terrarium-expanded/issues/7) | Surface-connected flooding, per-column ceilings, chunk/order dependence. | Plan 03 adds cave/fluid slices; Plan 04 treats this separately from coastal quality. |

The coastal reporter mentions external pregeneration as a hypothesis. This baseline uses Terrarium with vanilla features and the runner's own request-order controls. Do not install another generation/spacing tool or claim the hypothesis is proven. Missing seed, zoom, exact bounds, or settings remain unknown; a newly selected Canadian region is coverage, not automatically an exact reproduction.

## Exit gate and handoff to Plan 03

Complete this stage in order and record a concrete local command before describing `region-review` as implemented. Required evidence:

1. Reuse the working Plan 01 framework with a validated scenario and clean core runtime.
2. Bundled defaults and an edited actual preset each create a fresh Earth world with matching requested, active, and saved settings/seed.
3. Generate an interior plus halo safely, recording exact bounds and completion counts.
4. Retain the initial official screenshot, saved world, manifest, results, editable settings, and logs for successful runs.
5. Classify expected bad setup and incomplete generation/capture correctly rather than producing a false pass.
6. Reuse valid cache in a repeat run, preserving both outputs and their comparability evidence.
7. Mark catalogue entries as specified, discovery required, or incomplete reproduction honestly.

Hand the **working runner, canonical scenario schema, minimal manifest/results, verified bounds, saved settings, and first run bundles** to [Plan 03](03-maps-and-artifacts.md). That stage adds squaremap, numeric layers, meaningful terrain measurements, and a readable report before Plan 04 begins agent-driven regression investigation.
