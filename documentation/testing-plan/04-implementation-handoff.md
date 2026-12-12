# Stage 4 — Agent review and terrain regression investigations

Status: **implemented; the infrastructure exit gate passed on December 12, 2026 (America/Halifax).** See the [operating handoff](04-agent-review-handoff.md) and [implemented live contracts](04-live-review-contracts.md) for verified commands, evidence and limitations. The historical issue expectations remain unverified. Target Minecraft **1.21.11 / Fabric**, using the official client GameTest framework. Scope is Terrarium generation with vanilla Minecraft biomes, blocks, features, and structures. This stage adds agent-driven review and investigations of GitHub issues **#6 and #7**.

## Prerequisite: stage 3 exit gate

Complete [stage 1](01-minecraft-test-framework.md), then [stage 2](02-world-scenarios.md), then [stage 3](03-maps-and-artifacts.md) before implementing this stage.

The incoming handoff must include:

- A working official Fabric client GameTest task and the local `region-review` runner.
- Genuine Earth preset/default and player-configuration paths, with actual seed/profile validation.
- The stage 2 scenario/manifest/bounds contracts and a core-only generation runtime.
- Stage 3 squaremap output, ground/water/biome/cave/structure measurements, fixed Minecraft captures, and a readable local report.
- Proven chunk/render/PNG-write completion, explicit failure reporting, and safely retained evidence.

Do not repeat framework setup, introduce new scenario schemas, or move earlier exit gates into this document. This stage extends the preceding contracts. Its scope does not include biome/structure/world-generation add-ons, another loader, CI, or a new automation framework.

## Handoff objective

An agent opens a stage 3 report, identifies a suspicious region, submits a coordinate-driven request, receives another image of that same live world, and records a supported finding. Use that loop to investigate excessive vanilla ocean monuments, Canadian coastal artifacts, and cave-water discontinuities.

```mermaid
flowchart TD
    A[Stage 3 report and completed data layers] --> B[Add live review mode to the same GameTest]
    B --> C[Validate and serialize capture requests]
    C --> D[Official client and render helpers capture PNG]
    D --> E[Receipt and linked review finding]
    E --> F[Investigate issue 6 structure density]
    F --> G[Investigate issue 7 coastlines]
    G --> H[Investigate issue 7 cave water]
    H --> I[Document local operation and final evidence]
```

Implement the steps below in order. Complete each step's check before proceeding.

## Step 1: Verify the incoming baseline

Run one stage 2 vanilla Earth scenario through the completed stage 3 exporter. Open its actual surface, elevation, water, biome, and structure/cave outputs as applicable. Check the manifest, settings, bounds, completeness, and fixed screenshot.

Confirm that all sampled biome registry IDs are `minecraft:*` and that no optional terrain, biome, or structure-spacing mod is installed. Keep only the required Terrarium dependencies and observation/testing tools. Preserve the starter/bundled-default distinction from stage 2.

**Check:** an agent can identify a real map pixel and its corresponding block coordinate using the existing bounds, without guessing orientation or treating a missing tile as ocean.

## Step 2: Keep a review test active

Extend the existing GameTest scenario with an explicitly requested live-review mode. After its initial outputs are complete, keep the same world and test contexts available for local requests. Normal batch execution should still finish normally when review mode was not requested.

Use a small scenario-level file request loop. Advance controlled game time with `ClientGameTestContext.waitTick()` or the framework's predicate/tick waits while no request is ready. Do not block the test on a conventional file wait while the framework leaves game threads paused. Use official `runOnClient`, server-context helpers, rendering waits, and `takeScreenshot` for actions already supported by the framework.

Record test state such as `starting`, `ready`, `busy`, `finishing`, `stopped`, or `failed` with the run identity. Only the owning runner may terminate its test process. Document an explicit finish request or equivalent local command; this is a review-session control, not a user clarification/approval dialog.

**Check:** the same GameTest can emit its initial report, remain ready, process another observation, then save/finish without manual player actions or a separate persistent control service.

## Step 3: Add capture requests and durable receipts

Extend the stage 2 runner to expose the local `capture-followup` operation by submitting a request to the parent run's active test. The design payload below is illustrative; the implemented runner also binds the active test identity and supports recorded presentation/declared expansion. See the [current contracts](04-live-review-contracts.md) before constructing a request:

