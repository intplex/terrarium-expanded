# Read results and retain evidence

Each run owns `build/visual-tests/<run-id>/`. The HTML report is an offline view of recorded observations; inspect the numeric files when measuring a defect. A complete bundle can be read after the test stops. Reading retained evidence does not require an enabled visual backend.

## Establish the outcome first

A normal successful region run has `results.json.status=passed` and `launch-status.json.status=success`, with required artifacts complete and normal save/closure recorded. A failed run can still contain valuable screenshots or a partial world. Keep its failure status. The expected-invalid-input catalogue cases can pass without a world because they test a precise setup rejection.

Live reviews also retain immutable initial metadata under `review-baseline/`. Original maps and initial captures remain intact while the root manifest/results/report proceed through final save and publication. Use `report.initial.html` to view the initial report with its original relative links. Capture receipts are separate from parent-run success; acceptance is not completion.

| Path inside a run | Use |
| --- | --- |
| `scenario.json`, `configuration/resolved-earth-preset.json` | Requested bytes and effective complete Earth settings. |
| `manifest.json`, `results.json` | Actual seed/profile/runtime, bounds, observations, assertions, artifact inventory and missing-output status. |
| `launch.json`, `launch-status.json`, `logs/`, `crash-reports/` | Code/dependency identity, process result and failure diagnosis. |
| `images/surface.png` | Complete scored squaremap surface, one pixel per block column. |
| `images/ground-height.png`, `images/visible-height.png`, `images/height-hillshade.png` | Ground, highest visible voxel and derived presentation. |
| `images/surface-water.png`, `images/water-surface-height.png`, `images/water-floor-height.png` | Selected water classes, top and accepted floor. |
| `images/surface-biomes.png`, `data/biome-palette.json` | Actual biome IDs and persisted color legend. |
| `images/chunk-grid.png`, `images/structure-starts.png` | Presentation overlays; do not treat their drawn lines as terrain. |
| `data/columns.json.gz`, `data/diagnostics.json` | Lossless generated-column records, numeric measurements, policies and snapshot clocks. |
| `data/source-samples.json.gz`, `data/investigation-inputs.json` | Separate production source references, mapped water/ceilings and configured recovery context. |
| `data/source-provenance.json.gz` | Optional bounded post-generation production replay, enabled by `run --source-provenance`; raw/effective elevation, source identities and recovery decisions. |
| `data/structures.json`, `configuration/vanilla-monument.json` | Actual structure starts/bounds and resolved vanilla placement/tag/resource evidence. |
| `data/cave-slices/`, `data/vertical-section.png`, `data/vertical-section.bin` | Fixed-Y masks and a fixed-Z X/Y section, with recorded legend/layout. |
| `captures/<id>.png`, `captures/<id>.json` | Official framebuffer and actual pose, readiness, tick, dimensions and hash. |
| `capture-sessions/<requestId>/` | Live requests, terminal receipts, observation manifests and additional screenshots. |
| `cache-session.json`, `runtime/cache/terrarium_expanded/` | Candidate source/cache identities and actual retained source bytes. |
| `runtime/earth-world/` | Actual saved world. A failed run may contain only a partial save. |
| `reviews/` | New HTML/JSON/Markdown findings, overlays, optional geographic figures and proposed camera requests. |

## Read the coordinate and sampling policies

The scored bounds are half open. Raw top-down pixel `(u,v)` is world column `(minX+u,minZ+v)`, east right and south down. The halo is generated context outside the scored maps. A screenshot is a perspective view with a separate recorded pose and coverage footprint.

Use numeric column Y values for exact steps, not grayscale brightness. `visibleY` includes canopy, fluids, cover and structures. `groundY` excludes versioned vegetation, ice and other cover but can still include structure blocks. Read `unknownGround` and nulls; null is not elevation zero. A water-floor/land transition can look like a large ground step while the visible ice or water surface stays level.

`fluidIntervals` preserve source/flowing/waterlogged distinctions and height intervals. The selected surface-water class is different from all buried fluid cells. Fixed-Y slices and the one vertical section do not describe the full 3D air graph. Water-bearing-cell adjacency is not proof of an open hydraulic passage through waterlogged collision shapes or under a valid propagated water head. A bounded graph touching its edge is unresolved outside that volume. Aquifers may create water independently of surface-source repair; aquifers OFF does not promise dry submerged or surface-connected caves.

