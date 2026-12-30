# Terrarium Expanded Worldgen (Current)

This document describes the worldgen currently implemented in `common`, `fabric`, and `neoforge`.

For server installation and configuration, see [SERVER_SETUP.md](SERVER_SETUP.md). Both default
and customized servers use `terrarium_expanded:earth`. The enabled starter datapack replaces that
bundled preset resource with an editable copy; Minecraft's normal datapack priority rules apply.

## Overview

Terrarium Expanded uses five data layers to generate Earth terrain and biomes.

1. Terrarium elevation PNG tiles (AWS Terrarium)
2. Reduced WWF ecoregion PNG tiles (color -> biome lookup)
3. Global surface-water seasonality PNG tiles (inland-water and bathymetry gating)
4. WOA23 mean annual SST grid (ocean biome temperature tiering)
5. Regional OpenStreetMap coastline masks (Canadian Arctic and Greenland land and ocean classification)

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
- `coastline_base_url`
- `terrain_fixes`: `isolated_columns` (default) or `none`
- `world_border`
- `spawn_latitude`
- `spawn_longitude`
- `biome_integration` (`auto`, `vanilla`, `biomes_o_plenty`, `regions_unexplored`, `natures_spirit`; legacy `expanded` reads as `biomes_o_plenty`)
- `inland_water`: `enabled` (default `true`), `min_water_months` (default `10`, valid `1–12`), `water_suppression` and `water_infill` (both default `true`)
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
- active tile services (`terrain`, `recovery`, `ecoregion`, `surface-water`, `coastline`)
- `TerrainService.RuntimeState` caches and dedupe sets
- startup-loaded runtime performance config from `<gameDir>/config/terrarium-expanded.properties`
- regional terrain recovery rules loaded at startup from the bundled [bad_tile_recovery.geojson](../common/src/main/resources/data/terrarium_expanded/terrain/bad_tile_recovery.geojson), optionally merged with `<gameDir>/config/bad_tile_recovery.geojson`

`TerrainServices.runtimeGeneration()` increments whenever the context is replaced; thread-local hot-path caches (`EarthSamplingFacade` / `EcoregionBiomeSource`) invalidate against this generation counter.
Thread-local sampling caches are also idle-cleared using `memory.local_idle_seconds`.

### Service rebuild rules

- Changing the zoom or any effective tile URL rebuilds tile services under a shared tile I/O executor.
- shape-only changes (`max_mountain_y`, `ocean_floor_y`, `sea_level`, height modes) still replace runtime context but reuse service instances
- supplemental terrain source services are instantiated only when required by:
  - GeoJSON recovery rules for the active world zoom
  - ocean-zero bathymetry recovery source zooms `10` and `8` (world zoom `>= 11`)

### Regional terrain recovery

Terrain data sources support zooms `6`–`12`. Earth worlds support zooms `8`–`12`.
Each GeoJSON feature chooses a `resolver` and supplies a `settings` object in its properties.
For example, the Canadian Arctic feature uses the following properties.

```json
{
  "name": "Canadian Arctic and Greenland",
  "resolver": "osm_coastline",
  "settings": {
    "source_zoom": 6,
    "min_target_zoom": 8,
    "max_target_zoom": 12
  }
}
```

Both resolvers require an integer `source_zoom` lower than the minimum target zoom.
The optional target bounds default to 9 and 12. Unknown settings, nulls, mixed flat and nested
zooms, invalid types and reversed ranges fail validation. Existing bathymetry files without
a named resolver can retain flat zoom fields. A bad bundled definition fails startup. A bad
external file is logged and ignored as a unit.

- `bathymetry` is the default for rules without a resolver. It covers every intersecting target tile.
  Positive primary elevations stay unchanged. Nonpositive samples use ocean-clamped bilinear
  interpolation. A negative primary depth survives when the coarse source resolves to zero.
  Canada East Coast uses zoom 7. Canada West Coast and the Gulf use zoom 8.
- `osm_coastline` applies only to columns inside the polygon, including any exclusions for holes.
  It takes precedence over tile-wide bathymetry. If rules of the same kind overlap, the lowest
  matching `source_zoom` wins. The Canadian Arctic uses zoom 6 for depth at world zooms 8–12.