```json
{
  "schemaVersion": 1,
  "requestId": "inspect-water-edge-001",
  "parentRunId": "example-run-001",
  "captureId": "water-edge-close",
  "dimension": "minecraft:overworld",
  "position": {
    "x": -16,
    "y": 180,
    "z": -16
  },
  "yaw": 180,
  "pitch": 65,
  "width": 1600,
  "height": 900,
  "reason": "Inspect the boundary identified in the parent water layer"
}
```

Those coordinates are illustrative. Actual requests derive from an inspected report or measured blocks.

Validate the parent run and active test identity, dimension, finite pose values, permitted image dimensions, unique IDs, and a bounded requested footprint. Serialize requests so two agents cannot race over camera state. Publish requests and receipts atomically, and distinguish an accepted request from a completed capture. Resolve output names inside the owning capture-session directory.

Return a receipt containing at least:

| Field | Meaning |
| --- | --- |
| `requestId`, `parentRunId`, `captureSessionId`, `captureId` | Correlates the request, original evidence, and additional observation. |
| `status`, `reasonCode` | Uses the stage 3 result vocabulary; includes a specific reason for failed/incomplete/unsupported requests. |
| Requested and actual dimension, pose, and resolution | Shows where and how the real client observed the world. |
| Readiness and tick observations | Confirms required chunks, rendering, and image-write completion. |
| Relative image path and hash | Identifies the fully written, decoded PNG. |
| Snapshot/provenance changes | Records any newly loaded/generated chunks or consumed tiles. |

Use stage 3's failure categories rather than inventing a second result format. A stale/stopped session returns an explicit result such as `status=unsupported`, `reasonCode=session-stopped`; a required capture returns a nonzero command result if it cannot complete.

Store the extension under the parent run:

```text
capture-sessions/
  <captureSessionId>/
    request.json
    receipt.json
    manifest.json
    <captureId>.png
reviews/
  <findingId>.json
  <findingId>.md
```

The capture-session manifest extends stage 3 metadata with parent identity, actual world tick/snapshot, and new data/coverage. Preserve the original manifest, results, and image set. A report can link to the new session without replacing its original evidence.

**Check:** an agent receives a unique receipt and valid image for a successful request. A disconnected client, wrong parent, duplicate/conflicting request, missing chunk, or incomplete image produces a clear unsuccessful receipt.

## Step 4: Make the inspection loop reproducible

Use the stage 3 north-up image bounds. A pixel `(u,v)` identifies `(minX+u, minZ+v)` at one pixel per column. Use numeric ground/water layers to choose camera Y, then record the resolved absolute pose. Geographic conversions use the production projection helper at the recorded Earth zoom.

A finding should include scenario/run IDs, relevant layer, pixel/block bounds, observed symptom, supporting numeric evidence, confidence, and the next requested view or check. Compare surface, ground, water, and biome evidence before blaming generation. Client views provide context; structure counts and fluid connectivity require the actual measurements.

Prefer already generated regions. If a view requires additional chunks, generate the declared expansion and update only the capture-session provenance. Do not edit blocks, replace fluids, or regenerate the scene to improve a picture. Spectator camera and explicit presentation changes are acceptable and must be recorded.

**Check:** demonstrate map selection to receipt to camera view at the corresponding location, with the same seed/profile/data identity and preserved parent evidence.

## Step 5: Verify failure and shutdown behavior

Test the live-request loop's missing-chunk, disconnected-client, stale-parent, image-write failure, and stopped-test paths. Retain useful reports and partial evidence with the correct status. A report or PNG appearing on disk is not itself success.

Before normal finish, save and record completion, finalize artifacts, release owned tickets, and let the official framework close its contexts. Preserve evidence outside any directory subject to framework cleanup.

The framework closes Minecraft after tests finish. Public `TestWorldSave.open()` supports an appropriate singleplayer handle from earlier in the same test; arbitrary cross-process reopening is not assumed. Never pass an original or copied retained save to `createServer(Properties)`: fresh creation deletes its destination. A newly executed scenario is a new run, not another observation of the original save.

**Check:** stopped tests refuse further live captures and preserve their evidence. Finishing one run does not clear an earlier run, a player world, or the shared tile cache.

