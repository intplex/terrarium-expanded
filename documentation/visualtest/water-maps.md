# Water maps without Minecraft

Use the four water layers to inspect accepted ocean classification, eligible
mapped water, its surface elevation and ocean depth separately. A coastline
repair may change classification while leaving similar terrain heights. These
maps consume the production sampler's stored numeric decisions; they do not
observe placed fluids, carved support, drainage or later Minecraft updates.

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --block-bounds -4032 -28384 -3776 -28112 --layers coastline,water,water-height,bathymetry --output documentation/visualtest/evidence/preview-water-a
python scripts/visualtest/cli.py render documentation/visualtest/evidence/preview-water-a --layers coastline,water,water-height,bathymetry --output documentation/visualtest/evidence/water-a
```

Both commands require new output directories. `preview` needs Java and the
normal geographic sources/cache; it creates no client, server or saved world.
`render` verifies retained planes and effective settings using Python's standard
library alone, without Java, downloads or Minecraft. Older numeric previews
already contain the base water fields. See [Java preview](java-preview.md) for
supported settings and the current 512-block-per-axis, single-tile limit.

## Select a layer

| Layer | Numeric basis | Interpretation |
| --- | --- | --- |
| `coastline` | Accepted `oceanMask`, independently of band eligibility | Ocean versus non-ocean, with boundaries between observed neighbours |
| `water` | Eligible ocean band, resolved inland head and production `waterBodyKind` | Dry, ocean, LAKE, RIVER or unresolved support |
| `water-height` | Eligible stored `mappedWaterSurfaceY` | Combined mapped water surface in block Y on a fixed build-range scale |
| `bathymetry` | Eligible ocean surface minus `effectiveSolidTopY` | Ocean depth in blocks, using the shared blue depth ramp |

`preview` and `render` still default to `topography`. Add water names to any
supported layer list; `--layers all` includes these four, relief and surface
biomes. Offline `all` requires retained biome planes. `preview --layers none`
retains numeric planes alone. Unsupported layer names fail before sampling.

Open `report.html`, then a layer's `images/NAME.html`. Each page includes labelled
swatches or numeric stops, coverage counts, a north arrow and block scale.
Click a sample to inspect its actual X/Z, ground, ocean classification, inland
kind/head, combined candidate, displayed band/depth and source-support fields.
`images/NAME.json` retains those values, classifications, uncertainty and exact
legends. The PNG has one north-up pixel per retained sample, preserving the
underlying raster alignment. The separate aligned `NAME-uncertainty.png` uses
magenta (`#d946b8`, alpha 160); the report displays it over the base image by
default. Annotations remain outside the PNGs. A derived
`render.json` records the parent preview ID and index digest.

Every water JSON keeps `oceanCandidateY`, `combinedCandidateY`,
`eligibleWaterSurfaceY`, `eligibleOceanSurfaceY` and `oceanDepthBlocks` beside the
stored `inlandWaterY` and `mappedWaterSurfaceY`. Nullable-field validity remains
available under `validity`. `waterDecisionStatus` distinguishes eligible, dry,
unobserved, missing-candidate, inconsistent-candidate, out-of-build-range and
ineligible-band decisions, with counts under `waterDecisionStatusSampleCounts`.
`coastlineEastEdge` and `coastlineSouthEdge` contain
1 for an observed transition, 0 for observed agreement and null at a missing
neighbour or the map frame.

## Mapped water eligibility

The ocean candidate requires an accepted ocean mask and
`effectiveSolidTopY < sea_level - 1`. Its surface is `sea_level - 1`, provided
that head lies inside the build range. At sea level 63, a bed at 62 has no
ocean band; a bed at 61 has a one-block band at 62. The rule follows the
configured sea level and does not use biome identity, zero source elevation or
an image colour to infer coast. Ocean depth remains distinct from the combined
head if an inland candidate overlaps the ocean mask.

Inland water requires enabled support, a non-NONE production kind and a resolved
head. A band additionally requires an in-range head and bed, with bed below
head. The stored combined candidate follows the common maximum of the ocean
and applicable inland candidates. `inlandWaterInterior` is retained source
submersion eligibility; that bit alone cannot create a band. A dry inland
depression therefore remains dry unless production supplies an eligible head.