The separate [`verify --aquifers` experiment](aquifer-behavior.md) retains paired
fluid snapshots at the common pre-probe phase. Its
`probes/aquifers/result.json` links both world IDs, input comparisons, exact
changed half-open Y intervals and signed per-column maps. Direction is always
enabled minus disabled, including when the primary has aquifers disabled.
Dry cells must have explicit observed coverage; gaps are excluded rather than
filled as dry. Water, lava, waterlogged, flowing and source counts overlap where
their properties overlap and are split above, at and below the modeled bed.
These snapshots do not establish a fluid's generation stage or equal fluid tick
age across worlds. Surviving water may reflect ocean repair, inland submersion
or later flow.

The separate [`verify --water-placement` observation](water-placement.md) joins
one actual block snapshot with full-resolution production water references.
Its `probes/water-placement/result.json` links the lossless rows, categorical
agreement map and signed actual-minus-mapped water-top map. Read the clipped
half-open candidate interval, observed gaps and coverage denominators before
interpreting an absent wet cell. Waterlogged plants, ice, other fluids and
water below the mapped band retain separate observations. Such lower water
can be legitimate shaft, bed infill or cave water. Original preview samples
and newly sampled model references have separate phases and input attribution;
an unsampled preview column never becomes a matched preview value.
`absentCells` counts dry observed candidates, while `absentPlainWaterCells`
also includes waterlogging, embedded water, ice and other fluids. Unknown
candidate coverage enters neither dry count. Production has no independent
generation-version identifier, so the recorded null version leaves attribution
unresolved even when other recorded comparisons match.

Structure records deduplicate actual valid starts by type and start chunk. For density, count starts whose chunk origins lie inside the scored interior. Halo starts help with spacing, but an unobserved start beyond the survey can be nearer. Report nearest-neighbor edge censoring and sample size. Column biome tags are sampled eligibility context, not the entire structure placement predicate or an expected density.

