# Visual testing

Use this framework to generate real Terrarium Earth worlds and inspect north-up Squaremap images. Regional surveys retain compact map evidence by default. Enable detailed block measurements for a specific investigation, and request Minecraft screenshots only when a camera view answers a question. Runs use the actual Earth preset with vanilla biomes, blocks, features and structures.

The implemented backend targets **Minecraft 1.21.11 on Fabric**. Read [compatibility](compatibility.md) before running it on another branch or Minecraft version. A compatibility flag does not port the framework or the mod to 1.21.1.

## Start here

| Task | Guide |
| --- | --- |
| Generate a world or select a region | [Scenarios and commands](scenarios.md) |
| Generate overhead images for a region, with bounded storage | [Regional Squaremap surveys](surveys.md) |
| Move the camera inside an active world | [Live review](live-review.md) |
| Read maps, measurements and results | [Artifacts and evidence](artifacts.md) |
| Enable focused diagnostics and explicit terrain checks | [Optional diagnostics](diagnostics.md) |
| Delegate an investigation to an AI agent | [Agent workflow](agent-workflow.md) |
| Check or disable the version-specific backend | [Compatibility](compatibility.md) |
| Develop a consumer of production terrain decisions | [Shared terrain sampling](shared-terrain-sampling.md) |
| Sample production terrain or map surface biomes without a game or world | [Standalone Java preview](java-preview.md) |
| Plan and resume large production terrain maps without a game or world | [Regional previews](regional-previews.md) |
| Read elevation, slope, hillshade and topography without Minecraft | [Relief maps](relief-maps.md) |
| Inspect ocean classification, water types, heads and ocean depths | [Water maps](water-maps.md) |
| Inspect source coverage, consumed inputs and bounded recovery replay | [Source quality](source-quality.md) |
| Switch offline layers, navigate coordinates and inspect retained samples | [Local map viewer](map-viewer.md) |
| Compare retained previews, input attribution and connected terrain changes | [Before-and-after comparisons](comparisons.md) |
| Check exact preview model values against retained Minecraft diagnostics | [Preview parity](preview-parity.md) |
| Query retained samples, rank investigation leads or evaluate explicit checks | [Offline agent analysis](agent-analysis.md) |
| Develop opt-in Minecraft measurements with retained preview inputs | [Minecraft verification runner](minecraft-verification.md) |
| Observe mapped bed openings and bounded paths through actual blocks | [Cave drainage geometry](cave-drainage.md) |
| Compare underground fluids with aquifers enabled and disabled | [Paired aquifer behavior](aquifer-behavior.md) |
| Inspect placed leaves, woody blocks and other plants above measured ground | [Vegetation observations](vegetation.md) |
| Count actual structure starts and inspect crossing bounding boxes | [Structure observations](structures.md) |
| Observe water and lava changes over an exact ordinary tick interval | [Timed fluid observations](fluid-updates.md) |
| Compare mapped water bands with actual blocks at one recorded tick | [Water placement observations](water-placement.md) |

Use the single public entry point, [scripts/visualtest/cli.py](../../scripts/visualtest/cli.py), from the repository root:

```console
python scripts/visualtest/cli.py --help
python scripts/visualtest/cli.py run --help
python scripts/visualtest/cli.py survey plan --help
python scripts/visualtest/cli.py inspect --help
```

Use `inspect BUNDLE` for a Python-only JSON summary of a saved preview or
comparison. Add `--at X Z`, `--transect X0 Z0 X1 Z1`, a half-open
`--block-bounds X0 Z0 X1 Z1`, or `--rank NAME` to select numeric observations.
Queries retain missing coverage, actual sampled coordinates and parent hashes;
ranked leads suggest bounded follow-ups without running them. See
[agent analysis](agent-analysis.md) for pagination, declared checks and the
versioned response schema.

Use `preview --scenario ID --output DIR` for a bounded topographic map without
a client, server or save. Its [local map viewer](map-viewer.md) switches layers,
preserves a pinned sample and inspects coordinates offline; native maps, legends
and coverage also remain available without JavaScript. New previews and offline
renders default to `--map-details none`, omitting duplicate full per-layer arrays
and standalone inspector pages while retaining verified numeric planes and the
viewer’s bounded data chunks. Choose `--map-details json` for full map JSON,
`html` for standalone layer inspectors, or `all` for both full outputs. Select
`--layers topography,height,hillshade,slope` for the separate relief views;
`--layers none` retains numeric planes alone. `--layers biomes` adds a
**Surface biome source** map with registry ID swatches; an optional HTML inspector
adds coordinate inspection and searchable IDs;
`--layers coastline,water,water-height,bathymetry` adds the four
[water views](water-maps.md); `--layers quality` adds [source coverage](source-quality.md).
`--layers all` selects all ten installed layers. Optional `preview --source-provenance`
retains a separate bounded replay and recovery overlay.
Use `render PREVIEW --output DIR`
to redraw topography with Python alone, or choose available stored layers with
`--layers`. Both commands require a new output directory. See
[relief maps](relief-maps.md) and the [preview guide](java-preview.md) for bounds,
supported presets and model-versus-generated observations.

Water uncertainty overlays are enabled by default, leave unobserved areas
transparent and can be toggled in the report. `--uncertainty-overlay off` omits
those PNGs while keeping source-support counts. Detailed map JSON/HTML can be
large over a regional grid; generate it only when a consumer needs those copies.

