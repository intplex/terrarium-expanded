# 01 · Headless Squaremap

**Status** — Implemented; Windows dedicated-server rendering, orderly exit, compact export/cleanup and resume verified. Display-free Linux acceptance and client/server comparison remain pending. Independent of the standalone preview. Start with the [handoff index](README.md), [compatibility guide](../visualtest/compatibility.md) and [survey guide](../visualtest/surveys.md).

## Outcome

Generate a real Earth world and a verified Squaremap PNG on Linux with no GPU, monitor, display server or virtual display. Preserve optional block diagnostics and existing Windows workflows. This backend still needs Java 21+, Fabric 1.21.11, an already accepted EULA, source data, FULL chunks and temporary region files.

The [Gradle launcher](../../scripts/visualtest/gradle/visual-tests.gradle) already sets `java.awt.headless=true`. Its dependency on `runClientGameTest` still initializes GLFW. [RegionReviewGameTest](../../fabric/src/gametest/java/com/github/intplex/visualtest/RegionReviewGameTest.java) drives the world creation screen even for map-only surveys. Move that orchestration onto a dedicated server for noninteractive runs.

## Proposed interface

Add `--backend auto|server|client` to `run` and `survey plan` in [cli.py](../../scripts/visualtest/cli.py). Resolve the default `auto` from requested operations, independent of display detection. A scenario's unused capture list has no effect. Explicit `server` with `--screenshots` or `--live` fails before launch. Keep current map-only restrictions, diagnostic defaults and structure overrides. Never switch backends after failure.

```mermaid
flowchart TD
    A[Auto] --> B{Screenshots or live review?}
    B -->|Yes| C[Client GameTest]
    B -->|No| D[Fabric dedicated server nogui]
    C --> E[Verify Earth settings and FULL footprint]
    D --> E
    E --> F[Save and render Squaremap]
    F --> G[Verify output and run requested observations]
    G --> H[Save, close and finalize evidence]
```

Persist requested and resolved backend in new plans, per-attempt records, launch metadata and manifests. Update [survey planning](../../scripts/visualtest/lib/survey_plan.py) and [execution](../../scripts/visualtest/lib/survey_run.py) to pin the resolved backend across retries and verify producer identity. Plans predating this field retain client behavior without rewriting their bytes.

## Implementation

1. Add a guarded Loom `server()` run with `nogui`, headless AWT and a test-only Fabric entry point. Follow the [outage harness](../../gradle/outage-world-tests.gradle) for packaging and [server lifecycle](../../common/src/outageTest/java/com/github/intplex/test/WorldOutageRegression.java) for callbacks. Keep the [client entry point](../../fabric/src/gametest/resources/fabric.mod.json) separate. Share server-safe helpers and required mixins, isolate client imports and validate a server-specific mod inventory. Keep Squaremap 1.3.12 and its nested modules hash-checked and outside production JARs.
2. Before first world load, allocate a fresh owned runtime, announce the run ID using the current survey protocol, copy existing EULA acceptance and restore eligible caches. Reuse `ScenarioDefinition` to stage ordered datapacks, exact decimal seed, `level-type=terrarium_expanded:earth` and structure settings. Bind to loopback, disable empty-server pausing and stage Squaremap's visibility rectangle with background rendering, web serving and overlays off. Verify active and saved settings, seed and pack order through `EarthWorldEvidence`.
3. Extract the shared generation and [Squaremap collector](../../fabric/src/gametest/java/com/github/intplex/visualtest/SquaremapCollector.java) operations behind server execution and wait adapters. Submit ordered, bounded chunk batches with tickets. Check FULL results including halo. Run world access on the server thread and wait off that thread or advance through tick callbacks. Enforce tick and wall deadlines. Flush regions before fullrender, verify render counters and image-write barrier, then stitch the exact opaque north-up interior.
4. Keep map-only extraction skipped. Preserve `WorldDiagnostics`, source replay and assertions for diagnostics. Expose a test-only hook for [verification](12-minecraft-verification.md) with optional early observer registration and post-FULL observations while tickets remain held. Record observation ticks. Always release tickets and request orderly shutdown.
5. Make the Gradle finalizer inspect the selected task. Require confirmed save, server stop, saved settings checks, successful process exit and matching results. Preserve incomplete evidence on failure. Retain [compact publication and ownership checks](../../scripts/visualtest/lib/map_retention.py). Update CLI help, compatibility and operator guides.

## Acceptance

Run this proposed pilot from the repository root on a Linux host with no GPU access or Xvfb. Use a fresh output directory.

```sh
unset DISPLAY WAYLAND_DISPLAY
python scripts/visualtest/cli.py status
python scripts/visualtest/cli.py survey plan --backend server --block-bounds -32 -32 32 32 --zoom 8 --blocks-per-pixel 1 --output documentation/visualtest/evidence/server-pilot --id server-pilot
python scripts/visualtest/cli.py survey run documentation/visualtest/evidence/server-pilot --max-tiles 1
python scripts/visualtest/cli.py survey report documentation/visualtest/evidence/server-pilot --require-complete
```

