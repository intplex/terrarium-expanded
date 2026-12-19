# 01 · Headless Squaremap

**Status** — Proposed. Independent of the standalone preview. Start with the [handoff index](README.md), [compatibility guide](../visualtest/compatibility.md) and [survey guide](../visualtest/surveys.md).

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
python scripts/visualtest/cli.py survey plan --backend server --block-bounds -32 -32 32 32 --zoom 8 --output documentation/visualtest/evidence/server-pilot --id server-pilot
python scripts/visualtest/cli.py survey run documentation/visualtest/evidence/server-pilot --max-tiles 1
python scripts/visualtest/cli.py survey report documentation/visualtest/evidence/server-pilot --require-complete
```

- Verify no client startup, 4,096 opaque scored pixels, exact bounds, hashes, normal shutdown, passed results and successful launcher status. Check compact export, scratch cleanup and resume skipping. Record time and storage.
- Run a bounded diagnostic scenario with both backends on suitable hosts. Match preset, seed, source bytes, pack order, coverage and renderer settings. Investigate differences with tick metadata. Smoke-test graphical capture and live review separately.
- Cover routing, legacy resume, disabled profiles, missing EULA, invalid packs, failed chunks, renderer timeout and shutdown failure in automated tests. Failures must return nonzero and preserve evidence. Run CLI `check` and `:fabric:test`. Report Linux validation as pending if only desktop tests ran.
