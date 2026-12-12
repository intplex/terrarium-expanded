# Stage 3 artifact contracts

This describes the implemented local `region-review` bundle. The [Stage 3 handoff](03-maps-and-artifacts-handoff.md) records validation and live exit-gate status separately. The runner still creates one genuine Earth world through the official Fabric client GameTest; maps, diagnostics and screenshots observe that same world. Stage 4's live capture-request protocol is outside this contract.

## Identity, coordinates and retention

`scenario.json`, `manifest.json` and `results.json` retain `schemaVersion: 1`. Stage 3 adds fields without removing Stage 2 identities, settings or bounds. Consumers should tolerate additive fields. Seeds remain signed 64-bit **decimal strings**, including requested, live and saved values.

Every invocation has a new `build/visual-tests/<run-id>/` directory. `manifest.worldPath` is currently `runtime/earth-world`; this is the actual retained save, not a second newly generated world or a reopened player save. Only the absent, owned fresh-world destination is passed to Fabric's deleting world builder. Runtime retention, tile-cache retention and approved baseline retention are separate. Gradle `clean` can remove everything beneath `build`; copy evidence elsewhere before cleaning.

All regional rasters use the resolved interior, not the halo or a screenshot's visible footprint:

```text
[minX,maxXExclusive) × [minZ,maxZExclusive)
width = maxXExclusive - minX
height = maxZExclusive - minZ
pixel(u,v) = block(minX + u, minZ + v)
east = right (+X); south = down (+Z); north = up
```

For example, with `minX=-17,minZ=-1`, pixel `(16,1)` is world column `(-1,0)`. Images remain north-up regardless of player yaw. Raw maps have one lossless PNG pixel per block column; legends and chunk lines belong to presentation copies. `report.html` displays the mapping and provides a pointer coordinate readout without a server or JSON fetch.

Squaremap full-detail tiles are 512 × 512. Their address is `floorDiv(x,512),floorDiv(z,512)`, with local pixels `floorMod(x,512),floorMod(z,512)`. Thus X=-1 maps to tile -1 at local U=511. Read the effective `fullDetailZoom` and `tilesPath`; full detail is not assumed to be zoom directory `0`. Half-open runner maxima become inclusive squaremap visibility maxima by subtracting one.

## Bundle paths

Paths below are relative to the run directory and survive copying the complete bundle.

| Path | Meaning |
| --- | --- |
| `scenario.json` | Original scenario bytes; actual editable Earth/player-pack settings remain Stage 2's input contract. |
| `manifest.json` | Settings, runtime/code/data identity, exact bounds, observations, policies, save evidence and retained-file inventory. |
| `results.json` | Required-stage outcomes, semantic assertions, independent comparison status and required missing artifacts. |
| `report.html` | Offline report, including explicit missing-output placeholders on failed runs. Embedded metadata avoids `file://` fetch restrictions. |
| `images/surface.png` | Stitched, cropped, decoded and coverage-checked squaremap surface. |
| `images/visible-height.png` | Highest non-air voxel Y, including water, vegetation, canopy and structures. |
| `images/ground-height.png` | Highest accepted ground voxel after the versioned cover/fluid predicate. |
| `images/height-hillshade.png` | Fixed-light hillshade derived from numeric accepted-ground heights. |
| `images/unknown-ground.png` | White means no accepted ground was found; black means a ground voxel was identified. |
| `images/surface-water.png` | Selected exposed-water classes, dry ground, ice or unresolved columns. |
| `images/water-surface-height.png`, `images/water-floor-height.png` | Selected water-top/floor voxel Y; transparent means null/inapplicable. |
| `images/surface-biomes.png` | Actual generated biome IDs mapped through the persisted stable palette. |
| `images/chunk-grid.png` | Presentation copy with actual 16-block boundaries and coordinate labels; never a raw comparison baseline. |
| `images/structure-starts.png` | Biome presentation copy with deduplicated structure-start crosses and bounding boxes. |
| `data/columns.json.gz` | Lossless gzip JSON, one record per interior column. |
| `data/biome-palette.json` | Palette version and `{colors: {"minecraft:<id>": "#rrggbb"}}` legend. |
| `data/structures.json` | Actual valid unique starts, inclusive bounds and declared survey scope. |
| `data/diagnostics.json` | Extraction metadata, policies, measurements and built-in assertions. |
| `data/cave-slices/policy.json` | Ground/fluid predicates, legends, selected slice Y values and vertical-section coordinates. |
| `data/cave-slices/y-<Y>.png`, `y-<Y>.bin` | Selected horizontal masks; negative Y=-32 is named `y--32`. Binary masks are unsigned bytes in Z-major/X-minor order. |
| `data/vertical-section.png`, `data/vertical-section.bin` | X/Y section at the recorded fixed Z. |
| `data/source-archive/` | Optional bounded failed-run candidate tile archive; see provenance below. |
| `captures/<id>.png`, `captures/<id>.json` | Official Minecraft framebuffer plus actual pose, readiness, dimensions, tick and hash. |
| `configuration/resolved-earth-preset.json`, `configuration/datapack/` | Winning complete preset and retained editable player packs. |
| `configuration/squaremap/config.yml`, `render.json` | Effective renderer configuration and live render/write/coverage evidence, including partial failure evidence. |
| `launch.json`, `launch-status.json`, `logs/`, `crash-reports/` | Launch/process/framework evidence; final log hashes are collected after JVM exit. |
| `runtime/earth-world/`, `runtime/squaremap/` | Actual retained save and fresh run-owned renderer output, with locations recorded in metadata. |