## Step 6: Investigate issue #6 — ocean monument density

Source: [issue #6](https://github.com/intplex/terrarium-expanded/issues/6), including [the wider aerial reference](https://github.com/intplex/terrarium-expanded/issues/6#issuecomment-7353443618).

The report describes zoom 8 near west Africa, approximately one monument per 100 blocks, and an image said to span 9000 by 5000 blocks. Treat these as reported observations requiring measurement. Use normal vanilla structures with no structure-spacing add-on or biome provider.

1. Create an intake record with all available seed, exact profile, coordinates, zoom, settings, and versions; mark missing items explicitly. A new representative ocean scene is issue-inspired until original setup matches.
2. Run a bounded zoom-8 ocean scenario with structures enabled and archive the unmodified resolved vanilla structure-set/biome-eligibility configuration. Keep the village-only Terrarium toggle separate from other structures.
3. Count unique actual monument starts whose start chunks lie inside the scored bounds. Do not count repeated structure references, bright map dots, or blocks of one structure as separate monuments. Record footprint-edge handling.
4. Measure counts per generated area, eligible ocean coverage, nearest-neighbor start spacing, and layout. Overlay starts/bounds on the stage 3 map and request a closer view of representative starts.
5. Derive expectations from resolved vanilla placement/eligibility rules and reviewed evidence. Do not invent a universal count, assume equal density across unrelated landscapes, or add a nonexistent monument-density preset field.
6. Enlarge the region or use additional recorded seeds only if the initial result has insufficient eligible starts. The reported full footprint is about 176,000 chunks and is not the default local test workload.
7. Save the finding, measured distribution, setup gaps, and any minimal candidate regression. A terrain fix, if needed, is a separate implementation change with before/after evidence.

**Check:** the result identifies actual vanilla structure density and spacing, states whether there is enough evidence to judge excess, and links every illustrated monument to measured structure data. Missing reproduction input or an insufficient sample cannot appear as a passing regression.

## Step 7: Investigate issue #7 — Canadian coastlines

Source: [issue #7](https://github.com/intplex/terrarium-expanded/issues/7) and [the coastline/recovery comment](https://github.com/intplex/terrarium-expanded/issues/7#issuecomment-7626460224).

The issue shows stair-step/rectangular coastal transitions and unusual water/land boundaries. Its suggested connection to an external pre-generator is a hypothesis. Do not add that tool to this vanilla-generation plan; use the internal region runner and controlled request order instead.

1. Resolve the reported area and setup as far as existing evidence allows. Do not convert HUD block coordinates to latitude/longitude until Earth zoom is known.
2. Generate a small verified northern Canadian coast in the core-only runtime. Record terrain/water/recovery tile identities, hashes, applied recovery rules, and source zooms.
3. Compare actual ground, exposed water, floor, biome, and chunk-grid layers. Export source-sampling reference data separately; it is supporting input evidence, not a substitute for the generated blocks.
4. Use closer and overhead framework captures to confirm that a map artifact corresponds to actual world state. Black or transparent map coverage is not automatically missing terrain.
5. Compare selected zooms and recovery-boundary scenes, then sequential/reversed/bounded-concurrent generation in fresh worlds with matching settings/data. Distinguish genuine coastal cliffs from a scene-specific discontinuity.
6. Record whether the evidence points to source data, generation, water repair, map presentation, or an unresolved combination. Avoid a universal adjacent-height threshold that rejects legitimate relief.

**Check:** a suspicious area is located in actual block data and at least one real client view, with enough provenance to separate source-data problems from generation or rendering hypotheses.

## Step 8: Investigate issue #7 — cave water

Treat cave flooding as a separate case from coastline shape. Use Terrarium's own caves/carvers/aquifer/inland-water settings and vanilla Minecraft blocks; no cave or fluid add-on is required.

1. Verify a cave opening or connected region in a recorded scene. Select a seed/bounds that actually exercise the behavior; an empty cave sample cannot prove correct flooding.
2. Capture fixed-Y cave/fluid slices, selected sections, water-surface/floor data, and column fluid intervals across chunk boundaries.
3. Check hydraulic connection to mapped ocean/lake/river water and the per-column permitted water ceiling. Keep sealed dry caves, terrain envelope, source/flowing water, ice, and other fluids distinct.
4. Mark connectivity that exits the generated diagnostic bounds as unresolved, or expand the measured halo. Do not classify a truncated connected component as sealed.
5. Compare declared cave-fluid modes and generation orders in fresh matched-input worlds. Record the tick age; separate generated state from later fluid updates using explicit framework waits.
6. Request closer/underwater client views at the measured boundary. Do not drain or fill the world to expose the evidence.

**Check:** the finding supports or rejects a specific water-continuity/ceiling expectation using actual fluid measurements, and the client view points to the same coordinates. Top-down surface appearance alone cannot establish that underground flooding is correct.

## Reference images and coordinate leads

These references belong only to #6 and #7. HUD positions may be player, camera, or map-cursor positions rather than defect centers. They do not establish the complete saved profile. Preserve original report game/loader context when comparing with current Fabric 1.21.11 results.

| Reference | Visible lead / symptom | Limit |
| --- | --- | --- |
| [#6 wider map](https://github.com/user-attachments/assets/266e4374-b975-42d1-8533-9c0bec56a826) | X=-2700, Y=0(62), Z=3316; Deep Lukewarm Ocean; many bright dots and coastline to the right. | Dots require structure-start verification; the reported footprint does not define exact bounds. |
| [#7 coast 1](https://github.com/user-attachments/assets/51e804b6-4215-4771-a329-cca03955a51f) | X=-17490, Y=56(68), Z=-27440; Deep Frozen Ocean; broad coastal transitions. | Zoom, seed, and precise defect center remain unconfirmed. |
| [#7 coast 2](https://github.com/user-attachments/assets/9a032361-16d7-4123-bbfe-cd5034304afd) | Approximately (-16997,110,-27066); a flat water area meets a straight drop beside snow-covered carved terrain. | The image alone does not establish root cause or hydraulic connectivity. |
| [#7 coast 3](https://github.com/user-attachments/assets/4f296420-41e0-4948-8699-a35f619d924e) | X=-15558, Y=62, Z=-25016; Frozen Ocean; stair-step coasts and a north-south dark line. | Black coverage at the lower right may be an unmapped area. |
| [#7 cave](https://github.com/user-attachments/assets/b5dcc03d-459d-487f-9bee-64e1a1c03006) | Approximately (-15402,87,-7251); forested opening with abrupt water edges/steps over rock. | Underwater connection and water ceilings need the stage 3 diagnostic data. |

No image or text report alone counts as an executed reproduction. Preserve issue-inspired and confirmed-reproduction labels separately; do not block general runner work on missing historical metadata.

## Step 9: Deliver the local operating handoff

Document the actual implemented commands and verified local paths; do not present proposed names as working commands before they run. The handoff must let another agent:

1. Choose a stage 2 vanilla scenario and validate the requested player settings.
2. Run `region-review`, inspect the stage 3 report/data/completeness, and select an affected coordinate.
3. Submit `capture-followup` to the still-active test and inspect the receipt and actual image.
4. Record a finding for #6, #7 coastlines, or #7 cave water with measured evidence and explicit limitations.
5. Finish/save the session and find its retained report, settings, source-data fingerprints, logs, and world.

Include a small local smoke selection and an explicitly selected larger issue/atlas batch. Measure runtime and disk usage before expanding region size. Keep source bytes/settings fixed when comparing generation order or candidate fixes, and preserve original baseline acceptance rules.

## Exit gate and final output

This final stage passes only when the preceding three stage gates remain satisfied and:

- An agent completes a real map-to-coordinate-to-follow-up-image loop in one actual vanilla Earth test world.
- Requests are serialized, receipts are durable, failure/stopped-session paths are demonstrated, and original evidence is preserved.
- #6 has an actual monument census with placement/eligibility evidence, or an explicit insufficient-data/sample finding.
- #7 coastline and cave-water investigations are separate records with block/diagnostic/client evidence, or explicit unresolved setup gaps.
- A core-only runtime inventory and a documented local command/report handoff are sufficient for another agent to repeat the work.

The infrastructure can pass while an issue remains unresolved. An issue regression becomes a passing automated test only after its setup and expectation are verified. New terrain behavior changes, add-on compatibility, other issue reports, and hosted automation remain outside this stage.
