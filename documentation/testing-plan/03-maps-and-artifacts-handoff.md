# Stage 3 implementation handoff

Stage 3 extends the existing official Fabric `region-review` GameTest with squaremap, generated-block diagnostics, measured assertions, and an offline review bundle. **Stage 3's exit gate passed on December 11, 2026 (America/Halifax).** Reviewed success, controlled failure and incomplete bundles are linked below. Stage 4's live request protocol and focused issue investigations remain separate.

## Run locally

```powershell
.\scripts\region-review.ps1 bundled-defaults
.\scripts\region-review.ps1 lake-como-z10-vanilla
.\scripts\region-review.ps1 stage3-material-calibration
.\scripts\region-review.ps1 stage3-deliberate-failure
```

The last command selects an Arctic ocean scene and enables the real player cave/aquifer options and deliberately asserts that all accepted ground is at Y=2048. It must fail with category `terrain`, retain its captures/save/maps, and exit nonzero. It is a test of failure reporting, never a terrain baseline. The existing Java/EULA/desktop requirements and launcher arguments from the [Stage 2 handoff](02-world-scenarios-handoff.md) still apply. `-Offline` affects Gradle dependency resolution only. The first squaremap dependency download requires network access.

Each invocation owns `build/visual-tests/<run-id>/`. Open `report.html` directly in a browser. Its images, embedded metadata, legends, and pointer coordinate readout work through `file://`; no webserver or JSON fetch is needed. Copy the entire bundle to preserve all relative links. The actual safe save remains at `runtime/earth-world/`, recorded in the manifest; no old save is reopened or overwritten.

## Implemented behavior

The pinned observation tool is `squaremap-fabric-mc1.21.11-1.3.12.jar`, SHA-256 `3a438ca2f9f5e51490e06bf007d00cc304d3cc574cbd4c9f379b0e70ff48bde3`. Gradle exposes its release-declared nested Fabric libraries explicitly to Loom, hashes them, and adds them only to the scenario GameTest runtime. Production JARs and the original foundation runtime do not acquire squaremap. The enabled module inventory accepts only the exact pinned core/tool versions.

The collector configures the overworld by dimension key, exclusive-to-inclusive rectangular visibility limits, actual build height, vanilla biome colors, and no background rendering/player/spawn overlays. It saves newly generated chunks before squaremap scans disk region files. It observes the current render's future and terminal log, rejects renderer warnings/errors, checks bounded progress, then queues a sentinel on squaremap's actual single-thread image executor. The sentinel and write counters must drain while the GameTest remains active. Only then does it decode every required full-detail 512-pixel tile, reject missing/transparent scored coverage, stitch using floor division/modulus, crop, and hash `images/surface.png`. Full detail is configured zoom 3, rather than assumed zoom 0.

Squaremap 1.3.12 increments `processedChunks` for null north-neighbor sentinels as well as rendered chunks. The collector requires the exact declared chunk total and region total, complete regions, and a narrowly bounded processed count; actual per-column coverage comes from decoded PNG pixels. The failed initial integration exposed this distinction and is retained as infrastructure evidence.

The diagnostic snapshot runs on the server thread while the original FULL-region tickets remain held. Immutable records are encoded on a worker while official waits advance the game. Outputs include visible/accepted-ground heights, fixed-scale hillshade, exposed-water classes/top/floor/depth/interruptions, actual biome IDs and sample Y, unknown-ground mask, vanilla structure starts and eligibility context, four fixed-Y cave/fluid masks and a vertical section. Lossless measurements remain in `data/columns.json.gz`; presentation overlays never replace raw rasters. See [the artifact contracts](03-artifact-contracts.md) for definitions and limitations.

Noon and clear weather are presentation controls. Fluid, random, growth and entity ticks continue; map, snapshot and screenshots record their observation ticks. The existing official pose/download/render/screenshot helpers still produce the fixed Minecraft captures. Terrain assertion failures are deferred until after capture and safe save so review evidence survives.

Saved-profile verification now decodes NBT directly through the production profile codec. This fixes enabled generation options being converted to JSON numeric bytes and rejected as booleans; mixed true/false flags and numeric values of 1 have regression tests. Raw NBT-to-JSON evidence stays unchanged.

Optional scenario expectations now include `surface-water-fraction`, `ground-height-range`, `neighbor-ground-step`, `sampled-biomes`, and `structure-count`. Thresholds belong to the selected scene; there is no universal cliff-height limit. Missing numeric measurements cannot satisfy an assertion by becoming zero. Baseline comparison remains independently `not-requested` when no approved baseline is supplied; no image is automatically accepted or overwritten.

A test-only startup adapter addresses a confirmed race in Fabric client GameTest `4.3.5+bfe9fcf43e`: its client could enter the next phase before the new test thread registered with the shared phaser. The adapter waits up to ten seconds for registration before returning from framework startup, before any test/server work exists. All later phases and tick waits remain Fabric's implementation. Three focused handshake tests cover success without phase advancement, timeout, and a dead thread.

The normal finalizer writes complete metadata/report/inventory and preserves logs. Gradle also writes an offline fallback for launch failures and interrupted game JVMs. Abruptly killing the entire Gradle process can prevent its finalizer from running; the initial loader-dialog run was recovered manually and is explicitly labeled. Loader dialogs are now suppressed using Java's supported AWT headless setting; GLFW still renders Minecraft normally. Keep runs until explicit cleanup; normal Gradle `clean` removes `build/`.

## Validation evidence

Validation used Java 22.0.1 and the existing local Gradle cache. The final automated suite has **80 Fabric tests, 0 failures/errors, 3 existing Windows symlink skips**, and **354 common tests, 0 failures/errors**. Production remap passed; both production Fabric JARs exclude visual-test classes, squaremap and the test mixin configuration.

