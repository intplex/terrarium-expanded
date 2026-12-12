# Stage 4 implementation handoff

**Stage 4's infrastructure exit gate passed on December 12, 2026 (America/Halifax).** Stage 4 extends the existing Fabric 1.21.11 GameTest and Stage 3 bundle with same-world review, durable capture receipts, declared bounded expansion, and separate issue investigations. The [live contracts](04-live-review-contracts.md), [issue intake](04-issue-intake.md), and [investigation commands](04-investigation-commands.md) describe the implemented formats and limitations. Historical issue expectations remain unverified; an infrastructure pass is not an issue-regression pass.

## Operate a local review

Use PowerShell 7, Java 21+, a graphical desktop, and an already accepted EULA file. This workstation's verified JDK/cache arguments are:

```powershell
.\scripts\region-review.ps1 issue7-cave-water-z10 -LiveReview `
  -JavaHome 'C:\SSD-dev\java-jdk\jdk-22.0.1' `
  -GradleUserHome 'C:\Users\Emu\.gradle' -Offline
```

The owning terminal stays running. `-Offline` controls Gradle dependencies only; Minecraft retains normal online/cache tile access. Without `-LiveReview`, the scenario finishes as a normal batch. Each invocation creates a new run/world under `build/visual-tests/`; it never reopens or recreates a retained save.

In a second PowerShell 7 terminal, use the run directory printed by the owner:

```powershell
$run = 'build/visual-tests/<new-run-id>'
Start-Process (Join-Path $run 'report.html')
python scripts/terrain-investigate.py --run $run --case cave --finding-id cave-selection-001
.\scripts\capture-followup.ps1 -RunDirectory $run -Request "$run/reviews/cave-selection-001.request.json"
python scripts/terrain-investigate.py --run $run --case cave --finding-id cave-reviewed-001 --receipt "$run/capture-sessions/cave-selection-001/receipt.json"
.\scripts\finish-review.ps1 -RunDirectory $run
```

Wait for `review-session.json` to say `ready` before submitting. Inspect both the numeric evidence and actual image. Use `--case coast` or `--case monuments` for the other investigations. A missing meaningful camera selection produces no request; it is an evidence gap, not a successful observation. Findings use distinct IDs and refuse replacement. The analyzer hashes immutable `review-baseline` metadata during live review so normal finalization does not invalidate its evidence links.

An analyzer exit code of zero means its evidence was retained. Unverified investigations remain `incomplete`; `--require-conclusion` returns exit 2 for them. An unsuccessful required capture returns nonzero. An accepted receipt is still `incomplete`, `terminal=false`; only its terminal result can establish capture completion.

`finish-review` waits for the safe save, official context closure and final Gradle artifact inventory. It does not kill Minecraft. The final state is `stopped`, and further captures return `unsupported/session-stopped`. Capture/finish command deadlines leave requests and evidence available; they never terminate the owner. Live mode has no overall timeout or automatic finish.

## Select coordinates and retain evidence

Maps use half-open bounds, one pixel per block column, north at the top: pixel `(u,v)` means `(minX+u,minZ+v)`. Check ground, visible height, water top/floor, ice/cover and biome IDs together. Source samples are separate supporting inputs. Geographic selection uses the production projection and recorded zoom; an unknown historical zoom cannot be inferred from HUD coordinates.

The default camera footprint is exactly nine by nine chunks at render distance four. Requests outside the existing halo require an explicit aligned `expansion` rectangle matching that footprint. The limit is eight chunks beyond each original halo side. The owner generates missing FULL chunks in bounded batches, retains its own tickets through save, and records coverage/cache/chunk changes in that capture session. It never retries an existing failed Earth chunk or changes blocks/fluids to expose a view.

Underground requests can use `presentation: {"nightVision": true}`. Receipts confirm the actual client effect. The analyzer prefers measured air views where available and records occlusion or missing water-boundary visibility honestly. Water-bearing-cell adjacency does not by itself establish hydraulic connectivity through waterlogged shapes or unmeasured air passages.

Keep the whole run directory, including:

- `report.html`, `report.initial.html`, `review.html`, and immutable `review-baseline/` metadata/hashes;
- original scenario, resolved player preset/packs, initial maps, lossless columns, cave masks/section, source references and vanilla monument configuration;
- `capture-sessions/<requestId>/` requests, receipts, observation manifests and actual PNGs;
- `reviews/` coordinate-linked findings, numeric evidence, overlays and follow-up requests;
- logs, source/cache fingerprints and the actual save at `runtime/earth-world/`.

