# Regional Squaremap surveys

Use `survey` to generate overhead images of actual Earth terrain. New plans retain compact maps, with no in-game screenshots or detailed per-column extraction. Successful maps and metadata are verified before each newly owned temporary runtime is released. Planning and reporting are offline.

## Generate a region

Check [compatibility](architecture.md#compatibility-and-checks) and use an existing accepted EULA as described in the [overview](README.md). From the repository root:

```powershell
python scripts/visualtest/cli.py survey plan --bounds -96 80 -93 82 --zoom 8 --blocks-per-pixel 8 --output documentation/visualtest/evidence/coast-map --id coast-map
python scripts/visualtest/cli.py survey run documentation/visualtest/evidence/coast-map --max-tiles 1
python scripts/visualtest/cli.py survey report documentation/visualtest/evidence/coast-map
```

Open `report.html` and `surface-overview.png`. Measure a pilot's duration and compact storage, then repeat `survey run` with a suitable budget to fill the remaining tiles. Completed tiles are skipped. Missing pixels remain transparent; partial images are not full coverage.

For the full broad Arctic rectangle:

```powershell
python scripts/visualtest/cli.py survey plan --preset canadian-arctic --blocks-per-pixel 8 --output documentation/visualtest/evidence/arctic-map --id arctic-map
```

The preset covers longitude -141 to -60, latitude 65 to 84, including neighboring seas and territory. It is not an exact Canadian boundary mask. Full coverage requires hundreds of tiles and actual Minecraft terrain generation. Smaller retained images do not remove generation time.

## Region and image options

| Planning option | Meaning |
| --- | --- |
| `--bounds WEST SOUTH EAST NORTH` | Nonwrapping geographic rectangle in degrees. |
| `--block-bounds MIN_X MIN_Z MAX_X MAX_Z` | Projected bounds; maxima are exclusive. |
| `--preset canadian-arctic` | Broad predefined Arctic rectangle. |
| `--zoom 8` | Earth-generation scale, 8-12. Higher values generate more blocks for the same area. |
| `--blocks-per-pixel 8` | Overview resolution, powers of two from 1 to 64. Native maps remain available. |
| `--tile-blocks 512` | Scored edge, 16-512 in multiples of 16. Smaller tiles repeat more startup/halo work. |
| `--sample-grid COLUMNS ROWS` | Spaced windows with explicit gaps. Omit for contiguous coverage. |
| `--scenario ID-OR-PATH` | Vanilla server-earth template for seed/options; default gibraltar-z10-vanilla. Planning replaces location and zoom. |
| `--structures on` / `off` / `scenario` | Choose structure generation, or keep the template setting (default). Recorded in the immutable tile scenarios. |
| `--evidence diagnostics` | Full block measurements and runtime retention for a focused investigation. |
| `--screenshots` | Initial in-game views; requires diagnostics mode. |
| `--backend auto` / `server` / `client` | Auto uses the dedicated server unless screenshots are requested. Explicit server rejects screenshots. |

Each output pixel samples the source column at its global cell centre, anchored to the survey minimum X/Z. There is no interpolation or invented fill. Native surface PNGs preserve detail. The output cap is 16,777,216 pixels; increase blocks per pixel if needed. At Earth zoom 8, the Arctic overview is 1,846 by 1,882 pixels at 8 blocks per pixel, or 3,692 by 3,764 at 4.

New directories contain immutable plans and hashed scenarios. Planning refuses existing output. Use a new directory to change settings, bounds, evidence mode or resolution. Bundled/presetFile templates are not silently rewritten. Keep referenced datapacks available until execution archives their configuration.

## Storage and resume

`survey run DIRECTORY --max-tiles N` processes at most N pending or resumed tiles sequentially; default one. It matches the announced run ID, exact scenario, seed, bounds and render coverage. It never selects the newest directory or reopens a retained save. Concurrent execution against one survey is refused.

Compact exports keep native surface PNGs, settings/scenario, original outcomes, renderer metadata, hashes and bounded logs. Worlds, per-run caches, raw columns and framebuffer images are omitted. The receipt states those omissions. These maps cannot provide saved-voxel or source-byte replay. Map runs may restore existing shared source snapshots but do not publish new cumulative snapshots. Existing shared caches and Gradle dependencies still occupy disk; measure compact metadata as well as PNG bytes.

Cleanup requires normal save/closure, verified publication and ownership of the new runtime by the current runner. Existing evidence, failed runs and unverifiable publications are preserved. Resume does not silently authorize deletion of an old runtime. Old plans lacking evidenceMode retain their original diagnostic behavior.

New plans and per-attempt records store `requestedBackend` and `resolvedBackend`. Retries keep that producer identity and verify it in launch metadata and the manifest before consuming evidence. Plans without backend fields keep client behavior; resuming them does not rewrite their immutable bytes. Create a new plan to change backend.

For a Linux host without a display, use `survey plan --backend server` and the normal bounded `survey run` workflow. Java 21+, Fabric dependencies, geographic data and an existing accepted EULA are still required. Success requires verified FULL chunks including halo, an opaque scored map, saved Earth settings and normal server shutdown. This backend still writes a temporary Minecraft world.

| Execution option | Meaning |
| --- | --- |
| `--tile ID` | Restrict to these planned IDs; repeatable. |
| `--continue-on-failure` | Collect other tiles while preserving failures and a nonzero outcome. |
| `--retry-failed` | Explicitly retry closed failed tiles; failed generation uses a new world. |
| `--retry-interrupted` | Retry an unfinished attempt from before a verified computer reboot, after confirming its owners are gone. Original files stay intact and an interruption receipt records the evidence. |
| `--keep-worlds` | Keep new map runtimes after compact export for debugging. |
| `--no-export` | Skip publication/cleanup; keep producer bundles under build, subject to Gradle clean. |
| `--geography` | Detailed per-tile analysis, diagnostics plans only. |
| `--source-provenance` | Bounded source replay, diagnostics plans only. |

Build options java-home, gradle-user-home, eula, offline and visual-tests match ordinary runs. Geographic access is independent of Gradle offline mode. Inspect interrupted or still-owned attempts before retrying. Completed tiles are not silently regenerated by changing diagnostic flags.

Retries complete the original tile's recorded geography, source-replay and export requests, even when those flags are omitted from the retry command. Current flags apply to new tiles. To change an existing tile's requested work or structure setting, create a new plan. Normal output retains concise progress, warnings and failures; `--output-level debug` streams full child-command output. Failed commands print the scoped log path.

## Read the evidence

The report links native maps, the regional image, component outcomes and retained metadata. Rendered columns are separate from extracted measurements: map-only runs have no detailed extraction. Failed/pending areas remain explicit. A completed sample grid still has geographic gaps. Report fractions count projected columns, not square kilometres.

The regional overview uses the planned `--blocks-per-pixel` setting; native Squaremap tiles retain one pixel per block column. A 64×64-block scene therefore has an 8×8 overview at the default 8 blocks per pixel, with a 64×64 native tile after a successful render. Use `--blocks-per-pixel 1` when planning a small scene that needs a native-resolution regional image. Hatch marks indicate unobserved coverage. With no verified rendered tiles, the report says no verified terrain map is available and collapses the empty planned footprint; its empty PNG contains only transparent pixels. Inspect the failed tile's component outcomes and attempt log before interpreting any image.

Separate fresh worlds do not certify seamless decoration, equal fluid ages or cross-tile connectivity. Halos do not count twice. Rendering success does not approve geographic terrain correctness.

For a suspicious location, create a smaller plan with the same template/seed/Earth zoom using `--evidence diagnostics`. Add geography only when needed. Request screenshots only if a camera view helps, or launch that diagnostic scenario with `run --live` and use [follow-up capture](worlds.md#request-and-finish-camera-views). Map scenarios omit diagnostic expectations and cannot simply be reused as diagnostic scenarios. Follow-ups generate fresh scenes; compare source identities and clocks before interpreting differences.

Ordinary reports exit zero when written, including partial results. `survey report DIRECTORY --require-complete` exits 2 for pending/missing planned tiles, 3 for failures, and 0 for a complete selected plan. Read geographic coverage separately. Keep separate before/after plans; see [diagnostic analysis](worlds.md#analyze-retained-diagnostics).