- Verify no client startup, 4,096 opaque scored pixels, exact bounds, hashes, normal shutdown, passed results and successful launcher status. Check compact export, scratch cleanup and resume skipping. Record time and storage.
- Run a bounded diagnostic scenario with both backends on suitable hosts. Match preset, seed, source bytes, pack order, coverage and renderer settings. Investigate differences with tick metadata. Smoke-test graphical capture and live review separately.
- Cover routing, legacy resume, disabled profiles, missing EULA, invalid packs, failed chunks, renderer timeout and shutdown failure in automated tests. Failures must return nonzero and preserve evidence. Run CLI `check` and `:fabric:test`. Report Linux validation as pending if only desktop tests ran.

## Implementation verification · 2026-12-19

The CLI, immutable survey backend identity, dedicated Fabric server, shared generation/renderer adapters, observer hook and shutdown finalizer are implemented. The server launcher explicitly disables Loom's Linux-CI Xvfb convention and removes GameTest APIs from its complete inherited classpath. Server test packaging checks every compiled class for client references. The test process exits only after the stopped server thread finishes; initialization failures retain evidence and exit nonzero. Compact exports retain verified shutdown and saved-settings receipts. The shipped interface is documented in the [operator guide](../visualtest/README.md) and [survey guide](../visualtest/surveys.md).

Windows verification used Java 22.0.1 and the supported Fabric 1.21.11 profile:

- Python checks: 241 passed, including [routing and root-EULA selection](../../scripts/visualtest/tests/test_cli.py), [legacy/retry execution](../../scripts/visualtest/tests/test_survey_run.py), [compact retention](../../scripts/visualtest/tests/test_map_retention.py) and [empty-report clarity](../../scripts/visualtest/tests/test_survey_maps.py).
- PowerShell checks: 59 passed. Gradle script checks: 36 compatibility, 4 publication, 35 existing finalization and 14 [server finalization](../../scripts/visualtest/tests/test_server_finalizer.groovy) checks passed.
- `:fabric:test`: 165 discovered, 4 skipped, no failures. Its enabled server-configuration check verifies `nogui`, headless AWT, classpath isolation and explicit Xvfb disablement even under a simulated true convention. New tests cover [server properties](../../fabric/src/test/java/com/github/intplex/visualtest/HeadlessVisualTestTest.java), [server waits](../../fabric/src/test/java/com/github/intplex/visualtest/DedicatedServerExecutionTest.java), [failed FULL chunks](../../fabric/src/test/java/com/github/intplex/visualtest/RegionGenerationTest.java), [operation budgets](../../fabric/src/test/java/com/github/intplex/visualtest/OperationDeadlineTest.java) and [runtime isolation](../../fabric/src/test/java/com/github/intplex/visualtest/RuntimeInventoryTest.java).
- Real server run `20261219-191452-51e2b238` rendered Gibraltar at zoom 10 over X `[-3968,-3840)`, Z `[-28320,-28192)`: 144 FULL chunks including halo and 16,384 opaque scored pixels. Both the native PNG and overview are 128×128 at one block per pixel, with identical pixel data. Seed, preset, pack order, structures and saved settings were verified. Results passed, launcher succeeded, tickets were released, compact receipts verified and the newly owned scratch world was removed. Resuming skipped the complete tile without launching Minecraft; `report --require-complete` returned 0.
- The launcher took 5m11s; bounded chunk generation took 26.963s and Squaremap took 3.441s. Compact evidence retained 1,870,372 bytes before the verification ledger. The PNG contains 468 distinct RGBA values and was visually inspected. This measures one Windows pilot, not peak memory or general throughput.
- Missing-EULA, disabled-profile server dry run and explicit server graphical requests fail nonzero. The earlier 8×8 overview was entirely transparent after EULA rejection, not terrain. Empty reports now prominently identify missing verified terrain and retain failed-attempt explanations. The user subsequently approved the EULA; root `eula.txt` records that local acceptance, is gitignored and is selected automatically.

The successful map, report, receipts and output-verification ledger are under `documentation/visualtest/evidence/headless-gibraltar-20261219/`. Earlier failure-path evidence remains under `headless-implementation-20261219/` and `headless-runtime-20261219/`; their failed status was preserved. The original empty report's previous files are backed up in `before-output-review/`.

Display-free Linux runtime acceptance, matched diagnostic backend comparison and graphical capture/live smoke tests remain pending suitable hosts. The dedicated server still performs vanilla's initial spawn search before bounded observations; it can sample well beyond the scored footprint and accounted for substantial startup time. That performance followup was measured and left unchanged. Synthetic timeout/shutdown checks and Windows execution do not establish Linux acceptance.
