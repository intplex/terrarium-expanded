# Worlds, diagnostics and camera evidence

Use `run` for one fresh diagnostic world and [survey](surveys.md) for compact
regional Squaremap coverage. Check [setup/support](README.md) first. For terrain
discovery without placed blocks, start with a [preview](previews.md).

## Select a scenario and backend

```console
python scripts/visualtest/cli.py run gibraltar-z10-vanilla
python scripts/visualtest/cli.py run gibraltar-z10-vanilla --backend server --structures off
```

Scenarios accept a catalogue ID, filename or JSON filepath. The
[catalogue](../../fabric/src/gametest/resources/scenario-catalogue.json) provides
geographic/order/aquifer cases; the [schema](../../fabric/src/gametest/resources/scenario.schema.json)
and [resolver](../../scripts/visualtest/java/com/github/intplex/visualtest/ScenarioDefinition.java)
define inputs. Copy a case into ignored evidence, assign a new ID and edit the
intended settings rather than changing a reusable catalogue case.

On Minecraft 1.21.1, `--backend auto` and `--backend server` use the dedicated
server. Client requests, `--screenshots` and `--live` are unavailable. The runner
ignores unused capture lists in shared scenarios. It generates a fresh world,
renders the map, saves and closes the server.

| Scenario field | Contract |
| --- | --- |
| `seed` | Signed 64-bit decimal string |
| `settings.worldPreset` | `terrarium_expanded:earth` |
| `settings.base: bundled` | Shipped production resource; no overrides |
| `settings.base: server-earth` | Actual starter pack with recursive `presetOverrides`; vanilla integration |
| `settings.presetFile` | Complete scenario-relative player preset; excludes base/overrides |
| `region.center`, `region.chunks` | Geographic center and 1–32 chunks per axis |
| `region.blockBounds` | Alternative exact half-open rectangle, at most 512 blocks per axis |
| `region.haloChunks` | 0–8 context chunks |
| `region.requestOrder` | `sequential`, exact `reversed`, or `bounded-parallel` |
| `region.concurrency` | 1–8 outstanding bounded-parallel submissions, default four |
| `captures` | Optional poses for client-capable branches. Use `[]` here |
| `additionalDatapacks` | Scenario-relative folder/ZIP packs within runner scope |

If supplied, `datapackOrder` lists each installed pack exactly once, low to high
priority, including server-earth when present. Requested bytes, resolved preset,
active/saved pack order and effective settings are retained separately. Geographic
center does not move preset spawn; place spawn nearby explicitly. The halo is
context, not proof of edge independence. Startup/dependency loads can go beyond
the requested footprint. Per-stage tick budgets and launcher wall limits bound
batch operations.

`--structures on|off|scenario` overrides only the new world's generation switch
and archives original/effective scenario bytes. `--source-provenance` enables a
separate bounded post-generation replay. `--map-only` is for generated survey
map scenarios and rejects screenshots/live/source replay. Build/EULA options
match the [overview](README.md). `--offline` does not disable geographic access.

## Analyze retained diagnostics

```console
python scripts/visualtest/cli.py analyze --run build/visual-tests/RUN_ID --finding-id terrain-001
python scripts/visualtest/cli.py analyze --run build/visual-tests/RUN_ID --finding-id geography-001 --geography --min-step 4 --min-run 32
```

Default `terrain` retains observations; `--case coast|cave|monuments` selects
focused measurements. New finding IDs write JSON, Markdown, HTML and coordinate
overlays under `reviews/`. `--geography` adds structure-masked ground steps,
straight discontinuity runs, source-reference sea-level plateaus and a transect.
Thresholds select leads, not universal terrain errors. Ground/structure gaps
keep unsupported conclusions explicit. Comparisons use `--compare-run`; match
seed, effective settings, runtime/resources, source bytes and scored bounds.
Fluid/decorative observation ages can still differ.

