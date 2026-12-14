# Terrarium Expanded Worldgen (Current)

This document describes the worldgen currently implemented in `common`, `fabric`, and `neoforge`.

For server installation and configuration, see [SERVER_SETUP.md](SERVER_SETUP.md). Both default
and customized servers use `terrarium_expanded:earth`. The enabled starter datapack replaces that
bundled preset resource with an editable copy; Minecraft's normal datapack priority rules apply.

## Overview

Terrarium Expanded builds Earth-like terrain/biomes from four runtime data layers:

1. Terrarium elevation PNG tiles (AWS Terrarium)
2. Reduced WWF ecoregion PNG tiles (color -> biome lookup)
3. Global surface-water seasonality PNG tiles (inland-water and bathymetry gating)
4. WOA23 mean annual SST grid (ocean biome temperature tiering)

The Earth preset (`data/terrarium_expanded/worldgen/world_preset/earth.json`) uses:

- biome source: `terrarium_expanded:ecoregion_tiles`
- noise settings: `terrarium_expanded:earth_overworld`
- end/nether generators: vanilla

## Earth Preset Fields

`EcoregionBiomeSource` + `EarthGenerationProfile` currently carry:

- `zoom`
- `max_mountain_y`
- `ocean_floor_y`
- `sea_level`
- `below_sea_height_mode` (`even_scale`, `sea_level_detail`, `high_elevation_detail`, `compressed_middle_heights`)
- `above_sea_height_mode` (`even_scale`, `sea_level_detail`, `high_elevation_detail`, `compressed_middle_heights`)
- `terrain_base_url`
- `biomes_base_url`
- `surface_water_base_url`
- `terrain_fixes` (currently only `none`)
- `world_border`
- `spawn_latitude`
- `spawn_longitude`
- `biome_integration` (`auto`, `vanilla`, `biomes_o_plenty`, `regions_unexplored`, `natures_spirit`; legacy `expanded` reads as `biomes_o_plenty`)
- `inland_water`: `enabled` (default `true`) and `min_water_months` (default `10`, valid `1–12`)
- `generation` toggles:
  - `caves`
  - `canyons`
  - `extra_underground`
  - `aquifers`
  - `lava_aquifers`
  - `villages`

The world-creation editor presents `aquifers` and `lava_aquifers` as one `Cave fluids` control with three states: `Off`, `Water only`, or `Water + lava`. The two fields remain in the serialized profile for compatibility with existing worlds and datapacks. Surface water/lava lake features are separate from this control and continue to follow the selected biomes' normal feature lists.

`EarthGenerationProfile.CODEC` preserves the flat biome-source field layout and stores inland-water
settings with the generator. Decoding a legacy source with no `inland_water` object captures the
legacy runtime properties (or defaults) at decode time. Encoding always includes the object, even
when its values are defaults, so subsequent loads cannot pick up different machine-local settings.
Explicit values bypass legacy properties. The editor preserves inland-water settings while editing
other options; they are configured through datapacks. Runtime water analysis reads the active profile.
Legacy properties retain their clamping behavior; new serialized thresholds are validated strictly.

## Runtime Architecture

`TerrainServices` owns a runtime `EarthRuntimeContext`:

- active `EarthGenerationProfile`
- active tile services (`terrain`, `recovery`, `ecoregion`, `surface-water`)
- `TerrainService.RuntimeState` caches and dedupe sets
- startup-loaded runtime performance config from `<gameDir>/config/terrarium-expanded.properties`
- startup-loaded bathymetry source-zoom override rules from bundled `bad_tile_recovery.geojson`, optionally merged with `<gameDir>/config/bad_tile_recovery.geojson`

`TerrainServices.runtimeGeneration()` increments whenever the context is replaced; thread-local hot-path caches (`EarthSamplingFacade` / `EcoregionBiomeSource`) invalidate against this generation counter.
Thread-local sampling caches are also idle-cleared using `memory.local_idle_seconds`.

### Service rebuild rules

