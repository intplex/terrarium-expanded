# 06 · Water and coastline maps

**Status** — Implemented. Requires [03](03-java-preview.md) and shares the raster, mapped-water policy and depth palette with [05](05-relief-maps.md). Read the [handoff index](README.md), [contract](contract.md) and [operator guide](../visualtest/water-maps.md). Windows automated and bounded coastal acceptance passed; Linux runtime acceptance remains pending. [Plan 08](08-regional-previews.md) now supplies regional production/rendering and resume.

Current output policy defaults to compact map metadata (`--map-details none`).
Full per-sample JSON, inline HTML inspectors or both are opt-in with `json`,
`html` or `all`. `--uncertainty-overlay off` omits the aligned uncertainty image;
recorded support counts and warnings remain available. The
`mapped-water-model-types-v2` base palette shows production model colours, with
pending coverage and unresolved model values transparent. The top-level report's
**Show source uncertainty** control starts unchecked; detailed water inspectors
show the optional overlay initially. This display policy does not certify support
for uncertain model values. The historical verification below records the
earlier detailed-output defaults and palette; its evidence is preserved.

## Outcome

Answer three different questions at one location. Does the generator classify it as ocean? Where is the mapped water surface? How far below that surface is the bed? A coastline repair can change the first answer while leaving similar heights. Keep each answer inspectable.

## Output

| Layer | Numeric basis | Human interpretation |
| --- | --- | --- |
| `coastline.png` | Accepted `oceanMask` | Sharp ocean versus non-ocean boundary, including shallow edge cases |
| `water.png` | Eligible ocean band and `waterBodyKind` | Dry, ocean, LAKE, RIVER and unresolved samples |
| `water-height.png` | `mappedWaterSurfaceY` | Water head in block Y with a fixed scale for plateaus and steps |
| `bathymetry.png` | Eligible ocean surface minus `effectiveSolidTopY` | Depth in blocks from pale shallows to deep blue |

## Implementation

1. Consume the shared mapped-water policy from [02](02-shared-terrain-sampling.md). The ocean candidate needs an accepted ocean mask and bed below `seaLevel - 1`. Apply the actual inland eligibility check, keep the inland head separate, then use the common combined candidate. Record invalid or out-of-build-range heads. Never infer coast from zero elevation, a biome or a PNG color.
2. Use the [production water kinds](../../common/src/main/java/com/github/intplex/earth/terrain/WaterBodyKind.java). Explain that RIVER includes unresolved or oversized water bodies. Interior eligibility alone cannot create a water band. Report any overlapping masks, suppressed heads and disabled or incomplete water support separately when those facts are recorded. Avoid asserting a specific recovery action from a dry column alone.
3. Outline boundaries only between observed neighbouring samples. Use cross-tile neighbours. Do not draw coast around missing tiles or the map frame. Retain the underlying categorical mask for direct queries. With coarse spacing, label an edge as lying between the two samples. Only a native-resolution follow-up can resolve finer channels.
4. Register all four layers with the offline renderer. Use distinct hues and labelled swatches for types, numeric ramps for depth and head, and a visible uncertainty overlay. Preserve raw mask alignment. Report sample counts by type, applicable head and depth ranges, missing support and the count of ocean-classified samples without an eligible water band. Actual fluids belong to [18](18-water-placement.md).

## Acceptance

```console
python scripts/visualtest/cli.py render documentation/visualtest/evidence/preview-a --layers coastline,water,water-height,bathymetry --output documentation/visualtest/evidence/water-a
```

Check a sea level of 63 and beds at 62 and 61. Only the second yields a one-block ocean band. Repeat at a non-default sea level. Include an OSM-corrected channel, a dry inland depression, a suppressed perched band, a lake, unknown seasonal data and a seam. Check exact counts and legends against numeric fields. A missing source cannot silently turn coastline into land. Include one bounded coastal inspection and compare with a [diagnostic source sample](../../fabric/src/gametest/java/com/github/intplex/visualtest/TerrainInvestigationEvidence.java) at the same coordinate.

## Implementation verification — 2026-12-19

The [shared water arithmetic](../../scripts/visualtest/lib/relief.py),
[renderer](../../scripts/visualtest/lib/water_renderer.py),
[static report](../../scripts/visualtest/lib/water_report.py) and
[layer registry](../../scripts/visualtest/lib/preview_layers.py) implement all
four layers. Base numeric planes remain unchanged. Independent ocean depth,
combined head, raw classifications, decision status and source-support flags
are inspectable with exact legends/counts and aligned uncertainty overlays.

Verification on Windows, Oracle JDK 22.0.1 and Python 3.12.3:

- `python scripts/visualtest/cli.py check --group python`: **327 tests passed**
  in **26.283 s**. The eight [water-renderer tests](../../scripts/visualtest/tests/test_water_renderer.py)
  and [shared-policy fixtures](../../scripts/visualtest/tests/test_relief.py)
  cover ocean thresholds, non-default/negative sea levels, an accepted-mask
  corrected-channel case versus an identical-bed dry depression, NONE with
  interior eligibility but no band, LAKE/RIVER, unknown seasonal pixels,
  disabled/missing support, overlapping/out-of-range candidates, seam/frame/gap
  boundaries, exact PNGs/legends/counts and generated JavaScript escaping.
  Consumer fixtures do not attribute a recovery action from dry output.