`WaterBodyKind` codes retain their production meanings: `NONE`, `LAKE` and
`RIVER`. `RIVER` also includes unresolved or oversized inland water bodies; it
does not establish that a geographic feature is a river. An observed dry column
does not identify which correction or suppression produced it. The maps expose
invalid or out-of-range heads, rejected stored candidates, overlapping masks,
disabled water and incomplete support separately where recorded. Per-column
recovery attribution remains part of the source-quality plan.

The `mapped-water-types-v1` palette uses these fixed swatches:

| Display type | Colour |
| --- | --- |
| Dry / no eligible mapped band | `#d9caac` |
| Ocean | `#176ca6` |
| LAKE | `#25a6a1` |
| RIVER | `#6259c8` |
| Unresolved support | `#ce4baf` |

The coastline palette is `accepted-ocean-mask-v1`: accepted non-ocean is
`#e3d7bc` and accepted ocean is `#2477ac`. The page draws dark `#132731` boundary
segments between those sample cells; they do not alter the categorical PNG.

## Coverage, uncertainty and boundaries

Accepted model values and their source support are separate facts. A fallback
can retain valid ground and classification while required source coverage is
degraded. The visible uncertainty overlay and coordinate fields preserve this
qualification; unavailable observations cannot silently become land. Disabled
inland water is reported separately from missing input. Inapplicable head and
depth values remain distinct from missing source support.

`waterType` uses **unresolved** whenever a retained support flag is uncertain.
`modelWaterType` preserves the model's dry/ocean/LAKE/RIVER result alongside it.
Coverage reports both sets of counts so an unknown seasonal pixel cannot hide
behind a dry colour. Coastline, head and depth keep applicable model values
visible beneath the uncertainty overlay. Inspect `uncertaintyFlags` and the
retained validity fields to distinguish incomplete inputs, unknown pixels and
unobserved numeric fields.

Coverage includes `waterTypeSampleCounts`, `modelWaterTypeSampleCounts`, mapped
head/inland-head/ocean-depth ranges, `uncertainSamples` and counts for every
uncertainty flag. It separately reports accepted ocean columns without an
eligible combined band and without an eligible ocean band, ocean/interior and
ocean/inland-kind overlaps, rejected retained heads, out-of-build-range heads,
disabled water and unavailable/incomplete/unknown source support. Counts use
retained samples; `coastlineEdgePairs` counts neighbouring sample pairs.

Coast boundaries connect observed neighbouring samples with opposite accepted
ocean masks. They use cross-tile neighbours in the shared raster, never outline
the map frame and never invent a coast beside a missing tile. At spacing above
one, an edge is located **between the two sampled coordinates**. Unsampled
channels may be narrower than that interval; a native-resolution follow-up is
needed to resolve them. The underlying mask remains available for direct
queries independently of the visible boundary.

Head colours use a fixed scale tied to the verified effective build range,
from `min_y` to `min_y + height - 1`, without stretching to a tile's observed
extrema or using the mountain cap. `build-range-grayscale-v1` maps those
endpoints to black and white, with linear block-Y interpolation and halves
rounded up. Depth uses
`mapped-water-depth-v1`, shared with [topography](relief-maps.md):

| Depth in blocks | Colour |
| --- | --- |
| 0 | `#a8d8ea` |
| 4 | `#78b8d9` |
| 16 | `#3a90c1` |
| 64 | `#236a9d` |
| 256 | `#12385e` |
| 1024 | `#0b203a` |

Depth colours interpolate linearly in RGB between fixed stops, round halves up
and clamp at the endpoints. Numeric depth is retained without colour clamping.
Bathymetry applies only to eligible ocean bands; inland depths remain inspectable
in the combined water data.

The public producer and reader currently handle one bounded tile. Shared
`WaterRenderer.render_tiles` accepts adjoining aligned tiles with identical
effective settings. Supply the full region bounds when absent outer tiles must
remain gaps. Regional scheduling/resume and placed-fluid verification remain
their own expansion plans.

The [renderer acceptance tests](../../scripts/visualtest/tests/test_water_renderer.py)
cover water categories, uncertainty, coastal edges, seams, exact legends and
numeric alignment. The [plan 06 verification record](../visualtest-expansion/06-water-maps.md)
records the bounded coastal inspection and same-coordinate source-diagnostic
comparison, with measured environment limits.