Within the Canadian Arctic rule, OSM determines the ocean boundary even when the primary
elevation is positive offshore. Positive land elevations stay unchanged. On confirmed
land with a nonpositive primary elevation, the sampler tries progressively finer
Terrarium grids through zoom 12 and starts from the first positive result. Near
the recovered area's edge, a bounded transition matches neighboring positive
primary land elevations without changing those primary samples or ocean columns.
If every finer sample is nonpositive, the land stays dry at 0 m. These requests use the shared
source cache and recovery budget; unavailable required elevation fails sampling.
The rule covers the Canadian Arctic, Nares Strait and Greenland. The eastern
boundary lies offshore at 11.25°W north of 72°N. It turns southwest before
Iceland and reaches 59°N south of Greenland. The previous 45°W cutoff crossed
the ice sheet, where some Terrarium zooms report negative heights. Applying
the same land recovery across the island avoids a straight ocean edge there.
Inland-water processing still runs. An ocean floor that already leaves two or more blocks of
water retains its primary depth. For other ocean columns the resolver samples the configured
source, limiting each of the four bilinear inputs to at most 0 m. If the result is zero, it keeps
any negative primary depth. The mapped bed leaves space for at least one water block wherever
`ocean_floor_y` permits. This protects channels narrower than the depth grid.