- Focused `:common:test`: **22 tests passed** in **40 s**, zero failures/skips:
  eight `MappedWaterPolicyTest`, ten `PreviewPlanesTest`, four
  `PreviewWorkerTest`. The run used `--offline --no-problems-report` and the
  existing [workspace temporary-directory init script](../visualtest/evidence/java-preview-20261219/workspace-test-temp.gradle).
- `python scripts/visualtest/cli.py check --group gradle --offline`: **89
  checks passed** in **14 s**: 36 compatibility, four publication, 35 finalizer
  and 14 server-finalizer checks. Current `status` reported the supported/enabled
  1.21.11 profile. Ruff check and formatting passed for all 40 Python files.

The bounded coastal pilot used seed `7123456`, zoom 10, sea level 63, build Y
`[-64,320)`, mountain cap 256 and enabled inland water. It retained **69,632
samples**, one **256×272** tile at spacing 1. Reproduce with new output paths:

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --block-bounds -4032 -28384 -3776 -28112 --layers coastline,water,water-height,bathymetry --output documentation/visualtest/evidence/water-maps-20261219/coastal-preview-final --offline
python scripts/visualtest/cli.py render documentation/visualtest/evidence/water-maps-20261219/coastal-preview-final --layers coastline,water,water-height,bathymetry --output documentation/visualtest/evidence/water-maps-20261219/coastal-offline-final
```

Preview took **42.234 s**, including **22.077 s** in the worker; offline render
took **6.000 s**. Retained bytes before the index: **72,580,931**. There are
**43,455 ocean-classified samples**, including **16 without an eligible ocean
band**; **43,439 eligible ocean bands**, **1,801 RIVER bands**, and **45,240
combined water bands**. Heads span **62–64**, ocean depth **1–15 blocks** and
coast transitions **1,088 neighbouring pairs**. All numeric heights and required
water inputs are present. All **23,954 uncertain samples** have unknown
source-water pixels, while their containing tiles are available; no required
water input is incomplete. No stored head is rejected or outside build range.

| Type | Supported display samples | Underlying model samples |
| --- | --- | --- |
| Dry | 532 | 24,392 |
| Ocean | 43,345 | 43,439 |
| LAKE | 0 | 0 |
| RIVER | 1,801 | 1,801 |
| Unresolved | 23,954 | 0 |

Native PNG inspection shows a coastline, bay, ocean shelves, inland bands and
visible uncertainty. The fixed full-build head scale leaves the narrow head
range visually similar, as intended. At `(-3845,-28384)` a non-ocean RIVER band
and its ocean neighbour `(-3844,-28384)` both have bed 61/head 62, illustrating
why classification, head and ocean depth remain separate. This pilot has no
LAKE or proven suppression decision; fixtures cover those consumer states.

The [retained-data recheck](../visualtest/evidence/water-maps-20261219/verify_water.py)
passed: four base PNGs, four uncertainty PNGs, four numeric JSONs and four layer
HTML pages match preview versus offline exactly. Independent arithmetic from
verified planes matches candidates, eligibility, ocean depth, coast edges,
counts, ranges and head scale. No world/save/region files were created, and no
Minecraft process was launched for this feature's acceptance.

The existing closed diagnostic `20261219-211441-3ba918ff` passed results and
launcher checks with normal closure. Its retained source-reference policy v11
matches **256 coordinates × seven fields = 1,792 comparisons**, with **zero
mismatches**: terrain/bed Y, ocean/interior masks, water kind and inland/combined
heads. Seed, dimension limits, recorded profile options and resolved-preset
SHA-256 also match. For example, `(-3920,-28128)` has ocean bed 47/head 62.
That reference was sampled at tick 136 in an earlier run; different clocks and
geographic input identities preclude strict source-byte, original-generation or
placed-fluid parity claims.

Final report scripts passed a Node 24.21.0 DOM stub check: **12 selected sample
clicks**, uncertainty toggles, all **1,088 coast SVG segments** and the edge
toggle. Browser layout inspection remained blocked by an existing Chrome
profile in use. The initial generated-script newline failure and its first
pilot are retained; newline escaping is corrected with a regression check and
the final pilot rerun. See [final DOM evidence](../visualtest/evidence/water-maps-20261219/report-dom-final.json),
[initial failure](../visualtest/evidence/water-maps-20261219/report-dom-initial-failure.json),
[automated checks](../visualtest/evidence/water-maps-20261219/automated-checks.json)
and the hash-pinned [verification record](../visualtest/evidence/water-maps-20261219/verification.json).
Open the [final coastal report](../visualtest/evidence/water-maps-20261219/coastal-offline-final/report.html).
Linux runtime acceptance remains pending on this Windows host. Regional
production/resume and placed-fluid observations remain plans 08 and 18.
