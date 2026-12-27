# Workflow for AI agents

Use this procedure when asked to investigate terrain with actual worlds, maps and screenshots. Read the [overview](README.md), [compatibility](compatibility.md), [scenario guide](scenarios.md), [live review guide](live-review.md) and [artifact policies](artifacts.md). Consult [optional diagnostics](diagnostics.md) when a question needs geographic metrics, declared checks or source decisions. Start script discovery with `python scripts/visualtest/cli.py --help`; use the [script map](../../scripts/visualtest/README.md) only when implementation details matter. This is an operating workflow, not a request to rebuild the framework or implement historical plans.

## 1. Establish the case and backend

Read the user's scope and repository instructions. Inspect the current Git state and preserve unrelated work. Read `gradle.properties`, then run `python scripts/visualtest/cli.py status`, supplying `--java-home` and `--gradle-user-home` when needed. If this backend is unsupported or disabled, report that state and follow the [compatibility guide](compatibility.md). Do not change the game's version or force-enable an unsupported backend to manufacture a passing run.

Record what is known about the report: game/loader/mod versions, seed as a decimal string, Earth zoom, complete preset, datapacks/add-ons, exact coordinates/bounds and elapsed fluid behavior. Consult available issue/project evidence before asking for missing context. Unknown inputs stay unknown. In particular, do not convert a HUD coordinate into latitude/longitude without a known or explicitly labeled hypothetical zoom.

Separate symptoms that need different evidence. Coast source quality, cave water connectivity and monument density require different measurements. Write a falsifiable question for each, such as whether a measured edge aligns with source data, whether an actual open passage crosses a chunk plane below a water head, or whether actual starts match resolved placement candidates.

Use `documentation/visualtest/evidence/<investigation>/` for local intake, derived scenarios, notes and analysis. Evidence is Git-ignored. Keep reusable usage guidance outside that directory.

## 2. Start with overhead maps

For regional visual inspection, use the [Squaremap survey workflow](surveys.md). New plans default to compact map evidence with no screenshots or detailed extraction. Select bounds and image resolution, measure one bounded pilot, then resume coverage with an explicit tile budget. Inspect `surface-overview.png` and native tiles for suspicious coordinates. Do not substitute a sparse sample grid for requested continuous coverage without stating the gaps.

Map publication retains images, settings and verified outcomes before releasing only newly owned temporary runtimes. Existing evidence and failed runs remain intact. Compact receipts explicitly omit saved worlds, raw block columns and source bytes; do not claim analyses that need those omitted inputs. Rendered coverage is not extracted column coverage.

Use `--evidence diagnostics` for selected locations needing block or source analysis. The following detailed-run workflow applies to those investigations. Public `run` takes no initial screenshots unless `--screenshots` is supplied; `--live` still allows explicit follow-up capture. A screenshot needs a stated purpose or user request.

Start with one small catalogue or derived scenario and the actual `terrarium_expanded:earth` preset. Use the vanilla integration baseline and the required core dependencies plus the framework's squaremap observer. Do not add Chunky, biome mods or spacing mods to a control unless testing that integration is explicitly in scope.

Use an existing accepted EULA and Java 21+. The default `--backend auto` uses a headless dedicated server for maps and diagnostics. Screenshots and `--live` select the client and require a graphical desktop. Launch `python scripts/visualtest/cli.py run <scenario>` with `--live` if a follow-up view may be useful. Record the printed run ID and owning terminal/process; use a separate terminal for review commands. The runtime path is always a fresh `build/visual-tests/<run-id>/` directory. Never direct the official fresh-world builder at a player world, retained run or analysis copy.

Add `--source-provenance` only when the investigation needs raw/effective source elevation and recovery-decision evidence. It samples at most 4,096 columns in a new post-generation production replay, which can read additional tiles. State its phase and clock explicitly; it cannot prove original generation-time decisions.

Measure wall time, completed FULL footprint and retained bytes before increasing the region or selecting several cases. A 512×512 map is already a larger diagnostic case; broad surveys can use adjoining bounded scenes with clearly stated cross-world/halo limits. Do not launch the reported multi-million-block area merely because a historical screenshot covered it.

For larger areas, read [large-region surveys](surveys.md). Plan coverage and workload, then execute a bounded resumable tile batch. Missing tiles and sample gaps are unobserved; each tile is a separate fresh world rather than a certified seamless shared save.