The final root manifest/results/report finish normally; initial observations remain immutable. Parent data identity stays attached to the initial snapshot. Additional final cache retention and session provenance distinguish later observations/expansion. Exact consumed-tile requests and generation-time per-column recovery application remain instrumentation limitations. On-disk candidate bytes, hashes, configured recovery rules and separate source samples are retained without claiming more precision.

Normal Gradle `clean` removes `build/`. There is no automatic evidence cleanup. No image baseline or issue expectation is approved automatically.

## Smoke, issues and larger selections

The [selection file](../../fabric/src/gametest/resources/stage4-selection.json) separates smoke, issue, atlas, order and fluid-mode work. Start with `bundled-defaults` or one bounded issue scene. The baseline retained 105,189,872 bytes; the cave-enabled failure-probe run retained about 188 MB and generated its 400 declared chunks in about 55 seconds. Startup, maps, source extraction, captures and review time are additional costs.

```powershell
.\scripts\region-review.ps1 bundled-defaults
.\scripts\region-review.ps1 issue6-ocean-z8 -LiveReview
.\scripts\region-review.ps1 issue7-canada-coast-z8
.\scripts\region-review.ps1 issue7-canada-coast-z10-sequential
.\scripts\region-review.ps1 issue7-canada-coast-z10-reversed
.\scripts\region-review.ps1 issue7-cave-water-z10-aquifers-off
# Explicit larger ocean selection after measuring the small run:
.\scripts\region-review.ps1 issue6-ocean-z8-atlas
```

Supply the same local Java/cache/EULA arguments when needed. The atlas is 512 by 512 scored columns plus halo; it is not the reported 9000 by 5000 footprint. Compare fresh order runs only with matched seed, settings, runtime/source bytes and source references. Changed zooms and aquifer modes are intentionally different inputs; inspect their declared semantics rather than treating them as identical baselines. Snapshot ticks and continuing fluid updates remain explicit comparison limits.

## Failure verification

Disposable infrastructure probes require explicit opt-in:

```powershell
.\scripts\region-review.ps1 bundled-defaults -LiveReview -FailureProbes
.\scripts\test-live-review.ps1 -RunDirectory $run -Disconnect
```

The probes inspect an absent chunk without generating it, obstruct only the owned PNG destination, and finally disconnect the real official client connection. They must produce unsuccessful receipts/nonzero capture commands. Disconnect intentionally fails the parent run. Without `-Disconnect`, finish the review explicitly afterward. Ordinary runs reject probe fields.

`test-review-sharing.ps1 -RunDirectory $run` holds the session file without Windows delete sharing, then verifies retry evidence and continued ticks. Atomic publication retries run on an I/O worker while official Fabric waits advance the game. Permanent failure remains explicit; it cannot become a capture success.

Fast local checks are `:common:test :fabric:test :fabric:remapJar`, `python -m unittest discover -s scripts -p test_terrain_investigate.py`, and `scripts/test-review-commands.ps1`. `scripts/test-review-finalizer.groovy` exercises JVM-exit receipt finalization independently of Minecraft.

## Retained validation and findings

The incoming baseline [20261212-040220-42902400](../../build/visual-tests/20261212-040220-42902400/report.html) passed, with only vanilla sampled biomes, a core-only runtime and all 400 saved declared chunks FULL.

The deliberate failure run [20261212-042000-980008d7](../../build/visual-tests/20261212-042000-980008d7/review.html) contains two successful serialized captures and all three real failure-probe receipts. Its parent is correctly failed; the save and initial observations remain retained. A subsequent capture returned `unsupported/session-stopped`.

The retained [Windows sharing failure](../../build/visual-tests/20261212-043156-51401984/report.html) exposed transient atomic replacement contention. Its two completed captures and all 43 immutable initial artifact hashes survived; it is an infrastructure failure, not a passed run. The publisher now retries on a worker, and command readers permit atomic replacement.

The [Canadian coast inspection](../../build/visual-tests/20261212-043156-51401984/reviews/canada-coast-agent-001.md) explains a measured 17-block accepted-ground step: an ice-covered water floor at Y45 meets grass at Y62, while visible ice/snow are Y62/Y63. The client view does not show an exposed 17-block cliff at that selection. This does not reject the historical report elsewhere. Cave records separately measure actual buried fluids and air, while retaining unknown historical setup, water-path and visibility limits.