Baseline/current/difference images are optional and must only be presented after approved, comparable inputs exist. No baseline is approved automatically, and this implementation does not perform baseline image comparison.

## Manifest and readiness

The manifest preserves Stage 2's `runId`, `scenarioId`, requested seed, `settings`, `serverProperties`, `configurationSource`, `runtime`, active `world`, `savedWorld`, `region`, source/cache `data`, bundled mapping/recovery hashes and comparability records. Saved Earth profiles are decoded directly from NBT with the production codec, so true/false bytes remain booleans in `profile_options` while numeric fields valued 1 remain numbers. The raw `saved_generator` / `saved_dimensions` NBT-to-JSON observation intentionally represents NBT bytes numerically; use the typed `profile_options` for player-setting comparisons. The dependency inventory includes actual loaded bytes; squaremap is an observation-only test-runtime dependency and is absent from player JARs.

Stage 3 adds:

- `squaremap`: pinned version/artifact SHA-256, dimension, sample policy, rectangle, effective visual settings, current-run command/start, processed chunk/region counts, renderer logs, render/write ticks and decoded raster/tile hashes.
- `diagnostics`: extraction/palette versions, actual bounds, snapshot server tick and game time, snapshot/encoding duration, policies, measurements and assertions. The runner also records extraction completion tick and duration.
- `stabilization`: fixed noon/clear-weather presentation and the declaration that fluid, random and entity ticks continue. Observations are sequential, with declared ticks; they do not claim one simultaneous snapshot.
- Save evidence such as `liveSaveCompleted`, `saveCompletedTick`, normal closure, `levelDatPresent` and independent saved settings. A partial save can survive a failed stage without claiming successful save verification.
- `artifacts`: relative path, role, SHA-256, byte count, completeness and sample-policy version, plus decoded dimensions, block bounds or capture pose/readiness where applicable. Required-output expectations are also represented by `results.missingArtifacts`.

`FULL` chunks establish generation readiness. They do not establish client download/render readiness. The runner retains chunk tickets while rendering, extracting and capturing. Generated block/fluid/biome/structure state is read on the server thread into owned snapshot values; image/data encoding runs on a worker while official tick waits continue advancing the game.

Squaremap `1.3.12` is pinned to SHA-256 `3a438ca2f9f5e51490e06bf007d00cc304d3cc574cbd4c9f379b0e70ff48bde3`. Its collector isolates pinned internal access. Success requires a newly started bounded `FullRender`, successful render future, expected processed coverage, terminal completion log, no renderer warnings/errors, a FIFO sentinel after queued writes on the single-thread image executor, equal submitted/executed write counters and opaque scored coverage in every decoded full-detail tile. Render completion alone is insufficient. Old map PNGs are rejected before the render. The final raster is hashed only after stitching and exact cropping.

Screenshots use official pose/thread, chunk-download, chunk-render, resize and screenshot helpers. Their JSON records actual pose, framebuffer dimensions, client/server ticks and readiness observations. Perspective captures do not imply full interior coverage.

Inventory presence and hashes do not upgrade an incomplete owning stage. Corrupt or mis-sized rasters and incomplete capture metadata remain incomplete evidence. The external manifest is the final inventory authority: `manifest.json` and `results.json` are excluded from the self-inventory, and the HTML omits its own artifact hash. Gradle refreshes retained hashes after shutdown has finished appending logs.

## Lossless extraction policy

The current extraction policy is `generated-columns-v1`; palette policy is `vanilla-biome-id-sha256-hsv-v1`. The latter deterministically derives a color from each full namespaced biome ID's SHA-256. Similar colors do not establish biome identity.