Use `preview --plan-only` with an area or scenario to freeze a
[regional preview](regional-previews.md) without Java or geographic downloads.
`preview --resume DIRECTORY --max-tiles N` processes a bounded batch with one JVM
and shared production caches, verifies receipts and publishes partial coverage.
Execution defaults to one tile. Layers use the global retained grid across seams;
missing tiles remain holes. Reports fit sampled tile extents initially and offer
**Show entire planned area**. New regional plans freeze the map detail/overlay
choices; older plans inherit their full-detail behavior. Regional previews create
no Minecraft world.

For a regional map, plan the geographic bounds and output resolution, execute a bounded batch, then open its report. See the [survey guide](surveys.md) for complete examples, resume behavior and storage policies. New surveys use map evidence; `--evidence diagnostics` opts into full block diagnostics. `run` and diagnostic surveys take no initial in-game screenshots unless `--screenshots` is supplied.

Use `--structures on` or `--structures off` with `run` or `survey plan` to choose structure generation. The default, `--structures scenario`, keeps the scenario's setting. Survey plans record this choice for every tile.

Use `verify PREVIEW --block-bounds X0 Z0 X1 Z1 --structures --output NEW-DIRECTORY`
for [actual structure observations](structures.md) under retained generation
settings. The boolean verification flag preserves the server structure switch
and village policy, counts scored start origins and retains crossing boxes and
observed halo neighbors.

`run` and `survey plan` accept `--backend auto|server|client`. The default `auto` uses a Fabric dedicated server with `nogui` for maps and diagnostics. Requested screenshots or live review select the client. The server needs no display, GPU or Xvfb. An unused scenario capture list does not select the client. Explicit `server` rejects screenshots and live review before launch; failures never switch backends.

Console output defaults to `--output-level normal`: outcomes, evidence locations, warnings and crash details. Use `--output-level debug` on any command for full command diagnostics and capture receipts. Full launcher logs are retained under `build/visual-test-config/command-logs/` at either level; failures print their log path. Reports keep the surface map visible and place additional diagnostic layers in expandable sections.

| Requirement | Commands that need it |
| --- | --- |
| Python 3.11+ and its standard library | Every CLI command |
| Java 21+ and normal Gradle dependencies | Executing `preview` (planning is Python only), `run`, backend `status`, and the Gradle check group |
| PowerShell 7 (`pwsh`) | `capture`, `finish`, `export`, run/session `status`, PowerShell checks and probes |
| A graphical desktop capable of rendering Minecraft | Client backend, screenshots and live review |

Normal geographic tile access uses online services and valid cached bytes. The [script map](../../scripts/visualtest/README.md) identifies private backends and maintenance checks when changing the framework; routine use goes through the CLI.

World-generating commands require an **already accepted** Minecraft EULA file. The CLI uses root `eula.txt` when present, otherwise `build/visual-test-config/eula.txt`; use `--eula` to supply another existing file. Root `eula.txt` is gitignored and survives Gradle clean. The framework copies acceptance state and does not accept the EULA for you. Preview and render do not require an EULA.

```powershell
python scripts/visualtest/cli.py status
python scripts/visualtest/cli.py run bundled-defaults
```

Check the status output before launching: `visualTests=auto` enables only the supported backend. The launcher prints a new run ID and creates `build/visual-tests/<run-id>/`. Open its `report.html` after completion. A normal successful region run requires both `results.json` with `status: "passed"` and `launch-status.json` with `status: "success"`. A screenshot alone does not establish success.

For interactive inspection:

```powershell
python scripts/visualtest/cli.py run bundled-defaults --live
```

Keep that terminal running and use a second terminal for [capture and finish commands](live-review.md). Each invocation creates a fresh owned world. A retained save is evidence; the launcher does not reopen it.

Use `analyze --run <run-directory> --finding-id <new-id>` for a concise component-by-component finding. Its default `terrain` case retains measurements without declaring terrain correct. Enable `--geography`, a supplied shoreline or explicit checks only when they answer the investigation question. `run --source-provenance` enables additional bounded production-sampling replay evidence in a fresh world. See [optional diagnostics](diagnostics.md) for flags, interpretation and exit codes.

## Keep evidence locally

`build/visual-tests/` holds active and diagnostic runtime bundles. Successful map surveys publish verified compact evidence and release their newly owned temporary runtime directories; failed runs remain available for inspection. `build/visual-test-cache/` holds reusable source snapshots. Gradle `clean` removes build outputs, including diagnostic worlds, tile bytes, screenshots and acceptance files.

Place evidence worth retaining in **`documentation/visualtest/evidence/`**, which is ignored by Git. Keep each investigation in its own directory, retain original run IDs and hashes, and finish active reviews before copying them. See [retention](artifacts.md#retain-an-investigation) for what to preserve. Usage docs belong outside that evidence directory.

## Instruct a future agent

Use a prompt such as:

> Read `documentation/visualtest/README.md` and `documentation/visualtest/agent-workflow.md`. Use the public CLI and check backend compatibility. Investigate [symptom] at [known location/zoom/settings] using a regional Squaremap survey first. Retain compact images and coordinate metadata; keep gaps explicit. Select detailed block diagnostics or coordinate-linked in-game screenshots only when needed to answer a stated question or when requested. Preserve evidence under `documentation/visualtest/evidence/<investigation>/`. Explain each component's outcome and distinguish measured behavior, hypotheses and missing reproduction inputs.

Specify the original seed, zoom, complete preset, game/loader version and reported bounds when known. An unknown historical setup remains unknown; current discovery evidence must not be presented as an exact reproduction.