- terrain URL, ecoregion URL, zoom, or surface-water URL change: rebuild tile services under a shared tile-IO executor
- shape-only changes (`max_mountain_y`, `ocean_floor_y`, `sea_level`, height modes) still replace runtime context but reuse service instances
- supplemental terrain source services are instantiated only when required by:
  - GeoJSON bathymetry source-zoom overrides for the active world zoom
  - ocean-zero bathymetry recovery source zooms `10` and `8` (world zoom `>= 11`)

Terrain source zooms support `7`–`12`, independently of the supported Earth world zooms `8`–`12`. The existing **Canada East Coast** recovery polygon includes the Canadian Arctic and uses source zoom `7` at every supported world zoom. Source audits found large rectangular exact-zero ocean patches in zoom 8 across the central archipelago and strategic Arctic windows, while zoom 7 retained coherent bathymetry. Reusing the existing polygon avoids creating a source switch at the edges of the central investigation rectangle; the Gulf and Canada West Coast rules remain unchanged. As with other registry rules, every intersecting target tile is selected, so coverage extends to tile edges. Positive primary elevations remain unchanged; nonpositive elevations use ocean-clamped bilinear interpolation. An already negative primary elevation is preserved when the coarse source resolves to zero, including a positive source clamped to zero, to avoid creating new exposed shoreline. Coarse source data is not an independent shoreline reference, and strategic samples do not certify every coast in the polygon. Existing worlds need fresh chunks to observe the change.

### Cache lifecycle

Terrain/runtime caches are cleared on:

- runtime context transitions (`syncEarthProfile` / `syncEarthSettings`)
- explicit cache clear (`TerrainServices.clearRuntimeCaches()`, `TerrainService.clearCaches()`)
- shutdown (`TerrainServices.shutdown()`)
- idle TTL expiry (`memory.snapshot_ttl_seconds` and `memory.tile_ttl_seconds`, where `0` disables TTL)

## Core Terrain Pipeline

1. Project `(blockX, blockZ)` to tile/pixel coordinates via `TileProjection` / `EarthGenConfig`.
2. Sample Terrarium meters in `EarthSamplingFacade`.
3. Apply seam correction (`TerrariumSeamPatch.patchedPixelX`) for zoom 11+ around the dateline seam.
4. If the current target tile matches a GeoJSON bathymetry override, resample from a lower source zoom using Mercator-aware region rasterization (bathymetry-only: applies only when sampled meters are `<= 0.0`).
5. Optionally sample surface-water data (needed for inland-water analysis and/or bathymetry recovery).
6. At zoom 11+, optionally recover ocean bathymetry from lower-zoom Terrarium tiles when gates pass:
   - sampled meters are exactly `0.0`
   - ecoregion pixel is no-data (`#000000`)
   - sampled surface-water pixel is water
   - source zoom `10` is tried first, then source zoom `8` if zoom `10` is unavailable or still resolves to `0.0`
   - repeated source-pixel neighborhoods are memoized within each chunk snapshot; known all-zero source neighborhoods are skipped on later samples in the same snapshot
7. Convert meters to terrain Y with `EarthGenConfig.mapMetersToTerrainY` (uses active `max_mountain_y` / `ocean_floor_y` / `sea_level` plus independent above/below height modes).
8. Build per-chunk snapshots in `TerrainChunkSnapshotBuilder`:
   - sample grid: `40 x 40` (16x16 chunk plus relief margin)
   - inland-water interior certificate from raw mapped heads and source coverage, before terrain or lake-level smoothing
   - spike suppression via `TerrainMetricsKernel.suppressIsolatedSpikes`
   - channel metrics via `TerrainMetricsKernel.computeMetricsAt`
