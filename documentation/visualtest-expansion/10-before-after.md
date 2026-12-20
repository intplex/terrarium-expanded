# 10 · Before-and-after comparisons

**Status** — Implemented for retained single-tile and regional previews, with
automated acceptance. See the [operator guide](../visualtest/comparisons.md) and
[verification status](#implementation-verification--2026-12-19). Builds on
[03](03-java-preview.md) and [07](07-source-quality.md) for controlled input
comparisons. Read the [handoff index](README.md) and [contract](contract.md).

## Outcome

Given two saved previews, locate exactly where an edit changed terrain, coastline, water and biome selection. Explain the direction, magnitude, extent and limitations of each change. Regenerating a world or fetching a newer tile during comparison would invalidate the experiment. Read both bundles offline.

## Workflow

Generate two independent outputs from the same request and frozen inputs, one with each code revision. Record both builds. Do not switch branches, edit settings or regenerate either parent from the comparison command.

```console
python scripts/visualtest/cli.py compare documentation/visualtest/evidence/preview-a documentation/visualtest/evidence/preview-b --allow-change code --output documentation/visualtest/evidence/delta-ab
```

```mermaid
flowchart TD
    A[Before index and tile hashes] --> G{Compatible grids and units?}
    B[After index and tile hashes] --> G
    G -->|No| R[Explain incompatibility]
    G -->|Yes| I[Compare settings, code and source identity]
    I --> M[Join valid samples by coordinate]
    M --> D[Signed deltas and category transitions]
    M --> U[Missing and degraded coverage]
    D --> F[Rank and map connected changes]
    U --> F
```

## Implementation

1. Verify both bundles, resolve dictionary IDs, and report differences in projection, zoom, extents, origin, spacing, sampling semantics, units and field policies. Reject spatially incompatible grids. Different tile partitions on one grid are fine. Compare optional fields only where both exist. Never resize images to make a pair match.
2. Add a preview-specific identity check, borrowing [byte and pack comparison](../../scripts/visualtest/lib/bundle_identity.py). Preserve the existing `analyze --compare-run` controls. Default to equal inputs. Accept repeatable `--allow-change code` or an exact settings path such as `--allow-change preset.terrain_fixes` relative to the resolved biome source. Report both values and every unexpected difference. Check effective settings, seed, pack contents beyond allowed edits, data resources and actual geographic bytes, including OSM regions. Changed code does not implicitly allow changed inputs. Record presentation differences separately.
3. Give the comparison an explicit classification. `controlled` requires matching evidence except declared changes. `descriptive` permits aligned numeric differences with unknown or differing inputs and explains why attribution is unresolved. `incompatible` reports the blocking fields without producing aligned deltas. Provide `--require-controlled` for automation. Different input read sets require frozen-source evidence covering the union before claiming control.
4. Stream row spans in global order. Compare `after - before` for both terrain Y and effective bed Y. Calculate head deltas only where both samples have applicable water. Count new and lost water separately. Produce directional ocean-mask flips, transitions among water kinds, biome ID pairs, unchanged counts and missing/degraded support. Exclude unmatched samples from numeric denominators. Cross-check totals. A recovered missing sample is a coverage change.
5. Write `comparison.json`, lossless delta planes and transition tables, signed PNGs with a symmetric diverging scale around zero, categorical change overlays and a local report. Include input hashes, valid pair counts, change fractions, signed mean, mean absolute change, absolute percentiles, extrema and coordinates. Use four-connected changed samples per field to group regions across tile boundaries. Give each region a stable ID, bounding box, size, peak and representative coordinate. Rank deterministically with a documented tie-break. Expose these to [09](09-map-viewer.md) and [11](11-agent-analysis.md).

For automation, exit 0 after a successful controlled or explicitly labelled descriptive comparison, 1 for invalid input or execution failure, and 2 for incompatible grids or an unmet `--require-controlled` request. Preserve a machine-readable explanation for each mismatch. A successful comparison can contain many terrain changes. [Explicit checks](11-agent-analysis.md) decide whether those changes violate a stated expectation.

## Acceptance

Use a hand-computable fixture with four paired heights changing by −2, 0, +1 and +5 and a fifth sample missing on one side. Expect three changes among four pairs, signed mean +1, mean absolute change 2 and one excluded. Add a dry-to-wet change, a lost ocean sample, a biome dictionary reorder and a region spanning a seam. Reversing inputs reverses signs and transition directions. Changing only the palette yields zero numeric changes.

Test a missing layer, changed source bytes, unverified inputs, zoom mismatch, accidental seed change and an explicit terrain-fix edit. A strict run must reject uncontrolled comparisons. Retain both parents unmodified, including on failure. Validate one known local change with the reviewer by linking the largest component to its original numeric rows.

## Implementation verification — 2026-12-19

The public `compare` command reads saved bundles without Java, Minecraft,
geographic services or parent writes. The
[comparison engine](../../scripts/visualtest/lib/preview_compare.py) verifies
single-scene and complete/partial regional indexes, streams both parents in
global row spans and permits different tile partitions on one compatible grid.
It compares terrain and effective-bed heights, eligible mapped/inland heads,
water presence, directional ocean masks, water kinds, decoded biome IDs,
coverage and source support. Pair and transition totals are cross-checked.

The [preview identity checker](../../scripts/visualtest/lib/preview_identity.py)
separately assesses effective settings, seed, code/runtime, pack/resource bytes
and consumed generation inputs, including OSM records. Exact declared changes
are listed alongside unexpected differences. Unknown evidence remains
descriptive; incompatible grids and unmet strict requests return 2 with JSON
explanations. Changed code permits no implicit input changes. Different input
read sets currently remain descriptive because the producer does not retain
frozen-source evidence covering their union. Existing `analyze --compare-run`
controls are unchanged.

The [product writer](../../scripts/visualtest/lib/comparison_report.py) retains
signed int64 delta planes, transition indexes and validity masks, symmetric
signed PNGs, categorical change overlays, transition tables and a local report
using the bounded map viewer. Four-connected regions cross tile seams and
retain stable field/row-span IDs, sample counts, bounding boxes, peaks and
representatives. Deterministic ranking and nearest-rank percentile conventions
are recorded in each comparison. `regions.json` retains the original global
row spans for auditing against pinned parent receipts.

The eight [CLI integration tests](../../scripts/visualtest/tests/test_preview_compare.py)
passed on Windows in **7.511 seconds**. Their five-sample fixture retains
four paired terrain/effective-bed deltas of **−2, 0, +1 and +5**, plus a fifth
sample missing after the edit: **3/4** changed, signed mean **+1**, mean
absolute change **2**, **1** excluded. Tests verify the exact binary deltas and
mask, paired head delta **+3**, new/lost water, directional ocean loss,
reordered biome dictionaries and zero changes for a palette-only edit.
Reversal changes signs/directions and converts lost coverage to recovered
coverage. A real regional fixture joins four changes across different tile
partitions into one component. Missing biome layers, strict unverified inputs,
zoom incompatibility, corrupt payloads and existing-output refusal are covered;
parent file hashes remain unchanged on success and failure.

For the five-sample fixture, the largest terrain component contains global
row span `[0,2,4]` (columns 2 and 3), sample coordinates **(0,−1)** and **(1,−1)**.
Its original before row is `[10,20,30,40,50]`; its after row is
`[8,20,31,45,999]` with validity `[1,1,1,1,0]`. The peak **+5** occurs at
**(1,−1)**. This is a hand-verified synthetic edit, not a geographic correctness
claim. `build_fixture` in that test module retains both parents and the derived
report for local review or CI.

Focused [identity tests](../../scripts/visualtest/tests/test_preview_identity.py)
and [product tests](../../scripts/visualtest/tests/test_comparison_report.py)
cover attribution and lossless report behavior separately. The installed
comparison viewer inspects delta/transition layers in linked panes; a
cross-parent swipe view and plan 11's machine-query commands are not installed.
Synthetic Windows checks do not establish Linux runtime acceptance or a
reviewer-approved real terrain change. Those acceptance limits remain explicit.

The full Python maintenance check passed **472 tests in 102.781 seconds**.
The 39 new tests comprise eight comparison integration tests, 19 identity tests,
seven product tests and five arithmetic/topology boundary tests. Subsequent
targeted identity, product and integration reruns passed after the final input
guard and collapsible report changes. Ruff, Node syntax and whitespace checks
passed. The [Ubuntu viewer workflow](../../.github/workflows/visualtest-viewer.yml)
now runs all four comparison suites and a retained synthetic comparison's
direct-file Chromium acceptance. That workflow has not been run on Linux here.

A Windows production pilot used two fresh **16 × 16** previews at half-open
bounds **[-3904,-28256,-3888,-28240)**, spacing one, Earth zoom 10 and seed
`7123456`. Only resolved `preset.sea_level` changed, **63 → 70**. Both previews
completed all **256** samples in **38.859** and **39.375 seconds**, respectively;
neither created a world. Each retained 142 samples with degraded source support;
these remain valid model values with explicit limitations. Five consumed source
keys, retained configuration, packs, resources and recorded code bytes matched.
The strict comparison was **controlled**, with only the two requested/effective
sea-level differences. Removing the allowance returned **2** without deltas.

Terrain and effective-bed deltas changed **256/256** pairs, signed mean and mean
absolute change **6.9296875**, with one connected component of **256** samples
and peak **+7** at **(-3904,-28256)**. The original first terrain rows are linked
in the report; all 16 columns differ by +7. Mapped-head deltas had **89** valid
pairs; inland heads had **65**. Water presence, ocean masks, water kinds and
coverage stayed unchanged. Forward/reverse verification retained exact parent
file-hash snapshots, preserved component IDs and reversed signed means.

The final forward product took **0.641 seconds**, retaining **63 files /
280,598 bytes**. Its `file://` Chrome 158 browser acceptance passed in **4.219
seconds**, checking known +7 values, linked panes, layers, two exact high-zoom
edge pixels, bounded caches, desktop/narrow/no-script views and no remote
requests or script errors. The final five-sample CI fixture passed the same
browser checks in **3.532 seconds**. Visual review moved the long region and
source-row evidence into collapsible sections; an intermediate narrow-layout
overflow was caught and corrected before the final passing check.

Local ignored evidence is under `documentation/visualtest/evidence/comparison-10-20261219/`:
`java-before/`, `java-after/`, `java-final-b/report.html`,
`pilot-verification.json`, `java-browser-final-b.json`, `ci comparison fixture/`,
`ci-comparison-browser.json` and `python-check.log`. The pilot receipt records
the exact commands, original rows, hashes, counts and comparison clocks. The
largest real component and its parent planes are ready for reviewer inspection;
no baseline or geographic-correctness approval is implied.
