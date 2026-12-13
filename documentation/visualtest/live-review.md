# Inspect an active world

A live review keeps the same official Minecraft client/server context open after initial maps and diagnostics. Initial screenshots are optional (`--screenshots`); without them, the client still connects for requested follow-up views. Prefer [regional Squaremap images](surveys.md) for broad inspection and use camera views for a stated need or user request. A saved/copied bundle cannot receive captures after its owner stops; start a new diagnostic scenario instead.

## Start and select a view

In the owning terminal:

```powershell
python scripts/visualtest/cli.py run bundled-defaults --live
```

Keep it running. In a second terminal, set `$run` to the new printed path and inspect `report.html` and `data/columns.json.gz`. Read live state through `status --run`; wait for `reviewSession.state: "ready"` before submitting captures. The following examples use a PowerShell variable:

```powershell
$run = 'build/visual-tests/REPLACE-WITH-THE-NEW-RUN-ID'
python scripts/visualtest/cli.py status --run $run
```

Choose a map pixel and record its world target. Raw pixel `(u,v)` is `(minX+u,minZ+v)`. Use numeric ground/water/visible heights to choose a clear spectator pose. Request `position.y` is **player feet**; the spectator eye is 1.62 blocks higher. A target voxel center at Y=32.5 therefore needs feet Y=30.88 when the eye should occupy that center. Looking at a target and putting the camera inside it are different operations.

The analyzer can propose a measured view:

```powershell
python scripts/visualtest/cli.py analyze --run $run --case coast --finding-id coast-view-001
python scripts/visualtest/cli.py capture --run $run --request "$run/reviews/coast-view-001.request.json"
```

Use `--case cave` or `--case monuments` as appropriate. Submit a generated request only when the finding actually includes one. Inspect the selected target, pose and reason first; an inward-clamped camera can be obstructed. The analyzer's success means it retained an analysis, not that the reported issue is resolved.

## Supply a camera request

This request shape is illustrative. Replace the parent ID and absolute pose using the active run's bounds and measurements:

```json
{
  "schemaVersion": 1,
  "requestId": "shore-close-001",
  "parentRunId": "REPLACE-WITH-THE-NEW-RUN-ID",
  "captureId": "shore-close-001",
  "dimension": "minecraft:overworld",
  "position": { "x": 0.5, "y": 80, "z": 0.5 },
  "yaw": 180,
  "pitch": 25,
  "width": 1600,
  "height": 900,
  "reason": "Inspect the measured shoreline selected from the parent numeric water layer",
  "presentation": { "nightVision": true }
}
```

Save it as JSON and submit it with `capture --run $run --request <file>`. Omit `activeTestId` to let the controller read the current unpredictable test identity. A supplied identity must match. Request/capture IDs must be new, match `[a-z0-9][a-z0-9-]{0,79}`, and cannot be reserved Windows device names. Duplicate IDs preserve the original evidence and return a separate rejection.

Only the overworld is supported. Values must be finite; yaw is -360..360 and pitch -90..90. Resolution bounds are 320..3840 wide, 240..2160 high and at most 8,294,400 pixels. Reasons are nonblank and at most 4,096 characters; requests are at most 32 KiB. Y must fit the recorded dimension/presentation policy. The owning test validates these limits before moving the camera.

The owner uses spectator presentation, confirms the pose, waits through official chunk-download/render helpers, takes the real framebuffer screenshot and verifies its completed file. Rendered-camera, centre-ray and usefulness metadata help identify wrong-camera, sky-only, obstructed or low-information views. Read the [meaningful screenshot policy](diagnostics.md#keep-screenshots-meaningful): even a `usable` view needs inspection to confirm it explains the selected target. Captures do not edit blocks, fluids, the seed or generator settings. Night vision is a recorded presentation option, not proof that an underground view is unobstructed.

The capture command normally prints the outcome, image/receipt location, actual pose and usefulness warning. Add `--output-level debug` for the complete receipt, including chunk and cache provenance. Both levels preserve the complete receipt on disk.

## Coverage and declared expansion

Every camera needs its containing chunk plus four chunks in each horizontal direction: a **9×9 chunk footprint**. `footprintRadiusChunks`, if supplied, must equal 4. For negatives use `floor(x/16)` and `floor(z/16)`, not truncation toward zero.

Prefer a pose whose entire footprint fits the original generated halo. To go beyond it, add an `expansion` object matching exactly the camera footprint. For a camera at X=-96.01, Z=0 the containing chunk is (-7,0), so its declaration is:

```json
{
  "expansion": {
    "minX": -176,
    "minZ": -64,
    "maxXExclusive": -32,
    "maxZExclusive": 80
  }
}
```

Insert that property into the complete capture request only for a matching pose and a parent with a permitted margin. Bounds must be integer, half open, 16-block aligned and exactly 9×9 chunks. Expansion may reach at most eight chunks beyond each side of the original parent halo; earlier expansions do not enlarge that limit. The owner requests at most 81 FULL chunks in bounded batches and retains owned tickets through capture and save. It cannot always distinguish disk loading from new generation, so coverage provenance stays conservative.

Undeclared out-of-parent coverage, wrong bounds, failed FULL chunks, disconnection and incomplete image writes produce unsuccessful receipts. Expansion observations belong to that capture; they do not rewrite the original scored maps or initial diagnostics.

## Read completion and finish

`accepted` means validation succeeded and work began. It is not a completed screenshot. A successful receipt needs `terminal: true`, `status: "passed"`, `reasonCode: "capture-complete"`, `imageWriteComplete: true`, matching IDs, actual pose/resolution, image path and SHA-256. The wrapper verifies ownership, hash and PNG dimensions before returning zero. Inspect the image as well as its receipt.

The session moves through `starting`, `ready`, `busy`, `finishing`, then `stopped` or `failed`. Requests are serialized even when several agents submit unique IDs. `review.html` links requests, receipts, observations and images. Immutable initial metadata remains in `review-baseline/`; use `report.initial.html` for its original relative artifact links.

Finish from the second terminal after all requested observations are complete:

```powershell
python scripts/visualtest/cli.py finish --run $run
```

Wait for command success, `state: "stopped"`, `saveCompleted: true`, official context closure and the owning launcher's successful exit. Finish acceptance precedes save/closure. The final parent report and inventories are published after shutdown. A `failed` session or nonzero launcher remains a failed run even if earlier captures succeeded.

Capture and finish default to a 300-second operation wait (`--wait-seconds` supports 1..3600). A command timeout records incomplete work and leaves its request published; it does not terminate Minecraft, cancel the capture, or imply the owner failed. Inspect the eventual terminal receipt rather than retrying the same ID. Stopped sessions reject captures explicitly. The live owner has no overall wall-clock timeout and remains open until explicit finish or failure; it does not auto-finish because the agent is idle.

For deliberate infrastructure checks, start a separate disposable run with `run <scenario> --live --failure-probes`. Use `probe live --run $run` for the live protocol probes or `probe sharing --run $run` for file-sharing behavior. Add `--disconnect` to the live probe only when intentionally failing that disposable parent. Full command syntax is available through `python scripts/visualtest/cli.py probe --help`. Probe failures are infrastructure observations, not terrain evidence; do not enable them in an ordinary investigation.