`columns.json.gz` has `schemaVersion`, `extractionPolicyVersion`, `bounds`, `order`, `snapshotTick`, `snapshotGameTime` and `columns`. Records appear in ascending Z-major/X-minor order and retain:

- `x,z`, visible Y/block ID/fluid presence; accepted ground Y/block ID and `unknownGround`.
- `surfaceWater`, water top/source/amount, ice Y, contiguous water-run bottom, accepted floor Y, voxel depth and counts of intervening air gaps, other-fluid voxels and waterlogged voxels.
- Actual `biomeId`, `sampleY`, sampled ocean/monument biome-tag flags and tree-cover observation.
- `fluidIntervals`: descending intervals with inclusive `minY`, exclusive `maxYExclusive`, block/fluid IDs, source/amount and waterlogged properties. Adjacent voxels merge only when those properties match.

JSON null means unknown or inapplicable; it never substitutes zero elevation or an empty biome ID. `WORLD_SURFACE` is not used as a bare-ground inference. Accepted ground must be solid, have empty fluid and pass the versioned cover exclusions: logs/leaves/flowers/saplings tags, replaceable blocks, ice, explicit vanilla vegetation/cover names and declared name suffixes. The full list is retained in policies. Trees can raise visible height while their logs/leaves are skipped for ground. Structure blocks can still satisfy the ground predicate; this is an acknowledged ambiguity.

Surface selection skips declared vegetation. The first blocking dry solid prevents selection of water below its roof. Waterlogged cover, open water, ice-covered water, ice without selected water, dry ground and unresolved columns remain distinct. Floor selection preserves interruptions rather than assuming a continuous water column. `waterDepthVoxels` is the difference between top and floor voxel Y; it is not a fractional rendered fluid depth.

Biome lookup uses the completed chunk at groundY+1 on dry land or selected water-top Y, clamped to actual build limits. Unknown-ground fallback uses visibleY+1, then minY. IDs are asserted to use `minecraft:`.

Height grayscale uses the actual fixed build range, never the observed region's min/max. Null heights are transparent. Hillshade uses voxel scale 1, azimuth 315°, altitude 45°, central differences (one-sided at edges), center fallback for unknown neighbors and transparency for unknown centers. `surface-water.png` uses the persisted water legend: open water `#2379dc`, waterlogged `#28b5c5`, ice-covered water `#bce9ff`, ice `#dceeff`, dry `#705c39`, unresolved `#ff00ff`.

Horizontal slices select Y=-32,0,32,62 when within the build range; if none qualify they select minY. Masks are `0=air`, `1=accepted-solid`, `2=water`, `3=lava`, `4=other-fluid`, `5=other-cover`. Their colors and unsigned-byte layout are in policy metadata. Waterlogged voxels are classified by fluid. These are voxel masks, not inferred cave connectivity components.

The vertical section uses `sectionZ=minZ+floor(depth/2)`, width equal to the interior width, and height equal to the build height. Its pixel `(u,v)` is `(minX+u,maxYExclusive-1-v,sectionZ)`; the top is world up. This image uses X/Y coordinates and must not be interpreted using the top-down X/Z mapping.

Structure bounds are the live Minecraft `StructureStart.getBoundingBox()` observation, which can include structure-specific expansion and need not equal a union of raw persisted child-piece boxes. The Arctic audit records that distinction explicitly, including vertically shifted template pieces. Structure records contain namespaced type, start chunk, inclusive 3D bounds, `intersectsInterior` and `startInsideInterior`. They deduplicate by type plus start chunk across the declared interior/halo chunks. Starts outside that surveyed halo can overlap the interior and are not claimed complete. Ocean/monument eligibility flags describe biome tags at the sampled column height, not the monument's complete radius eligibility predicate or a density investigation.

## Optional renderer calibration

`rendererCalibration: true` places seven labeled vanilla material swatches in the already generated northwest halo of the same world. It requires halo>=1 and at most 496 interior blocks per axis. `stage3-material-calibration` exercises it. These synthetic controls are outside the scored interior, with at least eight blocks of separation from its north edge; they are explicitly recorded in the retained save. They do not change the selected profile or generator.

`squaremap.renderBounds` records the 16-block west/north padding used for completion counters. `squaremap.bounds` and `images/surface.png` retain the original scored interior. The live write barrier precedes both the interior crop and separate `images/renderer-calibration.png` crop. That image has its own 16×8 block bounds and pixel mapping. `data/renderer-calibration.json` records placement tick, biome, block IDs, exact coordinates and sampled colors. Its report section is labeled synthetic, separate from the aligned terrain layers. Controls cover grass, persistent oak leaves, contained source water, ice, snow block, sand and stone, on supported blocks near the build ceiling. Ordinary scenarios omit the fixture.