The [OSM masks](../tools/coastline/README.md) use a fixed zoom 12 grid stored in zoom 6 regions.
Changing the depth zoom leaves the mask resolution unchanged. The default source is the
[worldwide CloudFront dataset](https://d127t6piqu53ls.cloudfront.net/osm-coastlines/v1/manifest.json).
**Advanced → Source URLs → OSM Coastline Base URL** sets `coastline_base_url` on the world.
Worlds with a saved URL keep that source. Worlds without one use the default.
The runtime property `tiles.coastline.base_url` overrides `TERRARIUM_COASTLINE_BASE_URL`,
which overrides the world's URL. These overrides leave the
saved value intact. A blank override selects ordinary bathymetry.

Only terrain samples inside an active coastline rule request masks. The resolver computes
`6/X/Y.bin.gz` directly, without a manifest request or neighbor prefetch. Concurrent lookups
share one load per region. With structures enabled, placement searches can sample distant
regions during startup. Earth worlds with structures disabled skip that initial search.
At zooms 8 through 12, the resolver samples every
16th, 8th, 4th, 2nd or 1st cell in each direction on the same zoom 12 grid.
The shared tile workers download and validate required regions on demand, cache the
compressed bytes on disk by endpoint, and keep decoded regions in one third of the recovery
budget, capped at 8 MiB, with the tile idle TTL. Missing or invalid required masks and
unavailable depth tiles fail sampling. Later requests can retry.
The default dataset covers the entire Web Mercator grid. The bundled rules enable OSM recovery
only in the Canadian Arctic and Greenland envelope. Changes affect newly generated chunks.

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
4. Apply the matching [regional terrain recovery](#regional-terrain-recovery) rule, checking the column for an OSM rule before looking up tile-wide bathymetry.
5. Optionally sample surface-water data (needed for inland-water analysis and/or bathymetry recovery).
6. At zoom 11+, columns without an OSM decision can use automatic recovery when these conditions hold.
   - sampled meters are exactly `0.0`
   - ecoregion pixel is no-data (`#000000`)
   - sampled surface-water pixel is water
   - source zoom `10` is tried first, then source zoom `8` if zoom `10` is unavailable or still resolves to `0.0`
   - repeated source-pixel neighborhoods are memoized within each chunk snapshot; known all-zero source neighborhoods are skipped on later samples in the same snapshot
7. Convert meters to terrain Y with `EarthGenConfig.mapMetersToTerrainY` using the active height settings. For OSM ocean columns, enforce the shallow bed limit described above.
8. Build per-chunk snapshots in `TerrainChunkSnapshotBuilder`:
   - sample grid: `54 x 54` for default isolated-column correction, or `40 x 40` when `terrain_fixes` is `none` (16x16 chunk plus required source/relief margin)
   - inland-water interior certificate from raw mapped heads and source coverage, before terrain or lake-level smoothing
   - spike suppression via `TerrainMetricsKernel.suppressIsolatedSpikes`
   - channel metrics via `TerrainMetricsKernel.computeMetricsAt`
9. Inland-water analysis (`InlandWaterAnalysis`) computes water coverage and bed depth. `InlandLakeResolver` additionally resolves small, complete source-water components with broad interiors and low relief. Eligible components share one median mapped water level and a source-coordinate identity across chunk boundaries. Narrow, steep, oversized, ocean-connected or unresolved components retain per-column river behavior. The resolver reads source samples directly rather than acquiring neighboring chunk snapshots.
10. Post-noise envelope enforcement (`EarthTerrainEnvelopePostProcessor`) removes any vanilla aquifer barriers or other noise-stage blocks above the exact mapped Earth solid top. Ocean-mask columns receive ocean fluid below sea level; land receives air. Lowering an inland lake bed below sea level does not turn that column into an ocean.
11. Post-noise inland-water fill (`InlandWaterChunkPostProcessor`) retains the mapped source-water band above an actual closed upper collision face or in an eligible unresolved-water interior. Such an interior with an open bed also fills its actual vertical air/passable-water shaft down to the first barrier or build minimum. A sealed cave beneath an intact bed remains sealed. Complete lakes keep their earlier cave-first bed policy through NOISE, CARVERS and feature generation.
12. After AIR carvers finish, the envelope and early inland bed policy run again. Complete-lake and shore/mixed bed breaches drain ordinary water from their mapped band; eligible unresolved interiors preserve their water band and connected vertical shaft. Retained source fronts receive normal flowing/falling water updates. `EarthSurfaceWaterCavePostProcessor` separately fills open air and passable same-family fluid connected to an ocean within the generating chunk. Each column's mapped ocean or terrain surface limits eligible voxels; low dry roofs preserve the incoming ocean head. Collision-bearing waterlogged blocks are barriers. Air above the local ceiling, sealed caves, solids, lava, and other fluid families are preserved by the ocean pass.
13. At LIGHT entry, new complete-lake cave infill can submerge the supported flat-water interior described below. The three-by-three feature-write neighborhood has finished decoration at this boundary, so new water cannot enable extra terrain/material features. Only real newly generated `ProtoChunk`s still at `INITIALIZE_LIGHT` qualify; loaded full chunks, imposter chunks and other phases are skipped before source sampling. The pass writes only air/water in its supported complete-lake columns and schedules their fronts for normal fluid updates before lighting. Inland sources do not seed a lateral source flood into dryland caves.

Note: if any in-bounds sample in a snapshot lacks an available surface-water tile, inland-water fill is disabled for that snapshot.

The production sampler builds the same inland mask for Minecraft, lake searches
and the terrain preview. A blue pixel must first meet `min_water_months`.
At world zooms 8–10, downsampled tiles can carry that color far into a faint
fringe. The sampler uses PNG opacity as a coverage heuristic, in bands of 16
on the 0–255 scale. It accepts values from 128 up and rejects values below 64.
For values 64–127 it checks the eight adjacent source pixels:

- A narrow channel needs two opposite neighbors with opacity at least 32 and
  two weaker banks on the perpendicular axis. If both neighbors reach 64,
  one bank may tie the center. Both diagonal axes count.
- A small pool can have a peak stronger than all its neighbors. At 96 or above,
  a peak can tie with its neighbors, preserving flat cores and wider channels.

Neighbors below the month threshold or without recognized water contribute
zero support. Unknown pixels retain their unknown status. A missing neighboring
tile cannot establish a peak or channel. The check crosses tile seams at the
same zoom and never requests higher-resolution imagery. At zooms 11–12 the
month threshold alone determines source water. The direct seasonality probe,
bathymetry gate and terrain repair use the original seasonality reading at
every zoom. In replay, `sampledSurfaceWater` reports that reading and
`rawSurfaceWater` reports the candidate before inland refinement.
This changes newly generated terrain and previews. Existing saved chunks keep
their blocks.

Unresolved source-water interiors require all 41 cells in a Manhattan-radius-4 neighborhood to be known in-bounds inland water at the configured `min_water_months`, with no ocean-mask cells and at most two blocks of raw mapped-height spread. This uses the existing snapshot margin before terrain/lake smoothing and performs no extra source I/O. The fallback `RIVER` label does not establish geographic river identity.

For a complete `LAKE`, `water_infill` can enable a stronger width-connected flat-water certificate before lighting. Each traversable column needs all 41 raw wet cells in its radius-four diamond to equal the resolved lake head exactly. Its four-connected interior lobe must contain a radius-eight diamond of 145 raw wet cells at that same head. The resolver computes this immutable membership from its already complete bounded source component, without more source queries. Narrow lobes without such a core, shore columns, mixed heads and inferred water stay excluded. Disabling `water_infill` restores cave-first behavior for all complete lakes. This changes submersion eligibility without changing their mapped beds or levels. Deferring the new infill past neighboring feature generation preserves earlier terrain/material decisions. Normal fluid mixing and gravity remain ordinary Minecraft behavior.

The stored `inlandWaterInterior` flag records the applicable source certificate rather than actual cave blocks or geographic lake identity. Source-based diagnostics retain mapped band bounds; a carved vertical shaft's lower extent depends on actual block barriers and must be measured from generated blocks. Normal fluid ticks can carry flowing/falling water beyond the source mask.

Lake decisions use complete four-neighbor water components, capped at 4,096 wet cells and 128 blocks per axis. Conservative geometry, elevation-spread and bank-height checks prevent narrow rivers or water with an unobserved shoreline from being flattened. A chosen lake level cannot exceed the lowest observed dry bank. Existing lower beds are retained, while beds above the new water level are cut enough to hold water. These are source-derived lake candidates, not authoritative geographic lake IDs. This policy does not infer a level for an arbitrarily large lake or a connected river network.

The lake-decision cache reserves at most 1 MiB, or one sixteenth of the configured snapshot budget, within the existing snapshot memory domain. It follows runtime clearing and snapshot TTL expiry. Component decisions do not depend on chunk request order or the subset visible inside a chunk's `40 x 40` or `54 x 54` sample window. Source data failures still propagate. Unavailable component boundaries remain unresolved.

Lake searches with disjoint search windows can read sources concurrently.
Overlapping searches wait and recheck the shared decision cache. Clearing
the cache waits for active searches to finish.

## Isolated terrain and water corrections

All three controls are enabled by default and saved with the world:

```json
"terrain_fixes": "isolated_columns",
"inland_water": {
  "enabled": true,
  "min_water_months": 10,
  "water_suppression": true,
  "water_infill": true
}
```

The Earth customization screen and biome-source JSON can disable them independently.
Use `terrain_fixes: "none"`, `water_suppression: false` and/or `water_infill: false`
to select OFF. Explicitly serialized OFF values remain OFF. Missing fields,
including fields absent from legacy saves, use the new enabled defaults; an old
value omitted by an earlier default-valued codec cannot be distinguished from an
unset value. A legacy source with no `inland_water` object still captures its legacy
runtime `enabled` and `min_water_months` values, with the new correction defaults.
These changes affect newly generated chunks rather than rewriting stored terrain.

`isolated_columns` runs after the existing large-positive-spike filter. It caps
a strict one-block peak only when its eight DEM neighbors have at most one block
of relief, none is ocean, and neither the center nor those neighbors have raw
mapped water. The water exclusion preserves small shoreline shelves and islets.
A larger strict peak must rise at least four blocks
above its highest neighbor; the middle six neighbor heights must have at most two
blocks of relief, with at most one ocean neighbor. A second singleton certificate
also permits a rise of at least four when all eight peers are non-ocean and six
are within two blocks below their maximum, tolerating two low source anomalies.
Both caps use the highest observed neighbor.

A bounded component rule handles adjacent mixed-height spikes that would otherwise
support each other. It requires complete eight-connected closure of at most eight
cells spanning at most five blocks per axis, a peak at least four blocks above the
observed perimeter maximum, and at least three quarters of that perimeter within
two blocks below the maximum. Complete five-by-five medians at every member must
agree on component membership. Members only one block above the resulting cap
stay unchanged. This preserves small shoulders while reducing the taller anomaly.

A two- or three-block component peak needs additional water evidence: a member
that would be lowered must be positively known wet, all member medians must be
identical at the cap or one below it, and a direct component contact must reach
sixteen connected known-wet cells at that ambient level. The support region is
the intersection of every member's existing six-block observation window. This
keeps the same sample margin, preserves one-block wet shelves and dry small
knolls, and does not treat unknown pixels as water.

An isolated deep ocean-classified cell can rise only to the lowest neighbor when
all eight neighbors are non-ocean and at or above sea level, the drop exceeds four
blocks, middle-six relief is at most two, and the center has known mapped water.
If the lowest neighbor equals sea level, at least four neighbors must be strictly
above sea level and the whole 5-by-5 raw-mask neighborhood must be observed, with
no other ocean cell. The outer ring checks raw bounds/classification, not filtered
outer-ring heights. This changes the accepted ocean mask while leaving raw source
bytes separate. These local heuristics are not authoritative geographic repairs.

The default mode uses a 54-by-54 sample grid and a 19-block margin: twelve blocks
for relief metrics, six for a far component member and its median, and one for the
legacy filter. Selecting `none` retains the original 40-by-40 grid and 12-block margin.
Each filter evaluates an unchanged input plane; corrections do not depend on scan
order.

The initial pixel rules remove a lone wet candidate surrounded by eight known dry
pixels, lower a one-block source-head peak over eight equal-head wet neighbors, or
fill a known dry/subthreshold pixel enclosed by eight equal-head wet neighbors
when center terrain is no higher than their level and the existing bed is strictly
below it. A dry block already occupying that water level is retained. These rules require all nine
pixels to be available, recognized and non-ocean under the original source mask.
Transparent, gray no-data and unrecognized pixels remain unknown. Recognized
pixels retain their seasonality reading and known status even when the coarse
coverage check excludes them from inland water.

A separate source-head pass uses accepted terrain and ocean classification with
the unchanged raw water observations. It considers only known raw-wet `RIVER`
centers whose current head still equals the accepted terrain head, and finds their
complete four-connected equal-head plateau. A plateau can span at most five blocks
per axis. Water suppression can lower a plateau of at most eight cells by one
block when every outside wet contact has exactly that lower head, and a contact
reaches at least eight connected lower-head cells and at least twice the plateau's
area within Manhattan radius three. Suppression retains the previous bed exactly.
If that bed is below the lower head, water can lower into the existing space.
If the bed occupies the lower head, the water candidate is removed instead,
exposing the existing shore shelf. Suppression never excavates a bed to fit water,
and removing a lone wet candidate does not add soil up to the raw terrain height.

Suppression also removes small perched source patches with mixed heads or lower
draining outlets. Their complete four-connected upper-water component must contain
at most eight cells spanning at most five blocks per axis. Every member's original
mapped bed must be at or above the supported lower body head and below its own
head. At least two distinct known lower wet contacts are required; one contact
must reach sixteen connected known-wet cells exactly at the lower head within
the common six-block source observation window. Observed candidate lower heads
are tried highest first.

Known wet and seasonal/dry lower outlets can drain this patch; they never supply
the positive donor proof. Unknown low banks, unknown wet cells, unavailable data
and ocean contacts prevent this correction. Unknown dry pixels can serve only as
modeled solid banks at or above the lower head. The resulting `NONE` candidate
retains its existing bed exactly. The pass reads an immutable copy of the initial
water-analysis beds, so a deeper upper pool cannot be mistaken for a disconnected
perched source, and earlier corrections cannot support later ones.
A contacted dry cell eligible for the existing upper-head pixel infill also
blocks suppression, since it could otherwise refill the removed patch.

Water infill can raise an enclosed low-head plateau of at most four cells by one
block when all outside wet contacts have that higher head and a contact reaches
at least sixteen connected higher-head cells within Manhattan radius three. It
retains the previous bed. This larger donor requirement prevents a small removable
high cap from serving as the donor for a low pocket. Another wet head, higher
feeder, lower outlet, missing boundary or accepted ocean cell prevents the correction.

All wet plateau and support cells must be known and available. A dry boundary can
have an unknown GSW pixel only when its available modeled terrain is at or above
the resulting water head: it serves as a modeled bank, without inferring unknown
water. This is a source-head/terrain certificate, not an observation of carved bank
blocks or final fluid connectivity. Decisions read immutable inputs and never use
earlier water decisions as evidence. The fixed block bounds also apply at other
Earth zoom levels; the rules do not identify a whole geographic water body.

Complete small `LAKE` decisions are preserved; an initially inferred raw-dry cell
inherits a neighboring positive `LAKE` only if the common level agrees. Source-head
plateau correction skips `LAKE` and inferred raw-dry centers. Both optional water
corrections preserve their input bed exactly. This guarantee applies after the
existing lake-depth/lake-level calculation and separate terrain correction;
it does not equate the bed to original AWS elevation. Retained water has a bed
below its head; a suppressed `NONE` candidate has no artificial water band.
The original 41-cell interior certificate is computed before these
corrections and is never expanded by infill. Physical bed support, cave priority,
ocean flooding and ordinary flowing-water updates remain separate. Actual carved
bed openings can still drain an ordinary mapped band, so a corrected head does not
promise actual water placement. The rules preserve larger or continuing gradients
and do not guarantee that later flowing water stays below every mapped head.

Water infill also has a separate, small physical repair after AIR carving: one
missing mapped-bed cell can receive source water if it has a fluid-free full
collision cube immediately below it and the original known wet center plus two
opposed known wet non-ocean peers all have raw mapped heads equal to the accepted
head. It repairs only that one bed voxel, without refilling a drained candidate
band, extending a shaft, overwriting vegetation or another fluid, or using an
inferred raw-dry center. A source-head correction that changes the accepted head
away from the raw head cannot use this raw-support repair. Native fluid updates
decide whether water returns above it. The optional bed repair skips deeper
breaches; the existing interior and ocean submersion policies still apply.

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
  - inland water retains its mapped band above a closed bed or in an eligible unresolved-water interior; those interiors fill actual vertical bed openings, while complete-lake and shore/mixed breaches drain their artificial band until the separate pre-light complete-lake pass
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

The runtime uses the following remote PNG services.

- `TerrariumTileService` (active world zoom)
- `TerrariumTileService` recovery instances (one per required source zoom)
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
