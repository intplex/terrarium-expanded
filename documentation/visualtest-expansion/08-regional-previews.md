# 08 · Resumable regional previews

**Status** — Implemented with automated checks and verified Windows runtime
acceptance; Linux runtime acceptance remains pending. See the [operator guide](../visualtest/regional-previews.md) and
verification below. Requires [03](03-java-preview.md). Read the [handoff index](README.md), [contract](contract.md) and [regional survey guide](../visualtest/surveys.md).

## Outcome

Run a large geographic preview in bounded batches. Reuse one JVM and shared production caches per batch. Show the projected workload and gaps before spending hours on a region. Large output dimensions and large generation footprints are separate concerns.

## Workflow

```console
python scripts/visualtest/cli.py preview --preset canadian-arctic --zoom 8 --blocks-per-pixel 8 --layers topography,water,biomes --plan-only --output documentation/visualtest/evidence/arctic-preview
python scripts/visualtest/cli.py preview --resume documentation/visualtest/evidence/arctic-preview --max-tiles 1
```

The first command only plans. Measure the pilot before choosing another budget. The same interface accepts `--bounds WEST SOUTH EAST NORTH` or `--block-bounds X0 Z0 X1 Z1`. The geographic preset specifies an area. The Earth scenario specifies generation settings.

```mermaid
flowchart TD
    P[Immutable plan] --> L[Lock and verify existing receipts]
    L --> B[Select up to N pending tiles]
    B --> J[One JVM per profile and batch]
    J --> T[Process and verify one tile]
    T -->|Verified| I[Publish index and coverage]
    T -->|Failed| F[Preserve attempt and return failure]
    I -->|More in budget| T
    I -->|Batch complete| R[Release lock and report gaps]
    R -->|Resume| L
```

## Implementation

1. Reuse projection, preset extents, immutable hashing and template validation from [survey planning](../../scripts/visualtest/lib/survey_plan.py). Keep a separate preview plan kind. Choose exactly one area selector or inherit the scenario region. Default to the survey's vanilla server-earth template for area-only requests. Inherit zoom from the scenario unless explicitly selected. Restrict zoom edits to editable templates. Record any override. Preserve one effective preset across all tiles, including spawn. Never manufacture a world per tile.
2. Plan a single global grid. Use 512-block tile edges by default, multiples of 16 within the [survey limits](../visualtest/surveys.md). Assign each retained sample to exactly one owner. Clip boundary tiles. Do not create tasks with zero selected samples. Preserve per-tile global row and column ranges. Keep coverage gaps explicit. Use the existing 4,096-tile planning and 16,777,216-pixel overview limits initially. Explain how to change resolution or split a job when exceeded.
3. Show projected columns, retained sample count, touched 16×16 snapshots, tile count, memory estimate and encoded-size estimate with assumptions. Planning must not download geographic tiles. An oversized request without an explicit batch budget must not launch the entire region. Default to at most one tile on execution. Check strictly positive `--max-tiles` and bounded `--workers`.
4. Group adjacent work for cache locality. Reuse the JVM, limit in-flight snapshots and write planes incrementally. Respect production I/O limits and timeouts. Snapshot construction still reads a neighbourhood even at coarse spacing. Do not skip production refinement to accelerate a map. Stitch verified numeric grids with a one-sample border for shaded relief. Never count border reads twice.
5. Follow [survey execution](../../scripts/visualtest/lib/survey_run.py) for exclusive ownership and attempt retention. Resume only matching settings, production code, sampling semantics, resources and compatible source identity. Reject mixed input versions when detected. Skip verified receipts. Preserve failed or interrupted attempts, retry under fresh IDs with explicit retry options, and reject concurrent writers. Keep earlier complete tiles after an interrupted JVM. Publish partial overviews with visible holes and machine-readable coverage.

## Acceptance