## Results and scenario assertions

`results.status` is `passed`, `failed`, `incomplete` or `unsupported`. A normal terrain run passes only when all required generation/map/extraction/capture/save work and assertions complete. Failures are categorized `terrain`, `configuration`, `infrastructure` or `capture`. Expected invalid-setting scenarios pass only their precise configured diagnostic; later stages are explicitly skipped, and that pass supplies no terrain observation. Unexpected failures produce a nonzero process result. Both `results.json` passed and `launch-status.json` success are needed for a successful invocation.

`stages` records `setup`, `profile`, `generation`, `squaremap`, `extraction`, `assertions`, `capture`, `save`, `report`, with actual start/end timestamps and completion evidence or skip/failure reason. Unreached required stages are incomplete. The Gradle finalizer marks interrupted work honestly and writes a fallback offline report when the game cannot do so. A successful report cannot change a terrain failure into a pass.

Assertions retain ID, expected and observed values, tolerance, `status` and linked artifact/bounds evidence; newer scenario assertions also expose `result`. Built-in diagnostics check vanilla biome IDs, aligned coverage, water floor/top ordering, in-range sample heights and vanilla structure IDs.

The scenario's additive expectations support these explicit measured checks:

| `kind` | Expectation |
| --- | --- |
| `surface-water-fraction` | Selected-water column fraction is within inclusive `min,max`. |
| `ground-height-range` | Known ground extrema fit inclusive `minY,maxY`, and unknown-column fraction is at most `maxUnknownFraction`. |
| `neighbor-ground-step` | Maximum known-ground cardinal-neighbor difference is at most `maxStep`. Apply only where the scene establishes that expectation. |
| `sampled-biomes` | Every declared namespaced ID occurs in actual surface samples. |
| `structure-count` | Valid unique starts of `structureId` in the surveyed interior/halo satisfy inclusive `min,max`. |

The existing `active-earth-profile` and `all-requested-chunks-full` expectations remain. The extractor records extrema, maximum neighbor and chunk-boundary steps with a location, water/biome counts, canopy coverage, unknown-ground counts and structure counts. Measurements do not impose a universal cliff threshold. The deliberate-failure scenario uses an impossible ground-height expectation; its failure is expected during demonstration but it intentionally returns a failing terrain-run result.

`comparison.status` is independently `passed`, `failed`, `not-comparable` or `not-requested`; the current implementation uses `not-requested` with an explanation because there is no approved baseline comparison. For compatibility, Stage 2's `baselineComparison.status: "not_requested"` and `manifest.comparability.baselineComparison` retain their original underscore spelling. Do not replace or conflate those fields. Matching prior-input fingerprints are evidence of candidate comparability, not accepted image differences or request-order independence.

## Provenance, archive and limits

The normal data mode stays `online-cache`. `data.before/after` inventories cache-relative identities, hashes, sizes, known-missing versus PNG/recovery kind and origin observations. They conservatively include startup, prefetch and recovery files; exact consumed tiles, requests and acquisition times are not observed. The fixed ecoregion source zoom, lower-zoom recovery assets, biome mapping and ocean-temperature bytes retain their own recorded identities. Changed source hashes must be reviewed as data changes before claiming deterministic code regressions.

The optional `SourceArchive.archive(run,data)` helper preserves selected candidate bytes under `data/source-archive/` for failed runs. It prioritizes newly observed/changed candidates and missing markers, retains at most 256 files and at most 16 unchanged PNG samples, and caps the archive at 32 MiB (31 MiB payload plus a 1 MiB metadata allowance). `archive.json` distinguishes retained files, skips, hashes and incomplete selection. This does not copy the whole cache or claim a complete world-input archive. It accepts only numeric terrain/ecoregion/surface-water tile paths. PNG bytes remain exact; missing-marker URI text is removed, numeric HTTP status and original source hash are retained, and the sanitized marker gets its own hash. Portable archive metadata contains no source URLs or credentials.

Current region limits remain 512 columns per axis, halo 0–8 chunks and bounded runner submission concurrency 1–8. World generation, startup searches, dependencies and client viewing can request chunks beyond the declared footprint. `generationTicks` and `mapTicks` allow 20–36000 ticks; client `renderTicks` allows 20–6000. The GameTest task also has a separate fifteen-minute wall-clock timeout. Snapshotting scans the full build height and can be expensive for large/tall regions; timings make that cost visible. No hosted service, live agent capture session, biome-addon suite, baseline approval or issue-specific density/connectivity conclusion is supplied by Stage 3.