Wait for the requested maps/diagnostics/captures and live `ready`, or normal batch completion. Use `python scripts/visualtest/cli.py status --run <run-directory>` to inspect `reviewSession.state` and separate run/launcher results. An intentionally skipped extraction or capture is not requested, not failed. Missing required data, partial chunks and process failures remain explicit; never replace absent terrain with invented ocean/land values.

## 3. Measure before interpreting

Open `report.html`, then inspect the lossless records and their policies. Keep source rasters, resampled production source references, actual generated blocks, rendered squaremap and Minecraft framebuffer images separate in the explanation.

For coasts, compare ground, visible height, water top/floor, biome and source-reference values at the same coordinates. Check source-tile and 16-block chunk boundaries. Mask or inspect structures and cover before interpreting the maximum height step as a terrain cliff. Exact source elevation zero can mean several things; use a documented independent shoreline reference with uncertainty buffers when geographic classification matters.

For caves, distinguish source water, flowing water, waterlogged blocks and air. A slice, water-bearing-cell component or wet/dry face does not prove a complete passage. A connectivity claim needs actual saved/generated voxel states, a certified path, relevant water heads/ceilings, collision/permeability assumptions and boundary uncertainty. Treat read-only copied-save audits as observations at their saved epoch; never load them through a fresh-world operation. A failed bounded search cannot prove a sealed cave.

For structures, use [structure verification](structures.md) to count actual deduplicated starts within declared scored bounds, archive the resolved placement/tags and report sample size. The boolean `verify --structures` observes retained generation settings; it does not enable generation. Include halo neighbors where observed, mark edge-censored distances, and do not infer density from bright map pixels alone. A single monument does not supply a spacing distribution.

Use `python scripts/visualtest/cli.py analyze --run <run-directory> --finding-id <unique-id>` for a general terrain finding, or select `--case coast`, `cave` or `monuments`. Default findings are observations, independent of whether a historical recipe is known. Read component explanations before interpreting the headline status.

Enable `--geography` for structure-masked height discontinuities, mapped plateaus and an aligned transect. Add a documented, retained shoreline only for geographic claims, with complete-coverage metadata and uncertainty buffers. Thresholds choose investigation leads; they are not universal terrain rules. Declare a falsifiable scene-specific check using `--expectations`; inspect `availableMetrics` first and treat missing values as unavailable. `--require-conclusion` returns 2 for unresolved checks and 3 for failed checks. Do not promote a screenshot or an arbitrary cliff threshold into an approved baseline.

### Worked example: saved model numbers to one selected follow-up

Use [offline agent analysis](agent-analysis.md) when a retained preview already
contains the evidence needed to select a location. This measured Windows
example uses the retained Java regional pilot; substitute your own bundle when
that local evidence is unavailable. Start with summary and ranks in PowerShell:

```powershell
$preview = 'documentation/visualtest/evidence/regional-preview-20261219/small-single-verified'
python scripts/visualtest/cli.py inspect $preview
python scripts/visualtest/cli.py inspect $preview --rank height-step --limit 3
python scripts/visualtest/cli.py inspect $preview --at -3900 -28244 --fields terrainY,effectiveSolidTopY,mappedWaterSurfaceY,waterDataComplete
```

The summary reports **256/256** retained samples at spacing **8**. The ranking
finds four regions and returns the first three; its metrics describe all four.
The first lead has a maximum effective-bed step of **9 block Y over 8 blocks**,
among **480** observed neighbour pairs, with representative **(-3900,-28244)**.
That is an adjacent sampled model change, not a physical cliff measurement.
The point query uses an actual retained coordinate; inspect its field validity
and source support even when `exact` is true.

The lead suggests half-open bounds **[-3916,-28260,-3883,-28227)** and
`nextStep: finer-sampling-first`. Select this small rectangle explicitly before
considering generated-block verification. The following is a separate,
intentional production sampling operation, requiring the preview worker and
normal geographic data access; the preceding `inspect` commands do not run it:

```powershell
python scripts/visualtest/cli.py preview --scenario "$preview/inputs/scenario.json" --block-bounds -3916 -28260 -3883 -28227 --blocks-per-pixel 1 --layers topography,water --output documentation/visualtest/evidence/selected-step-fine-001
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/selected-step-fine-001 --rank height-step --limit 3
```