- Compare a single scene against the same scene split into four tiles. Test negative coordinates, unaligned edges, spacing larger than a tile, varying worker counts, reversed order and resumed execution. Compare decoded grids and completed image seams.
- Simulate termination between payload and receipt publication, a stale owner, concurrent resume, a corrupt plane and a changed profile. No completed tile may be silently overwritten.
- Plan the Arctic example. Reconcile the requested and aligned bounds with the existing survey's documented 1,846 × 1,882 overview, explaining any edge differences. Execute one pilot. Record startup and steady work separately, elapsed time, peak heap, cache hits, downloaded bytes, snapshot counts and retained size. Compare cold and warm caches and a matched small Squaremap case if available. Do not extrapolate speed solely from pixel count.

## Implementation verification — 2026-12-19

Implemented offline regional plans, one globally anchored grid, clipped nonempty
owners, bounded one-JVM batches, exclusive locks and immutable attempts. Resume
verifies completed receipts before selecting pending work. Effective profiles,
runtime resources, production code and overlapping consumed-source byte identities
must remain compatible. Failed and interrupted attempts require explicit retry;
verified orphan receipts can be recovered without resampling. Partial reports
retain holes and redraw seam derivatives from verified neighbouring samples.

Verification used Fabric/Minecraft 1.21.11, Java 22 and Python 3.12.3 on Windows.
All 389 Python tests passed in 102.9 seconds; 712 Java tests across 84 suites
passed. Ruff checks passed. The focused regional command and full Python check
are:

```console
python -m unittest discover -s scripts/visualtest/tests -p "test_regional_*.py" -v
python scripts/visualtest/cli.py check --group python
```

- [Planner/execution tests](../../scripts/visualtest/tests/test_regional_preview.py)
  cover negative unaligned bounds, every supported spacing including spacing larger
  than a tile, unique global ownership, Arctic projection, immutable resume,
  incomplete payloads, orphan receipts, failed retries, stale/live owners, corrupt
  planes, profile/source drift and code changes before publication.
- [CLI tests](../../scripts/visualtest/tests/test_regional_cli.py) establish offline
  planning without Java, the vanilla server-earth area template, inherited zoom,
  a default one-tile execution budget and rejection of invalid or mutating options.
- [Regional reader/renderer tests](../../scripts/visualtest/tests/test_regional_render.py)
  compare completed PNG seams against one scene and reversed tile order, retain
  partial holes, repair seam neighbours on resume and reject mixed or corrupt
  regional receipts.
- Java fixtures in [PreviewPlanesTest](../../common/src/test/java/com/github/intplex/visualtest/PreviewPlanesTest.java)
  compare decoded planes for split/reversed scenes and varying worker counts;
  [PreviewBatchWorkerTest](../../common/src/test/java/com/github/intplex/visualtest/PreviewBatchWorkerTest.java)
  exercises shared profile/cache use, retained earlier receipts and exclusive
  runtime ownership.

At zoom eight and spacing eight, the Arctic requested rectangle produces a
1,844 × 1,881 grid. The survey's outward chunk-aligned rectangle produces
1,846 × 1,882. The [operator guide](../visualtest/regional-previews.md) records both
coordinate rectangles; this edge difference is deliberate.

The first Windows Arctic pilot is retained under
`documentation/visualtest/evidence/regional-preview-20261219/arctic/`. The plan
contains 870 tiles, 221,868,615 projected columns and 3,468,564 retained samples.
One tile completed 3,969/3,969 model samples over 1,024 snapshots; all 3,969 samples
were degraded because water inputs were incomplete. The model values are not a
claim of supported water classification. Surface biome IDs were all
`minecraft:deep_frozen_ocean`.

This cold pilot used a prior tool revision; its archived code identity and receipts
remain unchanged. Worker time was 23.898 seconds: 20.183 seconds startup and
3.713 seconds steady work. The original pre-render controller measurement was
38.828 seconds; it did not include the overview render. Summed heap-pool peaks
were 528,167,696 bytes. The generation inventory observed nine memory-origin keys,
zero disk-origin keys and 13 network-origin keys with 825,941 observed encoded
version bytes. These are source observations, not request counts or wire totals.
Retained bytes grew from 1,617,241 before rendering to 1,704,546,124 with the
three full-grid partial layer inspectors. This storage cost motivated the new
owned-current-overview retention policy; the prior plan/evidence was not edited.

Final-revision runtime evidence is retained alongside that cold pilot:

