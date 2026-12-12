# Stage 4 live review contracts

Live review extends the existing Stage 3 bundle and official Fabric client GameTest. It observes the same active Earth world and client connection. A copied bundle or retained save is evidence; it cannot receive captures after its owning test stops. Executing a scenario again creates another run and world.

## Start, observe and finish

```powershell
.\scripts\region-review.ps1 bundled-defaults -LiveReview
.\scripts\capture-followup.ps1 -RunDirectory 'build/visual-tests/<run-id>' -Request 'my-capture.json'
.\scripts\finish-review.ps1 -RunDirectory 'build/visual-tests/<run-id>'
```

The region command stays running. Use another PowerShell 7 terminal for capture and finish commands. The existing Java, accepted-EULA, graphical desktop, cache and `-Offline` requirements still apply. `-Offline` only controls Gradle dependency resolution.

The active test publishes `starting`, then `ready` after its initial map, diagnostics and fixed captures. A capture changes it to `busy`, then back to `ready`. A valid finish request changes it to `finishing`; the owner saves, releases its tickets and lets the official framework close the contexts. `stopped` records normal closure, while `failed` records unsuccessful termination. Queued captures refused during closure receive explicit unsuccessful receipts.

The live Gradle task has no overall wall-clock timeout. While idle, the GameTest uses official tick waits and updates its heartbeat every 20 controlled ticks. Individual game operations remain bounded: pose confirmation uses up to 400 ticks, and download, render and cache-observation waits use up to 6000 ticks each. These bounds report failed work; they never choose a user answer or finish a review automatically.

Atomic Java publications retry transient Windows sharing/access-denied failures for up to two seconds on an I/O worker; official waits keep game phases advancing. This also covers regional metadata, reports and cache finalization. The post-JVM Gradle writer retries for up to ten seconds. Command readers permit delete sharing and close the file before parsing large JSON, so polling cannot monopolize the publication target. Permanent failures remain explicit and preserve earlier complete records. Session `atomicPublicationRetries` exposes the retry count for local diagnosis.

Capture and finish wrappers default to a 300-second operation deadline, configurable with `-WaitSeconds` from 1 to 3600. A capture command deadline writes `command-result.json` with `status=incomplete` and `reasonCode=request-timeout`; the published request may still complete later. A finish deadline leaves the finish request published. Neither wrapper terminates Minecraft. Only the owning region runner controls its process.

## Run-owned files

All paths below are relative to the parent run directory:

| Path | Contract |
| --- | --- |
| `review-session.json` | Atomically updated active test identity, lifecycle, heartbeat, bounds and owner-process evidence. |
| `review-finish.json` | Explicit finish request: `schemaVersion`, `parentRunId`, `activeTestId`, `requestedAt`. |
| `review-finish-result.json` | Owning test's terminal finish-acceptance or identity-rejection result. Acceptance precedes save/shutdown completion. |
| `report.initial.html` | Initial offline report kept at the bundle root, so its original relative artifact links work. |
| `review-baseline/manifest.json`, `results.json`, `report.html` | Immutable copies of the initial review metadata/report. The nested report's relative artifact links should be read through `report.initial.html`. |
| `review-baseline/artifacts.json` | Initial artifact inventory for preservation/hash checks. |
| `review.html` | Offline index linking additional requests, terminal receipts, observation manifests and actual client images. |
| `capture-sessions/<requestId>/request.json` | Original atomically published capture request. |
| `capture-sessions/<requestId>/receipt.json` | Owning test's accepted or terminal capture result. |
| `capture-sessions/<requestId>/manifest.json` | Additional snapshot, parent identity, coverage and source/cache provenance. |
| `capture-sessions/<requestId>/<captureId>.png` | Fully written real Minecraft framebuffer, when capture succeeds. |
| `capture-sessions/<requestId>/command-result.json` | Wrapper failure/timeout evidence; it does not replace an accepted receipt. |
| `capture-rejections/<requestId>-<uuid>.json` | Duplicate-request rejection preserved without overwriting the first request's evidence. |

