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

Structure records deduplicate actual valid starts by type and start chunk. For density, count starts whose chunk origins lie inside the scored interior. Halo starts help with spacing, but an unobserved start beyond the survey can be nearer. Report nearest-neighbor edge censoring and sample size. Column biome tags are sampled eligibility context, not the entire structure placement predicate or an expected density.

The source-reference export is supporting input evidence, not actual blocks. Configured per-tile recovery zoom does not prove a replacement was applied to every column. Optional source provenance records a new bounded production replay after generation; it does not trace original chunk-generation consumption. Cache inventories include restored, prefetched, startup and recovery candidates; they do not trace exact consumed requests. Preserve source URLs, bytes and hashes before attributing a difference to code. Read the [replay limits](diagnostics.md#record-source-decisions-when-needed) before using its decisions as causal evidence.

Source references with `policyVersion: production-source-reference-v4` distinguish mapped water candidates, ocean cave repair and inland water interiors. `oceanMask` is the stored elevation-based production classification. `mappedWaterSurfaceY` and the generic `permittedWaterCeilingY` retain ocean/inland candidate context; they do not certify an intact lake bed or bound all generated fluids. `repairSeedSurfaceY` and `oceanRepairCeilingY` describe ocean-only source-flood eligibility.

The v4 `inlandWaterInterior` bit certifies source-water submersion eligibility: every one of the 41 cells in a Manhattan-radius-4 neighborhood has known in-bounds inland water at the configured seasonality threshold, no ocean-mask cell, and a raw mapped-height spread of at most two blocks, and the bounded resolver has not positively classified the column as part of a complete small `LAKE`. The neighborhood is measured before smoothing; the small-lake exclusion is applied after component resolution. Oversized or unresolved source-water interiors can qualify without treating the fallback `RIVER` label as geographic identity. Inland `inlandWaterBandMinY`/`inlandWaterBandMaxY` remain mapped candidate bounds. Actual placement retains that band above a closed bed or in an eligible interior; an eligible interior's open bed also fills its actual connected vertical shaft down to the first barrier or build minimum. Complete-small-lake and shore/mixed bed openings drain their ordinary mapped water band. Source references do not observe bed support, shaft barriers or the resulting lower extent. Retained fronts receive normal fluid updates, which can flow beyond source bands and eligible columns; there is no inland lateral source flood. Compare actual block evidence and the recorded placement/frontier policies.

Earlier bundles retain their recorded policies. V3 uses the raw 41-cell neighborhood without excluding complete small lakes; its interior bit and vertical shaft policy must be interpreted under that version. V2 separates generic mapped candidates from raw-ocean-only repair and requires actual closed beds for inland bands; it has no interior certificate or vertical shaft policy. V1 uses the legacy height-derived ocean candidate and optional inland candidates together for source-repair eligibility. Its generic ceiling must be interpreted under that recorded policy. Missing interior fields in v1/v2 are unobserved, and retained bundles must not be relabeled.

Noon and clear weather are fixed for presentation, while fluid, random and entity ticks continue. Map rendering, block extraction, source sampling and client captures are sequential observations with separate clocks. Saved `level.dat` time, chunk `LastUpdate` and review ticks are not interchangeable, and none alone proves each chunk's fluid-ticking age.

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