| Case | Retained samples | Snapshots | Startup / steady seconds | Controller seconds | Retained bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Warm Arctic crop | 3,969 | 1,024 | 24.839 / 3.864 | 47.687 | 2,793,357 |
| Gibraltar single tile | 256 | 64 | 19.556 / 1.261 | 36.047 | 760,838 |
| Gibraltar four tiles, two resumed batches | 256 | 64 | 49.209 / 5.063 summed | 109.891 summed | 1,664,613 |

The warm crop decoded all 16 planes identically to the same 3,969 cold-pilot
coordinates. Its source observations were 13 disk-origin keys and zero network
keys. Both Arctic cases retain 3,969 degraded samples. Gibraltar used seed
`7123456`, zoom 10, spacing eight and bounds X `[-3968,-3840)`,
Z `[-28320,-28192)`. A single tile with one worker matched four 64-block tiles
executed as two batches, using two workers then four and reversing the second
batch's pending order. All decoded fields and the completed topography, water and
biome PNGs matched exactly. The Gibraltar cases retain 59 degraded samples.

The first split batch overlapped Python tests; these timings are observations,
not a controlled speed benchmark. The earlier headless Squaremap case took
318.54 seconds and matches seed, preset settings and scored bounds, but exact
code/source identity is unknown and it generates actual blocks and a halo. Its
time is context only. The comparison script also confirmed no `level.dat` or
region files were created by these previews. Exact index references and hashes,
settings, measurements and limitations are retained in
`documentation/visualtest/evidence/regional-preview-20261219/verification.json`;
`verify_pilots.py` rechecks the comparisons without launching a producer. The
local `verification.md` records commands and preserved failures.

Initial `warm-crop` and `small-squaremap` attempts exposed a Windows long-path
verification failure after Java had written complete receipts. Those attempts
were preserved. A Python filesystem adapter now handles the extended paths; its
fixture exceeds 400 characters, and the final `*-verified` cases passed without
altering the earlier receipts.

Linux runtime acceptance remains pending. Batch instrumentation distinguishes startup
from steady work, records snapshot acquisitions and reports the sum of JVM
heap-pool peaks. Exact production snapshot cache-hit counters and wire download
totals are unavailable; consumed-source key origins and observed version bytes
must not be substituted for those counters. Regional `--source-provenance` is
explicitly unsupported, preserving the existing single-scene replay rather than
resetting its plan-wide cap per tile.

### Compact map follow-up — 2026-12-19

Public `preview` and offline `render` now default to `--map-details none`:
PNG maps, compact bounds/grid/legend/coverage JSON and a small report. Full
per-sample derived JSON and HTML inspectors are optional with `json`, `html` or
`all`. Lossless verified numeric planes and original source evidence stay in the
producer bundle. New regional plans freeze these rendering options; older plans
without the options retain their previous detailed behavior.

Water base PNGs use model colours, with supported classifications counted
separately. Unobserved pixels stay transparent. Generated uncertainty overlays
mark observed samples only; the top-level report starts with model colours and
an unchecked **Show source uncertainty** control plus explicit support warnings.
`--uncertainty-overlay off` omits those PNGs entirely. Regional reports fit sampled
coverage and offer **Show entire planned area**, preserving full PNG alignment.

Redrawing the original one-tile Arctic evidence with the three selected layers
produced a 118,455-byte compact product, versus 1,702,913,983 bytes in the original
derived map files: 99.993% smaller. The new map files total 66,568 bytes. Original
evidence was preserved under `regional-preview-20261219`; the new output and
verification live under
`documentation/visualtest/evidence/regional-preview-compact-20261219/`.
Topography and biome PNGs remain byte-identical. Water and its overlay each cover
only the 3,969 observed pixels; all other pixels are transparent. All observed
Arctic water inputs remain degraded, so model colours do not certify geography.

The final follow-up full Python check passed 416 tests in 65.556 seconds, including
compact/detail mode parity, optional overlays, frozen settings and regional display controls.
An isolated headless Chrome check loaded all four aligned PNGs without page
errors and exercised the sampled/planned extent and uncertainty toggles. The
local `verification.json`, `browser-check.json`, `verify_compact.py` and
`check_report.py` retain the measurements and checks. Java sampling was unchanged.