9. Inland-water analysis (`InlandWaterAnalysis`) computes water coverage and bed depth. `InlandLakeResolver` additionally resolves small, complete source-water components with broad interiors and low relief. Eligible components share one median mapped water level and a source-coordinate identity across chunk boundaries. Narrow, steep, oversized, ocean-connected or unresolved components retain per-column river behavior. The resolver reads source samples directly rather than acquiring neighboring chunk snapshots.
10. Post-noise envelope enforcement (`EarthTerrainEnvelopePostProcessor`) removes any vanilla aquifer barriers or other noise-stage blocks above the exact mapped Earth solid top. Ocean-mask columns receive ocean fluid below sea level; land receives air. Lowering an inland lake bed below sea level does not turn that column into an ocean.
11. Post-noise inland-water fill (`InlandWaterChunkPostProcessor`) retains the mapped source-water band above an actual closed upper collision face or in an eligible source-water interior. An eligible interior with an open bed also fills its actual vertical air/passable-water shaft down to the first barrier or build minimum. A sealed cave beneath an intact bed remains sealed. Complete small lakes and shore or mixed-source bed openings retain cave priority over the mapped inland band.
12. After AIR carvers finish, the envelope and inland bed policy run again. A complete-small-lake or shore/mixed bed breach drains ordinary water from its mapped band; an eligible interior preserves its water band and connected vertical shaft. Retained source fronts receive normal flowing/falling water updates beside openings and other fluid families. Inland sources do not seed a lateral source flood into surrounding dryland caves. `EarthSurfaceWaterCavePostProcessor` separately fills open air and passable same-family fluid connected to an ocean within the generating chunk. Each column's mapped ocean or terrain surface limits eligible voxels; low dry roofs preserve the incoming ocean head. Collision-bearing waterlogged blocks are barriers. Air above the local ceiling, sealed caves, solids, lava, and other fluid families are preserved by the ocean source-water pass.

Note: if any in-bounds sample in a snapshot lacks usable surface-water data, inland-water fill is disabled for that snapshot.

The source-water interior test requires all 41 cells in a Manhattan-radius-4 neighborhood to be known in-bounds inland water at the configured `min_water_months`, with no ocean-mask cells and at most two blocks of raw mapped-height spread. It uses the existing snapshot margin before terrain/lake smoothing and performs no extra source I/O. After component resolution, positively identified complete small `LAKE` components are excluded from interior submersion so their cave openings remain open rather than leaving isolated water pillars in an exposed cavity. The stored `inlandWaterInterior` flag includes this exclusion. Broad or unresolved source-water interiors can retain continuous surface water over carved beds even when the lake-level resolver falls back to local heights; the fallback `RIVER` label does not establish geographic river identity. This policy records source geometry and component decisions rather than actual cave blocks or geographic lake IDs. Source-based diagnostics retain the mapped band bounds; the lower extent of a carved vertical shaft depends on actual block barriers and must be measured from generated blocks. Normal fluid ticks can carry flowing/falling water beyond the source mask.

Lake decisions use complete four-neighbor water components, capped at 4,096 wet cells and 128 blocks per axis. Conservative geometry, elevation-spread and bank-height checks prevent narrow rivers or water with an unobserved shoreline from being flattened. A chosen lake level cannot exceed the lowest observed dry bank. Existing lower beds are retained, while beds above the new water level are cut enough to hold water. These are source-derived lake candidates, not authoritative geographic lake IDs. This policy does not infer a level for an arbitrarily large lake or a connected river network.

The lake-decision cache reserves at most 1 MiB, or one sixteenth of the configured snapshot budget, within the existing snapshot memory domain. It follows runtime clearing and snapshot TTL expiry. Component decisions do not depend on chunk request order or the subset visible inside a chunk's `40 x 40` sample window. Source data failures still propagate; unavailable component boundaries remain unresolved.

## Biome Selection Pipeline

`EcoregionBiomeSource#getNoiseBiome` does:

1. If cave carving is enabled (`generation.caves` or `generation.extra_underground`) and the queried Y is below the Earth terrain surface by the vanilla cave-biome depth threshold, ask the registry-provided `minecraft:overworld` multi-noise biome source for the current `(quartX, quartY, quartZ)`.
2. If that delegate returns a biome in `#terrarium_expanded:is_underground` or `#c:is_cave`, use it directly.
3. Otherwise sample ecoregion color from reduced tiles (source zoom 8).
4. Resolve color to biome from `color_biome_map.csv` through `EcoregionBiomeMappings` (mode depends on `biome_integration`, provider priority, and mod availability).
5. If color is unmapped/unavailable, fall back to ocean biome selection using:
   - terrain-derived depth tier
   - WOA23 SST temperature tiering
