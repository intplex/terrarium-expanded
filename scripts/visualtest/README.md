# Visualtest script map

Use one entry point from the repository root:

```powershell
python scripts/visualtest/cli.py --help
python scripts/visualtest/cli.py run --help
```

The [usage guide](../../documentation/visualtest/README.md) explains world generation and evidence review. The [agent workflow](../../documentation/visualtest/agent-workflow.md) is the instruction set for terrain investigations.

| Command | Purpose |
| --- | --- |
| `status` | Check version support; `status --run PATH` reads a run/session instead |
| `run SCENARIO` | Generate a fresh world and overhead maps; `--screenshots` opts into initial camera views, `--live` keeps it open |
| `preview --scenario ID-OR-PATH --output DIR` | Sample bounded production terrain and default topography in plain Java; `--layers none` retains numeric planes alone; no world |
| `preview --plan-only` / `preview --resume DIR --max-tiles N` | Freeze an offline regional grid, then sample at most N pending tiles with one shared JVM/cache per batch; default one |
| `render PREVIEW --output DIR` | Verify stored numeric planes and redraw selected layers with the offline map viewer using Python only |
| `compare BEFORE AFTER --output DIR` | Verify and compare retained preview grids offline; `--allow-change` declares exact intended edits and `--require-controlled` enforces attribution |
| `inspect BUNDLE` | Query retained numbers as one JSON object; select points, transects, rectangles or ranked leads, with pinned continuation and explicit checks |
| `verify PREVIEW --block-bounds ... --output DIR FLAGS` | Opt-in dedicated-server cave geometry, paired aquifers, vegetation, structures, timed fluids and water placement |
| `capture --run PATH --request JSON` | Request a real screenshot in an active review |
| `finish --run PATH` | Save and close an active review normally |
| `analyze --run PATH --finding-id ...` | Explain retained terrain by component; optional `--case`, `--geography` and `--expectations` add focused analysis |
| `export --run PATH` | Verify and retain a closed bundle in the ignored evidence folder |
| `survey plan` / `survey run` / `survey report` | Generate compact regional Squaremap images by default; opt into full diagnostics when needed |
| `check` | Run script maintenance checks without launching Minecraft; narrow with `--group` |
| `probe live` / `probe sharing` | Explicit diagnostics for a disposable active test; not ordinary terrain review |

## Implementation layout

| Location | Responsibility |
| --- | --- |
| `cli.py` | Public arguments, path resolution, native process arguments, Gradle launching and exit-code propagation |
| `commands/` | Private PowerShell adapters for capture, finish, export and run-status inspection |
| `lib/session.ps1` | Shared file protocol, atomic JSON reads/writes and repository-root discovery |
| `lib/investigate.py` | General/named-case measurement, coordinate-linked capture support and exclusive finding publication |
| `lib/survey_plan.py`, `lib/survey_run.py`, `lib/survey_report.py` | Survey tiling, resumable execution and offline atlas reporting |
| `lib/survey_png.py` | Bounded, validated PNG previews for large atlases; original maps remain intact |
| `lib/map_retention.py` | Verified compact map publication and cleanup of newly owned closed map runtimes |
| `lib/preview.py`, `lib/preview_bundle.py`, `lib/preview_layers.py` | Single-tile preview orchestration, streaming verification and optional renderer interface |
| `lib/regional_preview.py` | Offline regional plans, one global sampling grid, exclusive ownership, immutable attempts, source/profile checks, bounded Java batches and partial reports |
| `lib/biome_renderer.py`, `lib/biome_palette.py` | Surface-source biome PNG, searchable ID legend and coordinate inspection; versioned palette matched to shared Java fixtures |
| `lib/relief.py`, `lib/relief_renderer.py`, `lib/relief_report.py`, `lib/raster_png.py` | Fixed relief/water palettes, seam-aware numeric derivatives, aligned PNGs and static coordinate/legend pages |
| `lib/water_renderer.py`, `lib/water_report.py` | Ocean masks, water types, heads, ocean depth, observed-neighbour boundaries and visible support uncertainty |
| `lib/source_quality.py`, `lib/quality.py` | Frozen bounded replay planning, consumed-input receipt validation, coverage/recovery maps and exact observation links |
| `lib/map_viewer.py`, `assets/map-viewer.js`, `assets/map-viewer.css` | Verified sample chunks, raster pyramids and the local layer viewer with bounded browser caches |
| `lib/preview_compare.py`, `lib/preview_identity.py`, `lib/comparison_report.py` | Offline aligned deltas, strict preview input identity, transitions, seam-spanning regions and lossless comparison maps/reports |
| `lib/preview_parity.py`, `lib/parity_identity.py` | Offline exact-coordinate model parity, streamed diagnostic arrays, bounded disk-backed joins, production-code/source attribution and independent placement observations |
| `lib/inspect_data.py`, `lib/inspect_query.py`, `lib/inspect_ranks.py`, `lib/inspect_results.py` | Verified bounded offline readers, query/paging protocol, ranked leads and retained verification/parity adapters |
| `lib/verification.py`, `lib/verification_inputs.py` | Explicit probe registration, strict retained-input derivation, bounded fresh-server execution and durable lifecycle publication |
| `lib/aquifer_behavior.py` | Controlled paired fluid-interval comparison, exact transitions and signed per-column maps |
| `lib/verification_aquifers.py` | Sequential primary/control derivation, paired lifecycle evidence and experiment publication |
| `lib/vegetation.py` | Bounded lossless vegetation rows, recomputed cover denominators, north-up maps and coordinate observations |
| `lib/structures.py` | Validated start census, independent box intersections, same-type halo neighbors and north-up overlay |
| `lib/fluid_updates.py` | Validated time-separated fluid intervals, exact voxel transitions, ticking coverage and signed wet-cell maps |
| `lib/water_placement.py` | Validated mapped-band/block joins, wet-cell denominators, support and ice distinctions, agreement and water-top maps |
| `java/`, `common/src/preview/java/` | Shared test-tool scenario resolution and standalone worker; excluded from production JARs |
| `lib/outcomes.py` | Separate component explanations, supported metrics and explicit expectation evaluation |
| `lib/geography.py` | Opt-in structure-masked discontinuities, mapped plateaus, documented shoreline classification and derived figures |
| `gradle/` | Version guard, GameTest setup, reports, atomic publication and shutdown finalization |
| `tests/` | Synthetic unit/file checks and opt-in live probes; fixture outputs stay ignored |
| `tests/check_map_viewer_browser.py`, `.github/workflows/visualtest-viewer.yml` | Opt-in file-based Chromium acceptance and Ubuntu CI using bounded synthetic reports; no Java or geographic sources |