| Evidence | Result |
| --- | --- |
| Successful complete regional bundle | [20261212-025019-c6e2379b](../../build/visual-tests/20261212-025019-c6e2379b/report.html): `passed`, launcher `success`, nine passed stages, no missing artifacts; genuine bundled Earth profile/seed preserved. |
| Exact negative/boundary map coverage | 256 × 256 interior X `[5904,6160)`, Z `[-224,32)`; four zoom-3 tiles across X=6144 and Z=0. All 65,536 scored RGBA pixels exactly match the decoded tile crops. |
| Live renderer/write completion | Four completed tile regions; 4 submitted / 4 executed image writes; FIFO barrier completed at server tick 1091, before extraction and captures. Render began at tick 1067. The processed chunk count 364 includes the documented sentinel work; declared total is 256. |
| Generated-state evidence | 65,536 lossless columns, zero unknown ground, four vanilla biome IDs, 18,403 selected-water columns, 7,309 canopy columns and one actual mineshaft start. Pixel `(44,0)` is block `(5948,-224)`: acacia leaves Y=90, grass ground Y=85. |
| Independent save/artifact audit | All 44 inventoried file hashes/sizes match, all 18 PNGs decode, four cave masks each have 65,536 valid bytes matching their PNGs, vertical section has 98,304 bytes, all 400 saved declared chunks are FULL. The mineshaft bounds/start and 171 pieces match saved Anvil NBT. |
| Official captures / save | Two actual framebuffers and readiness/pose JSON; safe save at server tick 1221, normal close, independently verified saved seed `7123456` and actual profile/pack order. |
| Offline browser / coordinates | Opened through `file://` in Chrome; no fetched scripts or JSON and no horizontal overflow. Pointer readout maps corners to `(5904,-224)` and `(6159,31)`. Grass, leaves, water, sand and exposed stone occur in actual visible-block records and their squaremap appearance was reviewed. |
| Interrupted game JVM | [20261212-024148-e0dc6841](../../build/visual-tests/20261212-024148-e0dc6841/report.html): confirmed upstream startup race stopped before world creation; nonzero process result, all missing stages/outputs explicit, automatic Gradle fallback report and inventory. Thread dump retained under `logs/startup-thread-dump.txt`. The test-only registration adapter resolves this observed race. |
| Deliberate Arctic terrain failure | [20261212-030524-66586731](../../build/visual-tests/20261212-030524-66586731/report.html): only the impossible height assertion fails; all other stages pass, missing outputs empty, seed and saved cave/aquifer flags verified. All 87 hashes, 50 PNGs and 400 saved FULL chunks verified; exact X=0 stitching. Archive size 1,619,001 bytes <32 MiB. |
| Material renderer calibration | [20261212-031851-29ef3171](../../build/visual-tests/20261212-031851-29ef3171/report.html): passed with normal launch/close and no missing artifacts. Seven actual vanilla swatches reviewed at Y=304, in a separate 16×8 northwest-halo crop. The bounded render is 272×272 / 289 chunks; the scored crop remains 256×256. Four writes drained before both crops. |

The successful run's full Gradle output is retained at `build/visual-test-config/stage3-live-final-defaults.log`. The final validation/failure run output is `build/visual-test-config/stage3-live-final-failure.log`. The [artifact contracts](03-artifact-contracts.md) define the data fields and limitations another agent needs to inspect a copied bundle.

Earlier failures remain retained. `20261212-022750-f13e5995` exposed Loom's nested-mod omission and required manual evidence recovery after terminating its loader dialog. `20261212-023216-1f857c61` exposed squaremap's counter semantics and retained four valid raw tiles without claiming collector completion. `20261212-025608-dfd10b27` generated caves/aquifers, maps and both captures, then exposed the old NBT boolean conversion bug; it remains an infrastructure failure, with its actual partial source archive retained. These runs are not terrain baselines.

The Arctic scene naturally produced only surface water: buried packed ice and powder snow do not establish surface color coverage. Its six actual structure starts were verified. Runtime start bounds can include vanilla expansion or differ vertically from raw saved child-piece unions; the independent Arctic audit records both observations in `build/visual-test-config/stage3-arctic-audit.json`.

The optional calibration is synthetic and explicitly labeled. Its bounds are X `[5888,5904)`, Z `[-240,-232)`, outside the unchanged scored region. Observed renderer RGB samples: grass `#a49d49`, oak leaves `#7e881e`, water `#4c62a1`, ice `#8a8adc`, snow block `#dcdcdc`, sand `#d5c98c`, stone `#606060`. This checks vanilla appearance without claiming a terrain or image baseline.

The final [verification record](../../build/visual-test-config/stage3-verification.json) rechecked **45 / 88 / 47** inventoried files in the normal / controlled-failure / calibration bundles, including final Gradle console logs archived after the initial audit. It decoded **18 / 50 / 19** PNGs, verified all three 65,536-column coordinate sequences, and compared every scored RGBA pixel against its actual full-detail tile. Final compile/test/remap output is [stage3-final-checks.log](../../build/visual-test-config/stage3-final-checks.log). No image baseline is approved and no image regression verdict is claimed.

Stage 4 can extend the active connection after fixed capture and before safe save/close. It receives a live-ready squaremap collector, immutable diagnostic exports, coordinate mapping, offline reports and preserved saves. No request endpoint, session protocol, cross-process save reopening or issue-specific terrain fix has been implemented here.

The [independent calibration audit](../../build/visual-test-config/stage3-calibration-audit.json) also verified all 28 saved swatch voxels, persistent leaves/source water, both exact tile crops, all 400 FULL chunks and both official captures. A late-created launch-status inventory entry initially lacked a policy version; the finalizer and all retained Stage 3 inventories now supply the explicit retained-file default.