The later [Canadian expansion/visibility bundle](../../build/visual-tests/20261212-045339-2f264f6f/review.html) retains a useful night-vision air-chamber view, a coastal view and declared expansion. Expansion requested 58 missing FULL chunks within an 81-chunk footprint, retained 72 tickets outside the original halo, then released all 72 after save. Independent NBT verification found all 400 parent chunks and 72 expansion chunks FULL. All 43 initial hashes match. This parent **also remains failed**: its contexts saved/closed normally, but final root-manifest publication exposed the same Windows sharing problem in the older metadata writer. The final implementation covers Java metadata/reports/cache finalization and the Gradle finalizer, and closes command readers before parsing large JSON. Both original failed bundles and unpublished partial records remain intact.

| Final evidence | Result |
| --- | --- |
| [Successful live ocean review](../../build/visual-tests/20261212-051303-1508b622/report.html) | Parent and launcher passed, no missing artifacts, normal save/close; `finish-review` returned zero and state is `stopped`. All 400 declared saved chunks are FULL. |
| [Coordinate-selected client image and receipt](../../build/visual-tests/20261212-051303-1508b622/review.html) | Pixel `(48,0)` identifies monument start column `(-3360,-2896)`. The validated camera moves inward to `(-3359.5,74,-2863.5)`, yaw -180, pitch about 23.06; the actual 1280×720 image shows the measured monument. |
| [Small ocean census](../../build/visual-tests/20261212-051303-1508b622/reviews/ocean-census-reviewed-001.json) | One unique scored monument at start chunk `(-210,-181)` in 65,536 columns; 60,352 sampled eligible columns. Resolved vanilla placement is spacing 32, separation 5, triangular spread, salt 10387313. No nearest-neighbor sample; finding is `incomplete/insufficient-sample`. |
| [Larger batch census](../../build/visual-tests/20261212-052249-e6e3cb87/report.html) | Normal batch passed at 512×512 columns, 1,296 declared chunks; [finding](../../build/visual-tests/20261212-052249-e6e3cb87/reviews/ocean-atlas-census-001.json) still has one scored monument and 200,432 eligible columns. The same start remains the only sample; no excess-density verdict is justified. |
| Windows reader contention | The successful ocean run held a reader for 1,250 ms: 28 retries, with server tick advancing 2923→2981. It then captured, saved, closed and finalized successfully. |
| Immutable evidence and client PNG | Ocean audit verified 73/73 inventoried files, 43/43 initial hashes, all 2,882 regular PNGs (including cached tiles), and both findings' 9/9 input hashes. Actual saved structure starts match diagnostics. |
| Larger-batch integrity | Atlas audit verified 51/51 inventoried files, all 2,889 regular PNGs, all 262,144 ordered columns, 1,296/1,296 declared saved FULL chunks and all 10 saved structure starts against diagnostics. Its finding's 9/9 input hashes match. |
| Stopped and duplicate requests | Both real commands returned nonzero; stopped requests retain `unsupported/session-stopped`, duplicates retain a separate `failed/duplicate-request` rejection and preserve the original successful receipt/image. |

The small ocean run generated its 400 declared chunks in 47.441 seconds and retained 182,425,850 bytes before later stopped/duplicate extension records. Its total live command duration was 8m24s, including agent review. The larger batch generated 1,296 chunks in 83.792 seconds, completed the command in 3m20s and retained about 175.7 MB. These are measured workloads, not universal performance thresholds. The scored census area grows fourfold while the count stays one; neither footprint supplies a spacing distribution. The reported historical footprint is deliberately not generated.

Final automated checks: **354 common tests and 108 Fabric tests**, no failures/errors, with three existing Windows symlink skips; **24 Python tests**, **14 PowerShell command checks**, **12 JVM-exit finalizer checks**, and **4 Gradle publication checks**. The Java and Groovy publication tests include actual Windows reader locks. Production remap passed and production Fabric JARs exclude testing classes, the testing mixins and squaremap. Checks are retained in `build/visual-test-config/stage4-final-checks.log`; the independent `stage4-audit-*.json` / `stage4-audit-summary-*.json` records distinguish evidence integrity from run success.

No terrain behavior was changed. Missing original seed/profile/zoom/source identity and unverified hydraulic/scene expectations remain explicit intake gaps. Coastline and cave-water records remain separate, with generated blocks, source references, actual client context, and unverified candidate-regression records. Matched order/zoom/fluid-mode selections are provided for further controlled discovery; they are not silently treated as passing historical reproductions.