Use a fresh output ID and record the new code/source identities. Finer sampling
does not imply that mutable geographic input bytes match the earlier preview.
Only request real block diagnostics if the finer result leaves a concrete
question. Returned verification arguments are suggestions; plan 12's `verify`
runner foundation is installed separately; cave geometry, paired aquifer
observations, vegetation, structures, timed fluids and water placement are installed.
Use [water placement](water-placement.md) to compare a mapped band with actual
blocks at one recorded tick; its cave and timed-fluid follow-ups remain explicit
separate selections. No query or report action
launches a server, probes missing evidence or requests a screenshot.

## 4. Inspect a coordinate inside Minecraft

Use an in-game view only when the overhead map leaves a concrete question or the user requested it. Choose a target from map coordinates and, where available, numeric evidence. Convert the pixel to its world column and record a clear camera pose. Request Y is feet; eye Y is feet+1.62. Check the camera's entire 9×9 chunk footprint against the original halo. Prefer existing coverage, or declare the exact permitted expansion.

Submit a unique capture request to the same active test with `python scripts/visualtest/cli.py capture --run <run-directory> --request <request-json>`. Wait for a terminal successful receipt and completed verified PNG, then inspect the actual image. Acceptance alone is insufficient. Record the parent ID, target, requested/actual pose, tick, presentation, image path and hash. If the target is obstructed or no longer shows the snapshot state, retain that observation and select another useful view; do not alter blocks or fluids to improve the picture.

Read rendered-camera and usefulness metadata. A valid PNG of sky or the sun does not support a terrain claim. Prefer one overview and one close view of the measured target; add underground/underwater views only when needed. `needs-review` is not automatic semantic validation, and even `usable` requires visual inspection. Link a matching receipt with `analyze --receipt` when reporting the finding.

Stop requests after session closure. An unsupported stopped-session result does not authorize reopening the save. Framework operation deadlines are unrelated to user approval: follow the user's question/approval rules and never treat silence as permission.

## 5. Run controls that answer the question

For generation order, match seed, resolved settings, code/runtime, resource bytes, scored bounds, source samples and conservative cache identity. Compare source heights, accepted ground, cover/features and fluid fields separately. Continuing ticks can confound decoration/fluid differences; matching terrain heights do not establish complete world determinism.

For zoom changes, compare the same geographic feature using projected bounds at each zoom, not the same numeric block coordinates. For aquifer changes, keep the other inputs matched and verify the actual active/saved setting. Aquifers OFF still permits surface-connected/submerged water by policy. Label intentionally changed inputs rather than passing them through a strict identical-input comparison.

Use `verify PREVIEW --block-bounds X0 Z0 X1 Z1 --aquifers --output NEW-DIRECTORY`
for the [paired aquifer experiment](aquifer-behavior.md). Budget two sequential
fresh worlds. The primary retains the preview setting; the control inverts only
`generation.aquifers`. Read the controlled-input comparisons and excluded-cell
counts before attributing signed enabled-minus-disabled differences. Other
selected probes observe only the primary. A missing or failed world fails the
experiment and preserves the available evidence.

Keep controls proportional to evidence. Stop expanding a sample when the current question is answered or the remaining limitation is missing original inputs. Broader testing is justified by a measured concern, not by an arbitrary desired screenshot count.

## 6. Finish, retain and report

Finish active reviews explicitly with `python scripts/visualtest/cli.py finish --run <run-directory>`; wait for normal save/context closure and the owning command's final result. Check both `results.json` and `launch-status.json`. Preserve failure status when an earlier successful capture exists. Confirm required artifacts and the hashes needed for the conclusion.

Regional map surveys automatically publish compact evidence before eligible scratch cleanup. Do not export full runtime bundles for every map tile. For a detailed investigation whose raw measurements/save are needed, export its closed bundle with `python scripts/visualtest/cli.py export --run <run-directory>` before cleaning `build/`. Retain only the evidence needed for the question, including requested screenshot receipts and source bytes when relevant. State omitted dependencies. Do not silently overwrite previous evidence.

Write a concise report with observed behavior, exact locations/settings, overhead maps, requested screenshots, controls, validation and material limits. Explain each component's outcome. Distinguish current-code observations, proposed causes, unresolved historical reproduction and evaluated checks. Retain external reference bytes when using them for geographic claims. Verify requested fixes separately. Do not approve baselines, change issue state, publish evidence or message people without authorization.

End with any remaining questions or concerns. Avoid requesting information that the available project evidence already supplies, and do not stop at a plan when the user authorized actual investigation.