The source-reference export is supporting input evidence, not actual blocks. Configured per-tile recovery zoom does not prove a replacement was applied to every column. Optional source provenance records a new bounded production replay after generation; it does not trace original chunk-generation consumption. Cache inventories include restored, prefetched, startup and recovery candidates; they do not trace exact consumed requests. Preserve source URLs, bytes and hashes before attributing a difference to code. Read the [replay limits](diagnostics.md#record-source-decisions-when-needed) before using its decisions as causal evidence.

Source references with `policyVersion: production-source-reference-v11` distinguish accepted mapped candidates, ocean cave repair, raw-water submersion eligibility and local terrain/water corrections. The header records `terrainFixesMode`, effective `waterSuppressionEnabled`/`waterInfillEnabled`, `sourceRefinementPolicy`, `waterHeadTopologyPolicy`, `lowWetTerrainPolicy`, `perchedWaterSuppressionPolicy`, and `completeLakeSubmersionPolicy`. All three controls default enabled; explicitly serialized `none`/`false` values remain supported. Missing fields, including those omitted by a legacy default-valued codec, use the new defaults. Water options still require master inland placement to be enabled. The headers describe possible rules and active options, not a per-column record that every rule ran.

V11 keeps the V10 complete-lake infill timing and adds two bounded source rules. A two- or three-block terrain peak needs a known-wet modified member, identical member medians, and sixteen directly connected known-wet ambient-level cells in the common radius-six observation window; dry knolls and one-block shoulders remain protected. Additional perched-water suppression requires a complete upper patch of at most eight cells/span five, every original mapped bed at or above an observed lower body head, two known lower wet contacts and sixteen connected donors exactly at that lower head. Known lower wet/seasonal drainage does not provide donor support. Unknown low banks, unknown wet cells and ocean remain excluded. Initial water-analysis beds are immutable evidence, and suppression removes only the mapped source candidate while preserving every bed. Earlier V10 bundles keep their original policies, source values and outcomes.

V10 keeps V8/V9 source geometry but applies new complete-lake cave infill at LIGHT entry, after the three-by-three FEATURES write neighborhood and before lighting. NOISE and CARVERS retain the earlier complete-lake policy, so extra water cannot enable water-dependent terrain features such as gravel disks. The late pass accepts only fresh real `ProtoChunk`s at `INITIALIZE_LIGHT`, skips loading/full/imposter chunks before sampling, filters only supported complete-lake columns, updates their height/light state and schedules normal fluid fronts. Later gravity and water/lava reactions remain separate observations. V8/V9 intermediate bundles retain their original policies and outcomes.

V9 keeps V8 source geometry and flags but defers complete-lake cave infill until after surface materials and AIR carvers. The NOISE pass still fills ordinary bands above closed beds and preserves existing unresolved-water interior behavior, while complete-lake breaches retain their prior cave-first treatment until CARVERS. The eligible complete-lake band and shaft then fill without changing the surface stage's water context. This separates the new cave repair from earlier underwater material selection; physical saved-block checks still distinguish source placement, material swaps and gravity.

V8 retains V7 bed-preserving water corrections and adds bounded mixed-height terrain components. Complete eight-connected islands of at most eight cells/span five can cap at the observed perimeter maximum with consistent five-by-five member medians, a peak rise of at least four, and three quarters of perimeter observations within two blocks below the cap. Members only one block above the cap remain unchanged. A separate tall-singleton rule accepts six of eight peers near their observed maximum with no ocean neighbors. The default sample margin is nineteen blocks so metrics include every component, median and legacy-neighbor dependency. These are optional terrain heuristics, separate from water-only bed preservation.

V8 also permits `water_infill` to submerge a complete `LAKE` only inside a width-connected flat-source lobe. Traversal needs a strict radius-four diamond of 41 raw wet cells at exactly the resolved lake head; its four-connected lobe needs a strict radius-eight core of 145 such cells. The immutable compact certificate comes from the already complete bounded raw component without additional source queries, is shared with the cached lake decision, and changes no mapped bed or lake level. Shore cells, narrow lobes without a core, mixed raw heads and inferred water stay excluded. Infill OFF retains the earlier complete-lake cave priority. Unresolved fallback `RIVER` interiors retain their original 41-cell/spread-two rule. `inlandWaterInterior` records the applicable eligibility, not proof of actual cave containment; normal fluid flow remains a separate observation.

`terrainY`, beds and `oceanMask` are accepted production references. Isolated-column correction can reclassify a raw isolated ocean inversion as land. Eight non-ocean neighbors may be at or above sea level; when their minimum equals sea level, the repair additionally requires four strictly higher neighbors and a complete observed 5-by-5 raw-mask neighborhood without another ocean cell. Original DEM meters and raster classifications remain separate raw-source/replay evidence. `mappedWaterSurfaceY` and generic `permittedWaterCeilingY` retain candidate context; they do not establish physical bed support or bound later flowing water. `repairSeedSurfaceY` and `oceanRepairCeilingY` describe accepted-ocean-only source-flood eligibility.

V7 retains the bounded plateau geometry and support rules below, but both optional water corrections now preserve their input bed exactly. Suppression lowers water only when the existing bed is below the target head; otherwise it removes the water candidate (`NONE`) while retaining that shore-level ground. Lone-source removal also preserves the existing bed instead of adding soil. Initial pixel infill requires existing space above the bed and does not excavate a block already occupying the target level. A `NONE` candidate has no artificial inland fill band, even if its unchanged raw interior bit is true. The separate one-block terrain-peak rule now excludes the center or any of its eight neighbors having raw mapped water. Larger terrain outliers, ocean inversions, the existing 1–7-block lake-depth calculation, and complete-lake median bed adjustment retain their separate rules. The water-correction bed guarantee is relative to those inputs, not original AWS meters.

Historical V6 bundles added a bounded source-head plateau stage after the initial pixel rules. It reads immutable accepted heights/ocean classification and original raw-water observations. A complete four-connected equal-head plateau spans at most five blocks per axis. Suppression lowers at most eight cells by one block when all outside wet contacts have the lower head, and one contact has at least `max(8, 2 * plateauCells)` connected known raw-wet support cells at that head within Manhattan radius three. The bed can lower to one block below the resulting head, while an existing deeper bed is retained. Infill raises at most four cells one block when all outside wet contacts have the higher head and at least sixteen connected known raw-wet support cells exist within radius three of a contact; its bed is retained. Complete `LAKE` decisions, inferred raw-dry centers, accepted ocean, missing boundaries and other wet heads are excluded. Dry boundaries must have available modeled terrain at or above the resulting head; their GSW pixel can be unknown without inferring unknown water. All wet component/support pixels must be known. This certifies source-head support and modeled banks, not final three-dimensional fluid isolation or actual carved containment. Decisions do not cascade, and the original 41-cell interior certificate is unchanged.

A corrected mapped head still passes through the existing physical bed/interior/cave rules. Actual carved bed openings can drain ordinary mapped bands; V7 water corrections themselves do not lower those beds. Normal ticks may connect a formerly perched source to other water, form additional sources or place flow outside mapped bands. Compare the original source geometry, accepted references and actual blocks at their recorded epochs; do not interpret either a mapped plateau or a saved flowing-water component as a complete hydraulic proof.

Historical V5 bundles retain `production-source-reference-v5`, the earlier default-OFF controls and their recorded single-pixel/ocean policies. Its original ocean-hole rule required all eight neighbors strictly above sea level, and it had no `waterHeadTopologyPolicy` or plateau stage. The initial pixel rules require all nine pixels to be available, recognized nonzero-alpha water/white-dry and non-ocean under the original source mask. Gray, transparent and unrecognized pixels remain unknown, even in a downloaded tile. Initially inferred cells do not enter the raw 41-cell certificate, and inherit a neighboring positive `LAKE` only when its level agrees. V6 retains those initial pixel rules and adds its separately described stage. V7 adds the bed-preserving restrictions above. Existing bundles must not be relabeled or interpreted using another version's rules. These versions inherit the v4 interior and physical placement behavior below.

The v4 `inlandWaterInterior` bit certifies source-water submersion eligibility: every one of the 41 cells in a Manhattan-radius-4 neighborhood has known in-bounds inland water at the configured seasonality threshold, no ocean-mask cell, and a raw mapped-height spread of at most two blocks, and the bounded resolver has not positively classified the column as part of a complete small `LAKE`. The neighborhood is measured before smoothing; the small-lake exclusion is applied after component resolution. Oversized or unresolved source-water interiors can qualify without treating the fallback `RIVER` label as geographic identity. Inland `inlandWaterBandMinY`/`inlandWaterBandMaxY` remain mapped candidate bounds. Actual placement retains that band above a closed bed or in an eligible interior; an eligible interior's open bed also fills its actual connected vertical shaft down to the first barrier or build minimum. Complete-small-lake and shore/mixed bed openings drain their ordinary mapped water band. Source references do not observe bed support, shaft barriers or the resulting lower extent. Retained fronts receive normal fluid updates, which can flow beyond source bands and eligible columns; there is no inland lateral source flood. Compare actual block evidence and the recorded placement/frontier policies.

Earlier bundles retain their recorded policies. V3 uses the raw 41-cell neighborhood without excluding complete small lakes; its interior bit and vertical shaft policy must be interpreted under that version. V2 separates generic mapped candidates from raw-ocean-only repair and requires actual closed beds for inland bands; it has no interior certificate or vertical shaft policy. V1 uses the legacy height-derived ocean candidate and optional inland candidates together for source-repair eligibility. Its generic ceiling must be interpreted under that recorded policy. Missing interior fields in v1/v2 are unobserved, and retained bundles must not be relabeled.

V5, V6 and V7 also record `inlandBedInfillPolicy`: when water infill is enabled, a CARVERS-only pass can restore a single missing mapped-bed voxel above an immediate fluid-free full collision cube, with a known raw-wet center and two opposed known raw-wet non-ocean peers whose raw mapped heads all equal the accepted head. This is not a refill of the drained candidate band or a vertical cave shaft. The candidate voxel is `effectiveSolidTopY`, below `inlandWaterBandMinY`; only actual block evidence can establish that its bed cell was empty and its immediate floor qualified. Later vanilla flow/source formation is a separate observation. V4 and earlier bundles have no such optional pass.

Noon and clear weather are fixed for presentation, while fluid, random and entity ticks continue. Map rendering, block extraction, source sampling and client captures are sequential observations with separate clocks. Saved `level.dat` time, chunk `LastUpdate` and review ticks are not interchangeable, and none alone proves each chunk's fluid-ticking age.

The opt-in [timed fluid probe](fluid-updates.md) records two immutable end-of-tick
observations in the same world, at T and T+N. N counts elapsed server ticks,
rather than scheduled fluid updates. It records both server tick and game time
and checks per-chunk FULL/block-ticking eligibility at all N+1 boundaries.
Interrupted eligibility excludes affected columns from resolved totals; endpoint
changes remain separately inspectable. The initial state may already include
flow since generation, and matching endpoints cannot exclude transient flow.
Encoding and Squaremap work occur after this interval. Their later clocks and
the saved-world epoch must not be substituted for either endpoint.

Water placement uses only the common primary end-of-tick observation. Its
reference-sampling phase and source inventories remain distinct from original
world generation and the original preview. A single snapshot cannot identify
the original placement instant, explain causation or establish equilibrium.
Selecting water placement alone adds no timed second observation or control
world; linked cave and fluid investigations run only when explicitly requested.

## Analyze a case

The Python standard-library analyzer appends outputs under `reviews/` without editing parent evidence:

```powershell
$run = 'build/visual-tests/REPLACE-WITH-THE-RUN-ID'
python scripts/visualtest/cli.py analyze --run $run --finding-id terrain-measurement-001
python scripts/visualtest/cli.py analyze --run $run --case coast --finding-id coast-measurement-001
python scripts/visualtest/cli.py analyze --run $run --case cave --finding-id cave-measurement-001
python scripts/visualtest/cli.py analyze --run $run --case monuments --finding-id monument-census-001
```

Each finding has a readable HTML report, JSON measurements, Markdown interpretation and an SVG overlay. The default case is general `terrain`; the named cases provide focused measurements. It may include a proposed request for an active [live review](live-review.md). IDs cannot overwrite earlier findings. [Optional diagnostics](diagnostics.md) add structure-masked geographic metrics, supplied shoreline classifications, aligned transects and explicit numeric checks.

Use `--compare-run` for a strict matched-input order comparison. Same seed alone is insufficient: settings, runtime/resource fingerprints, scored bounds and conservative source identity must match. A changed zoom or aquifer mode intentionally changes settings and needs a different comparison interpretation.

Structure settings, enabled datapack bytes/order, dimension limits, halo, Java runtime and extraction policies must also match. Installation paths are ignored when verified runtime bytes match. Older bundles missing required identity metadata remain `not-comparable`.

Use a new finding ID with `--receipt <run>/capture-sessions/<request-id>/receipt.json` to connect an actual matching screenshot. The analyzer validates the receipt, parent identity, pose, presentation and image hash; an unrelated same-world screenshot does not satisfy the requested view.

Rejected screenshot retry frames remain optional evidence under `captures/attempts/`; a successful replacement satisfies the requested capture. Continuity records include measured pair counts and use null maxima when no neighboring ground pair was observed. An empty sample cannot pass a continuity assertion.

Ordinary exit zero means analysis was retained. A finding with no declared checks is `observed`. Explicit `--expectations` evaluate named available metrics and produce `passed`, `failed` or `incomplete` checks; unavailable evidence cannot pass. With `--require-conclusion`, exit 0 means all declared checks passed, exit 2 means no checks or unavailable evidence, and exit 3 means a check failed. Invalid input or a duplicate finding returns exit 1. Component explanations keep producer outcomes, measurements, source/capture support, causal attribution and historical reproduction separate. A passing current-run check does not certify an old issue reproduction or approve an image baseline.

## Retain an investigation

For regional inspection, prefer a [compact Squaremap survey](surveys.md). Its verified `map-retention.json` inventories native surface images, scenario/settings, original outcomes, renderer metadata and bounded logs. Worlds, per-run caches, raw columns and screenshots are omitted; the receipt states the omitted dependencies. Its compact report links retained files. The regional `surface-overview.png` records reduction policy, coordinates and source hashes in the survey summary. Missing sample locations stay transparent.

Map coverage is rendered coverage, not column extraction. Cleanup requires successful publication and ownership of the new closed runtime by the current runner. Failed/unverifiable runs stay available. Use `--keep-worlds` for map debugging, or a diagnostic plan when saved-block/source audits matter. Existing evidence is not automatically pruned.

Finish live reviews and let the owning launcher exit before export:

```powershell
python scripts/visualtest/cli.py export --run $run
```

The exporter retains the closed bundle under `documentation/visualtest/evidence/runs/<run-id>/`, including runtime/world/cache data, and adds a hashed retention record. It refuses an existing destination and active/finishing runs. Failed runs can be exported with their unsuccessful status intact. Exported evidence is for reading; use the original active run for any live command.

`retention.json.status=complete` means the byte copy was verified. Read `runStatus`, `launcherStatus` and `pipelinePassed` separately to judge the original run. A failed or interrupted copy returns nonzero and can leave a uniquely named `.partial` directory with a partial retention record; preserve and inspect it. Full bundles include cached data and can be large. Evidence under this documentation folder survives Gradle `clean`, but Git does not back it up.

The entire `evidence/` directory is Git-ignored. Store investigation notes, temporary scenarios and comparisons there as well. Give summaries exact run IDs, settings, bounds, coordinates, measured counts, input hashes, screenshot receipt links and remaining uncertainty. Preserve original artifacts and label derived figures separately. A compact image/JSON selection does not preserve the underlying world or source bytes; hashes alone cannot restore them after `build/` is cleaned. Retain full bundles when later saved-block or source audits matter.

To check an inventoried file, compare the manifest SHA-256 with `Get-FileHash -Algorithm SHA256`. Do not edit originals to make hashes match a desired conclusion. Keep failed/incomplete evidence rather than relabeling it as a pass, and do not approve a new image baseline automatically.