The normal parent manifest/results/report continue through their existing final save and artifact finalization. The initial copies and original image set remain available for comparison. A PNG or report appearing on disk does not itself establish a successful observation.

## Session and request identity

`review-session.json` has `schemaVersion: 1`, `parentRunId`, unpredictable `activeTestId`, `state`, `heartbeatAt`, `processId` and `processStartInstant`. The process-start instant distinguishes a live owner from an unrelated process that reused its PID. Additional fields include `scenarioId`, initial manifest path/hash, actual server/game ticks, original `generatedBounds`, dimension `minY`/`maxYExclusive`, resolution/expansion policies and required footprint radius. Closure adds its timestamp, save/context-close observations and expansion-ticket release evidence.

A request names both the parent run and active test. The command wrapper fills an omitted `activeTestId` from the current session; a supplied mismatching identity is rejected. The GameTest validates identity again before any camera action.

```json
{
  "schemaVersion": 1,
  "requestId": "water-edge-001",
  "parentRunId": "the-existing-run-id",
  "activeTestId": "the-current-test-identity",
  "captureId": "water-edge-close",
  "dimension": "minecraft:overworld",
  "position": { "x": 0, "y": 180, "z": 0 },
  "yaw": 180,
  "pitch": 65,
  "width": 1600,
  "height": 900,
  "footprintRadiusChunks": 4,
  "reason": "Inspect the measured boundary selected in the parent water layer"
}
```

Those coordinates are illustrative. A real request uses a selected map pixel and numeric layers: raw north-up pixel `(u,v)` is block `(minX+u,minZ+v)`. Resolve camera Y from the ground/water data and record the absolute pose. Only the overworld is supported.

IDs match `[a-z0-9][a-z0-9-]{0,79}`; the Java consumer also rejects Windows reserved device names. `requestId` equals its directory name, and `captureSessionId` equals `requestId`. A request directory is reserved once, and a `captureId` cannot be accepted twice in the live test. Output names are derived inside that directory; arbitrary output paths are unsupported.

All pose values must be numeric and finite. Y is limited to the actual dimension range with a presentation allowance of 64 blocks below and 1024 above. Yaw is in `[-360,360]`, pitch in `[-90,90]`. Width and height are integers in `[320,3840]` and `[240,2160]`, with at most 8,294,400 pixels. The reason is nonblank and at most 4096 characters. Payloads larger than 32 KiB are rejected.

The footprint consists of the containing camera chunk plus four chunks in each horizontal direction. Its radius defaults to 4 and must equal 4 when supplied, matching actual client/server render distance. Negative positions use mathematical floor division. Prefer already generated coordinates. Without an explicit expansion declaration, every footprint chunk must lie inside the original parent halo and pass actual FULL-chunk readiness.

If a view needs more chunks, add an `expansion` object containing exactly `minX`, `minZ`, `maxXExclusive` and `maxZExclusive`. These must be integer, half-open, 16-block-aligned bounds matching the camera's complete 9×9 chunk footprint. The declaration requests at most 81 FULL chunks and may extend at most eight chunks beyond each side of the original parent halo. Earlier captures never enlarge this limit implicitly.

For example, a camera at `x=-96.01,z=0` lies in chunk `(-7,0)` and its radius-four footprint is:

```json
"expansion": {
  "minX": -176,
  "minZ": -64,
  "maxXExclusive": -32,
  "maxZExclusive": 80
}
```

Only use that declaration with the corresponding absolute camera position and a parent whose permitted margin contains it. Wrong/missing bounds, fractional/overflowing coordinates, an arbitrary larger rectangle or an undeclared out-of-parent footprint are rejected before generation.

The owner records cache, global chunk and footprint observations before generating the declared expansion. It requests missing FULL chunks in ascending Z/X order with batches of at most four futures and one 6000-tick deadline. Completed saved chunks can be loaded rather than newly generated; the manifest records that distinction as unknown. Vanilla dependencies/prefetch can observe other chunks, which remain visible in global chunk/cache provenance. An existing failed Earth FULL chunk remains a failure and is never retried or regenerated by review.