Call the CLI rather than guessing a private backend filename. Adding a user operation requires one named command and help text; keep shared protocol behavior in its existing library. The run/status/check commands share one Gradle launcher. Python subprocesses use argument lists and the repository working directory; user paths are resolved from the caller's directory first.

The [optional diagnostics guide](../../documentation/visualtest/diagnostics.md) describes source replay, geographic reference inputs, clear component outcomes and declared numeric checks. Extra diagnostics are disabled until requested; default analysis retains observations without approving terrain or historical issue reproduction.

The [agent analysis guide](../../documentation/visualtest/agent-analysis.md)
documents `inspect`, its [response schema](../../documentation/visualtest/schemas/inspection-v1.schema.json),
actual sampled coordinates, parent hashes and supported checks. Stdout remains
one JSON object at normal and debug logging levels. Its ranked selections cap
work at 262,144 retained cells and returned pages at 1,000 records. Local report
viewers can copy PowerShell or POSIX sh point-query commands; those commands
remain suggestions until explicitly run. Historical fixture records remain readable. The verification runner, cave
geometry, paired aquifer observations, vegetation, structures, timed fluids and water placement are installed; parity
production is installed with explicit controlled/incomplete outcomes and independent placement observations.

The [Minecraft verification guide](../../documentation/visualtest/minecraft-verification.md)
describes `verify`, its strict parent/input hash checks, bounds and halo budgets,
runtime configuration staging and retained failures. The `--caves` flag captures
[bounded cave geometry](../../documentation/visualtest/cave-drainage.md);
`--aquifers` runs a [paired control](../../documentation/visualtest/aquifer-behavior.md)
with only the aquifer toggle inverted. `--vegetation` captures
[placed plants and canopy heights](../../documentation/visualtest/vegetation.md)
above the existing accepted ground policy. `--structures` observes
[actual starts and crossing boxes](../../documentation/visualtest/structures.md)
under retained structure generation and village settings. `--fluid-ticks N` captures
[fluid endpoints](../../documentation/visualtest/fluid-updates.md) across 1–1,200
ordinary elapsed server ticks. Other scientific flags reject before launch.
`--water-placement` compares one recorded block snapshot with full-resolution
[mapped water bands](../../documentation/visualtest/water-placement.md), retaining
the original preview join only where sampled. It adds no control or interval
observation on its own.
Private synthetic lifecycle acceptance uses
`tests/check_verification_server.py` and an existing accepted EULA to launch one
fresh dedicated server; it cannot establish a terrain conclusion. The
`VerificationSession` observer protocol and its Fabric entrypoint live only in
`fabric/src/serverVisualTest/`. Requested observers share the
`server-post-tick-after-full-v1` phase with FULL chunks and held tickets, before
rendering/serialization. Aquifer capture uses that initial phase in both worlds;
other requested observers run only on the primary. Timed fluids retain both
endpoint clocks and per-chunk ticking coverage before encoding or maps.
Ordinary map-only and diagnostic runs retain their existing
observer behavior.