6. Apply inland-water override:
   - inland water -> `river` or `frozen_river` (based on `coldEnoughToSnow`)
   - otherwise keep the resolved biome

The ecoregion CSV is surface/ocean mapping only. Underground biome placement comes from the loaded Minecraft/modded overworld biome generator and is accepted only through cave biome tags. Mods can participate by adding cave biomes to the overworld multi-noise parameter list and tagging them under `#c:is_cave` or `#terrarium_expanded:is_underground`. It is also gated by cave-carver toggles and by a surface-relative depth check so cave biomes do not replace exposed terrain. Terrarium derives that depth check and any bottom-biome plateau from the registered cave-biome depth parameter ranges, so bottom biomes such as `minecraft:deep_dark` are not compressed into a near-zero-height band. Underground biome IDs still do not carve terrain by themselves; cave shape comes from vanilla cave density/carvers clipped by the Terrarium Earth surface.

## Density Wiring

`terrarium_expanded:earth_overworld` is generated at build time by merging vanilla `overworld.json` with `src/main/templates/worldgen/noise_settings/earth_overworld.patch.json`.

Patch routing:

- `continents` -> `terrarium_expanded:terrain_continentalness`
- `erosion` -> `terrarium_expanded:terrain_erosion`
- `depth` -> `terrarium_expanded:terrain_depth` (surface-relative biome depth, including vanilla bottom-biome depth anchoring)
- `ridges` -> `terrarium_expanded:terrain_weirdness`
- `preliminary_surface_level` -> `terrarium_expanded:terrain_envelope`
- `final_density` -> `terrarium_expanded:earth_surface_caves`, wrapping vanilla `preliminary_surface_level.density` and vanilla `final_density`

Vanilla noise aquifers can intentionally return solid barrier material in negative-density space between fluid bodies. Because that behavior is evaluated after the Earth density function, the envelope pass is the final authority on terrain height: cave/aquifer output may alter blocks at or below the mapped solid top, but never above it. The invariant is checked once after noise generation and again after AIR carvers, since a canyon or modded carver can remove the mapped seabed later in the pipeline.

Settings:

- sea level: profile `sea_level` (default `63`)
- `ore_veins_enabled`: always `true`
- `aquifers_enabled`: patch default `false`, then runtime-adjusted from Earth `generation.aquifers`

## Generation Toggles (Actual Effects)

`generation` toggles are enforced in mixins:

- `caves`, `canyons`, `extra_underground`:
  - filter AIR carvers in `NoiseBasedChunkGenerator.applyCarvers`
  - vanilla and modded canyon/ravine carvers follow `canyons`
  - `cave_extra_underground` follows `extra_underground`
  - all other AIR carvers, including unregistered and otherwise-unrecognized modded carvers, follow `caves` so the default off state cannot leak caves
- `caves`, `extra_underground`:
  - allow tagged underground biome selection below the local Earth terrain surface
- `caves`:
  - vanilla noise caves and biome-provided vanilla/modded carvers are clipped by the Earth terrain surface
