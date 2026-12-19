# 06 · Water and coastline maps

**Status** — Proposed. Requires [03](03-java-preview.md). Read the [handoff index](README.md) and [contract](contract.md). Coordinate with [05](05-relief-maps.md) on the shared renderer and palette.

## Outcome

Answer three different questions at one location. Does the generator classify it as ocean? Where is the mapped water surface? How far below that surface is the bed? A coastline repair can change the first answer while leaving similar heights. Keep each answer inspectable.

## Proposed output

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