The [preview guide](../../documentation/visualtest/java-preview.md),
[regional preview guide](../../documentation/visualtest/regional-previews.md) and
[relief guide](../../documentation/visualtest/relief-maps.md) describe the map
layers. Omitting layers selects `topography`; `--layers none` retains numeric
planes alone. `--layers all` selects `topography,height,hillshade,slope,water,water-height,coastline,bathymetry,biomes,quality`.
`--layers biomes` loads real vanilla biome holders and records their registry
and mapping identities. Biome IDs are
optional uint32 dictionary indexes with a separate validity plane. The source
uses the containing quart cell's block origin, with no underground delegate;
generated chunk observations retain a separate sampling height. `render` reads
existing planes and preserves their decoded registry IDs without invoking a
producer. Offline `all` requires those biome planes already stored. Open
`report.html` for the [local map viewer](../../documentation/visualtest/map-viewer.md),
with layer switching, linked panes, pinned coordinates and exact legends.
Its bounded local sample scripts work independently of `--map-details`; that
option still selects the optional dense standalone layer JSON/HTML inspectors.
Plain PNG/JSON/legend links and static overviews remain available without
JavaScript. PNGs contain only aligned sample pixels; north arrows, scales and
keys live outside them. The public
preview command retains its original single-scene form and adds immutable regional
planning with bounded resume. Rendering accepts either form and recomputes
neighbours across verified adjoining tiles. New preview plans and derived render
outputs require new directories; regional resume updates its existing index under
an exclusive lock.

[Source quality](../../documentation/visualtest/source-quality.md) describes
the always-retained consumed-input inventory and optional `preview --source-provenance`
replay. `quality` separates original coverage from observed replay recovery;
generation and replay have distinct inventories and clocks. The collector lives
in common's preview source set; production contains only optional observation
hooks. No observer or replay is installed during normal gameplay.

Python 3.11+ and its standard library run the CLI and analyzer. Java 21+ is needed for Gradle commands. PowerShell 7 is needed for protocol commands, probes and PowerShell checks. The version flag remains `visualTests=auto|true|false`; run `status` before generating a world on another branch.

The optional [viewer browser check](../../documentation/visualtest/map-viewer.md#automated-browser-verification)
uses development-only Playwright and Chromium. Its `--fixture-dir` mode creates
synthetic local reports and tests them directly under `file://`; `--report`
accepts an existing report. The dedicated Ubuntu workflow checks JavaScript
syntax and the viewer's Python tests before invoking that browser acceptance,
and retains short-lived synthetic evidence. It does not launch Gradle or access
geographic services.

`--structures on|off|scenario` selects structure generation for `run` and `survey plan`; the default preserves the scenario setting. Backend callers may supply strict `-PvisualTestStructures=true|false` with `regionScenario`. Effective settings and original request bytes remain archived separately when overridden.

`--backend auto|server|client` selects the execution backend for `run` and `survey plan`. Auto resolves from requested screenshots/live review; otherwise it uses the dedicated server. `lib/backends.py` validates requested/resolved identity throughout planning, retries, reports and compact publication. Legacy plans retain client behavior. Gradle `regionReview` selects `runVisualTestServer` or `runClientGameTest` using `visualTestBackend`; `visualTestRequestedBackend` retains the original request. Server-only test code and metadata live in `fabric/src/serverVisualTest`, sharing explicitly selected server-safe helpers with the client test source set. `gradle/visual-server-finalizer.groovy` verifies persistence and shutdown after process exit.

The test-only `terrarium-visual-observer` Fabric entrypoint implements `VisualTestObservers.Observer`. `beforeWorldLoad` registers early observation hooks after scenario staging; `afterFull` runs on the server thread while generation tickets remain held. The manifest records each post-FULL observer's start/end ticks and returned evidence. Observers must remain bounded and return promptly. This hook is outside the production mod API.

All public commands accept `--output-level normal|debug` before or after their subcommand. Normal keeps outcomes, warnings and crashes; debug streams full diagnostics. Child commands inherit the selected level. `lib/console.py` retains full Gradle output in unique `build/visual-test-config/command-logs/` files while filtering the console; capture receipts remain lossless at both levels.

Keep Python PEP 8 formatted, PowerShell/Groovy blocks indented consistently, and independent operations on separate lines. Ruff can format/check the Python files when installed; it is a development tool, not a runtime dependency. `check` runs the maintained behavioral checks. A failing or unresolved backend exit code must reach the caller unchanged.

The unrelated outage harness remains at [test_world_outage.py](../test_world_outage.py).