- after AIR carving, regardless of aquifer mode:
  - an air cave or canyon that actually opens into an ocean is filled with source water up to sea level
  - inland water retains its mapped band above a closed bed or in an eligible source-water interior; eligible interiors fill actual vertical bed openings down to the first barrier, while complete-small-lake and shore/mixed breaches drain their artificial band
  - ordinary AIR, CAVE_AIR, and fluid openings are recognized from actual block collision geometry, without relying on the column's biome
  - eligible small lakes share a component-wide source height, while unresolved bodies and rivers retain local heights; inland vertical filling stays within certified water columns, and lateral source-producing cave flooding uses ocean connectivity
  - retained inland sources beside horizontal/downward air receive normal fluid updates, including when the chunk contains no ocean seed; owned inland boundaries are scheduled conservatively without reading neighboring carved chunks, and corners receive one mark per pass
  - source and flowing states of the same fluid family can connect the repair; collision-bearing waterlogged solids cannot serve as open passages
  - the incoming ocean water head survives low dry roofs
  - existing reached fluid beside horizontal or downward air beyond a local fill ceiling is scheduled for normal fluid updates, so a mapped source step can produce flowing/falling water rather than a stationary water wall; ordinary upward-facing flat water surfaces need no extra update
  - the source flood remains bounded to the generating chunk, and required boundary updates are deduplicated; only mapped outside profiles are sampled, with at most 64 outside columns and no neighboring chunk-state reads at the CARVERS stage
  - an existing boundary water-family cell in the ocean repair needs no extra update when the neighboring ocean profile guarantees water strictly above its floor and at or below its water head; possible caves at or below the floor, exposed air above the head, and sentinel/out-of-range numeric profiles remain conservative update cases; other default fluid families retain conservative updates
  - source-operator and tile-fetch failures still propagate as generation failures; conservative numeric-profile handling does not swallow missing required source data
  - subsequent vanilla fluid updates can produce flowing or falling water beyond lower source-fill ceilings without raising their mapped source surfaces
- when `aquifers=false`:
  - cave/carver voids below land receive no underground fluid from the global picker, including positive-elevation inland columns whose artificial lake bed lies below sea level; the separate inland pass submerges certified vertical bed openings, and normal surface-water flow can enter exposed openings
  - cave/carver voids below submerged ocean-mask columns receive the configured ocean fluid up to sea level, preventing air caves and suspended water when a cave breaches the ocean floor
- `aquifers`:
  - switches Minecraft's underground fluid-distribution system for Earth chunks; it changes cave fluids, not cave geometry or surface lake features
- `lava_aquifers`:
  - when aquifers are enabled and `lava_aquifers=false`, force a water-only global fluid picker and zero the noise router's separate late-stage lava conversion
- `villages`:
  - blocks structures whose path starts with `village_` in `ChunkGenerator.tryGenerateStructure`

Non-village structures are left unchanged by this toggle layer.

## Tile Services

The runtime uses four services:

- `TerrariumTileService` (active world zoom)
- `TerrariumTileService` recovery instance (fixed zoom 10)
- `EcoregionTileService` (reduced ecoregion tiles)
- `SurfaceWaterTileService` (surface-water tiles at world zoom)

All are backed by `RemotePngTileStore` and share:

- weighted in-memory cache (byte budget) + idle TTL eviction
- disk cache
- in-flight request dedupe
- neighbor prefetch
- retrying HTTP fetch

All three dataset base URLs (`terrain`, `biomes`, `surface_water`) are preset-configurable.

Required data failures abort sampling and propagate to chunk generation. Primary
and supplemental elevation, ecoregion, and surface-water fetch/decode errors must
not produce cached substitute terrain or biomes. Errors loading the bundled ocean
temperature grid also propagate. Known-missing surface-water tiles (HTTP 404/410)
and coordinates outside that dataset's coverage retain their no-inland-water
behavior. Valid zero-elevation samples still participate in bathymetry recovery.

Tile requests publish their shared future before scheduling work and remove it
before notifying waiters, including on failure or executor rejection. Later
requests can retry transient failures; this does not automatically reschedule a
failed Minecraft generation task. Snapshot locks remain registered while any
owner or waiter uses them, including during cache clears.

## Spawn and Border Behavior

`EarthSpawnManager.forceSpawnFromPreset(...)` runs during server startup:

- spawn point is derived from preset `spawn_latitude` / `spawn_longitude` at current zoom
- if `world_border=true`, a square border is applied around `(0,0)` with a 32-chunk inset from map edges

## Platform Hooks

Both Fabric and NeoForge register:

- `ecoregion_tiles` biome source codec
- terrain density-function codecs
- `/tplatlong` command
- startup spawn forcing
- per-tick worldgen diagnostics updates
- `TerrainServices.shutdown()` on server stop

## Java Runtime Requirement

Mod initialization enforces Java 21+.