`--expectations FILE --require-conclusion` follows the
[explicit check policy](analysis.md#declare-explicit-checks): exit 0 passed,
2 unsupported/no checks, 3 failed; invalid input exits 1. Ordinary analysis exits
zero when a finding is written, including observations needing interpretation.
It never rewrites parent failures or approves baselines.

For independent geography, `--geography --shoreline FILE` accepts retained WGS84
GeoJSON Polygon/MultiPolygon land in a FeatureCollection. Top-level
`visualtestReference` requires `name`, `source`, `version`, `uncertaintyMeters`
and complete `coverageBounds: [west,south,east,north]`. Rings must be closed;
split antimeridian crossings. Limits are 32 MiB/200,000 vertices and scenes at
most ten degrees per axis. The shoreline buffer defaults to 1,000 metres and
must cover reference uncertainty. Near-shore/coverage-edge points remain
uncertain; holes do not automatically become offshore ocean. Retain the actual
reference bytes, processing/licensing notes and hash. The tool never downloads
or preserves an external reference for you.

Source replay uses up to 4,096 evenly spaced columns (at most 64 per axis),
retaining raw/effective elevation, source/recovery evidence and generated-column
links under `data/source-provenance.json.gz`. Its phase is
`post-generation-production-replay`, with its own reads and clock. It cannot
trace original generation consumption; later caches and configured recovery
are insufficient causal evidence. Zero source elevation is no independent ocean
or no-data classification.

## Request and finish camera views

> **Minecraft 1.21.11 only.** The following commands document the client
> protocol used by that branch. Minecraft 1.21.1 cannot start a live session.
> Preserve the original game version when interpreting retained evidence.

Start `run SCENARIO --live` in one terminal and keep it open. In a second,
`status --run PATH` must report `reviewSession.state: ready`. Select a measured
map target and clear spectator pose. `analyze --case coast|cave|monuments` can
write a suggested request; inspect it before submission.

```json
{
  "schemaVersion": 1,
  "requestId": "shore-close-001",
  "parentRunId": "REPLACE_WITH_ACTIVE_RUN_ID",
  "captureId": "shore-close-001",
  "dimension": "minecraft:overworld",
  "position": {"x": 0.5, "y": 80, "z": 0.5},
  "yaw": 180,
  "pitch": 25,
  "width": 1600,
  "height": 900,
  "reason": "Inspect the measured shoreline target",
  "presentation": {"nightVision": true}
}
```

```console
python scripts/visualtest/cli.py capture --run build/visual-tests/RUN_ID --request REQUEST.json
python scripts/visualtest/cli.py finish --run build/visual-tests/RUN_ID
```

Pose Y is **feet**, eye Y is feet+1.62. IDs must be unique lowercase/hyphen names,
up to 80 characters, excluding reserved device names. Only overworld is supported.
Yaw is -360..360, pitch -90..90; dimensions are 320..3840 by 240..2160 and at most
8,294,400 pixels. Requests are at most 32 KiB with nonblank reasons ≤4,096 chars.
The owner confirms pose/readiness and captures the actual framebuffer; it changes
no terrain or generation settings. Every camera needs a 9×9 chunk footprint
(radius four). Prefer the original halo. Extra coverage requires an `expansion`
with exact aligned half-open footprint bounds, extending at most eight chunks
beyond the original halo. Prior expansions do not enlarge that allowance.

Acceptance is not completion. Require a terminal passed `capture-complete`
receipt, `imageWriteComplete`, matching IDs/pose/dimensions and verified PNG/hash.
Inspect the image and usefulness metadata; a sky-only/obstructed frame is no
terrain evidence. Capture clocks differ from initial blocks, maps and later save.

`finish` must reach stopped state, successful save/context closure and owning
launcher exit. Default capture/finish waits are 300 seconds (`--wait-seconds`
1..3600); timeout leaves the published request pending and does not kill or cancel
the owner. Inspect the eventual receipt rather than reusing an ID. Stopped
sessions cannot reopen saved evidence. `--failure-probes` and `probe live|sharing`
belong only to intentional disposable infrastructure tests.

## Outcomes and retention

A successful ordinary run requires **both** `results.json.status: passed` and
`launch-status.json.status: success`, required artifacts and normal save/closure.
Expected-invalid-input cases can pass their precise rejection without a world.
A successful screenshot never erases generation or shutdown failure.

| Artifact | Meaning |
| --- | --- |
| `scenario.json`, `configuration/` | Exact/effective settings, resources and pack identities |
| `manifest.json`, `results.json`, `launch*.json` | Bounds, stages, assertions, inventory and process outcomes |
| `images/surface.png` | Squaremap scored surface, one pixel per block column |
| `data/columns.json.gz`, `data/diagnostics.json` | Lossless generated-column observations and policies |
| `data/source-samples.json.gz`, `data/investigation-inputs.json` | Supporting production model references at a separate phase |
| `data/structures.json`, `configuration/vanilla-monument.json` | Actual starts and placement/tag configuration |
| `captures/`, `capture-sessions/` | Initial/follow-up images, requests and receipts |
| `review-baseline/`, `report.initial.html` | Immutable initial live metadata and original report |
| `runtime/earth-world/`, runtime cache, `logs/` | Saved world, retained source bytes and diagnostics |

Raw pixel `(u,v)` maps to `(minX+u,minZ+v)`, north up. `visibleY` includes cover,
fluids and structures; accepted `groundY` excludes versioned cover but can still
include structures. Null/unknown ground is not elevation zero. Surface-water
classes differ from buried fluid intervals. Slices are no full 3D connectivity
proof. Model source references differ from actual blocks and retain their recorded
policy version; never relabel historical evidence under newer production rules.
Noon/clear weather are presentation choices; ordinary simulation continues.

Finish active reviews before retention. `export --run CLOSED_PATH` verifies a
closed bundle into ignored evidence, retaining the files needed for later replay.
Keep original IDs/hashes, source/reference bytes when needed, clocks, controls
and omitted dependencies. Gradle `clean` deletes build runtimes/caches. Compact
survey and verification bundles state their omissions; they do not preserve a
full save or every source byte. Existing evidence and failed attempts remain intact.