The review owns new FORCED tickets only outside the original parent halo and retains them through capture and the owner's save. The owner releases these tickets before releasing the original region tickets, including on failure. `expansionGeneration` records declared bounds, request order/batch/deadline, initial missing count, requested chunk positions, owned tickets, completion and ticks/duration. Additional data/coverage belongs to the capture-session manifest and receipt provenance; original maps, measurements and initial metadata are preserved.

## Accepted and terminal receipts

Requests are consumed serially by the single owning test. Multiple agents may submit separate request IDs, but only one camera operation runs at a time. Directory reservation and temporary-sibling/rename publication prevent partially written requests from becoming visible to the consumer.

Windows readers can briefly deny an atomic replacement when they omit delete sharing. Atomic publication retries sharing/access-denied move failures for at most approximately two seconds, then reports failure while retaining the previous complete record. Other I/O errors are not retried. Live state, acceptance, completion, rejection, manifest and review-index publications run on an I/O worker while official predicate waits advance game time; retry sleeps never block the GameTest thread. Command readers open retained JSON with read/write/delete sharing.

Acceptance writes `status: "incomplete"`, `reasonCode: "accepted"`, `terminal: false` and `acceptedAt`. The IDs and original `requested` payload are already recorded. Acceptance confirms validation and ownership; capture readiness and image completion still remain.

A final receipt has `terminal: true`, `completedAt`, all correlation IDs, the original request, a Stage 3 result status (`passed`, `failed`, `incomplete`, `unsupported`) and a specific `reasonCode`. Terminal receipts are retained and never replaced by another attempt. Required unsuccessful captures return a nonzero command result.

A successful receipt records `actual` dimension, position, eye Y, yaw/pitch, framebuffer dimensions, spectator/presentation settings and client tick; `startedServerTick`/`observationServerTick`; official download/render wait counts; image-write completion; relative `imagePath`, SHA-256, byte count and decoded dimensions; duration and provenance changes. The wrapper verifies correlation identities, owning image path, hash and PNG header/dimensions before returning success.

Malformed input, stale/wrong parent or test, duplicate/conflicting IDs, unsupported dimensions/resolution, invalid pose and out-of-bounds footprints have explicit rejection results. Missing FULL chunks, disconnection, unavailable rendering and incomplete/failed image writes are capture failures. A stopped session returns an explicit unsupported result such as `session-stopped`. Wrapper-observed owner loss or timeout is retained separately, without replacing the test's accepted receipt.

The observation manifest links the immutable parent manifest/hash, seed/profile/settings, runtime and mapping/recovery fingerprints. It records original parent bounds, initial/before-capture/final footprint readiness, declared expansion work when requested, before/after cache inventories and changes, global chunk-holder observations and actual snapshot tick/game time. Newly observed FULL holders can represent disk loading or new generation; the pipeline does not infer which happened. Cache inventories conservatively include startup, prefetch and recovery candidates and do not claim an exact consumed-tile list. Original source bytes/settings remain the comparison authority.

## Explicit infrastructure failure probes

Failure probes are test-only operations, disabled for ordinary review. Start a disposable run with both flags to enable them:

```powershell
.\scripts\region-review.ps1 bundled-defaults -LiveReview -FailureProbes
```

Add a `testFailure` field to an otherwise valid capture request. The only supported values are:

| Value | Deliberate operation |
| --- | --- |
| `missing-chunk` | Inspect an unrequested distant chunk without loading/generating it, exercising missing-FULL rejection and retaining the probe's coverage observation. |
| `image-write-failure` | Reserve the intended PNG path as a directory, exercising a real screenshot-output failure without editing terrain. |
| `disconnected-client` | Close the official client connection before capture. This stops the parent review with failure; use a separate disposable run or submit this probe last. |

The request/receipt and observation manifest label these as `infrastructureFailureProbe`. They prove infrastructure failure handling and cannot serve as terrain regression passes. Without `-FailureProbes`, `testFailure` requests are rejected with `failure-probe-disabled`. The probes do not authorize block/fluid edits or reopening a retained save.
