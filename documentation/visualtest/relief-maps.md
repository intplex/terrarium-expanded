# Relief maps without Minecraft

`preview` produces a shaded topographic map by default. Its elevations come
from the production terrain sampler; it needs Java and source data, but no
client, server, display, EULA or saved world. `render` redraws an existing
verified preview using Python's standard library alone. It never downloads
source tiles or starts Java.

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --block-bounds -32 -32 32 32 --output documentation/visualtest/evidence/preview-a
python scripts/visualtest/cli.py render documentation/visualtest/evidence/preview-a --layers topography,height,hillshade,slope --output documentation/visualtest/evidence/relief-a
```

Use new output directories for both commands. Explicit bounds in this example
sample the projected world origin; the scenario supplies settings and seed.
Omit the bounds to sample the scenario's actual geographic region. See
[Java preview](java-preview.md) for supported presets, compatibility and the
512-block-per-axis limit.

## Select and inspect layers

| Layer | Numeric basis | Display |
| --- | --- | --- |
| `topography` (default) | Effective solid top, gradients and eligible mapped water | Green lowlands, ochre uplands, brown ridges, pale peaks and blue water depth |
| `height` | `effectiveSolidTopY`, including submerged beds | Fixed grayscale in block Y |
| `slope` | East/south derivatives of effective solid top | Linear grayscale from 0° to 90° |
| `hillshade` | The same derivatives and a northwest light | Grayscale illumination with a dark-gray floor |
| `biomes` | Optional surface-source registry IDs | [Surface biome source](java-preview.md#surface-biome-source) |

`--layers topography,height,hillshade,slope` requests all relief views.
`--layers all` selects all ten installed layers, including [water maps](water-maps.md) and biome sampling in
a new preview. Offline `render --layers all` requires stored biome planes;
it cannot add them to an older numeric preview. `preview --layers none` retains
base numeric planes without maps. Unavailable names fail before sampling.

Open `report.html` for the [offline map viewer](map-viewer.md), exact colour
stops and coverage. Its layer selector preserves the map position and pinned
sample, and its bounded data chunks provide coordinate inspection. New
`preview` and `render` commands use `--map-details none` by default: PNGs and
small per-layer JSON summaries, with no duplicated full per-layer arrays or
standalone coordinate pages. The common viewer is available in every detail mode.
The verified parent numeric planes remain available for machine analysis.

Use `--map-details html` to add each layer's `images/NAME.html` inspector.
Standalone inspectors open locally with no web server or network dependencies.
They show a north arrow, half-open block bounds, sampling interval, scale bar,
colour stops and coverage outside the raw image. Click a pixel to inspect its
actual sample X/Z, effective solid top, pre-bed `terrainY`, derivatives, slope,
illumination, stored mapped head and displayed water depth. `--map-details json`
exports those arrays in JSON without an inspector; `all` writes both full copies.
The `html` mode writes full values only inside the inspector and keeps its JSON
sidecar compact. These choices preserve the same PNG pixels.

Each `images/NAME.png` is north-up and has exactly one pixel per retained
sample. Annotations and the page's missing-data checkerboard are absent from
the PNG, preserving overlay alignment. `images/NAME.json` always retains bounds,
grid, exact legends and coverage counts. Full coordinate and derived-value arrays
are present only with `--map-details json` or `all`. The compact grid's anchor,
spacing and clamped sample rule recover coordinates without retaining repeated
axis lists. Numeric fields in the parent bundle remain unchanged. A derived
`render.json` pins the parent preview ID and index digest.

## Elevation and shading conventions

The height scale starts at effective `min_y`. Its inclusive maximum is
`min(min_y + height - 1, max_mountain_y)`, using the verified effective preset
and production dimension cap. It never uses a tile's observed extrema.
`build-range-grayscale-v1` maps this range linearly to 0..255, rounds halves
up and clamps out-of-scale values. A one-value range is black. Counts expose
ground outside the scale. Negative Y is preserved numerically.

`profile-build-elevation-v1` places a dark green `#315e35` stop at minimum Y.
Starting at sea level, clamped into the scale, the remaining elevation span has
stops at 0%, 18%, 38%, 65%, 82% and 100%, with colours `#75a65b`, `#a6b66b`,
`#c2aa67`, `#8b694b`, `#b3a28a` and `#f1eee5`. Stop Y rounds halves up;
duplicate Y in a narrow range takes the higher elevation colour. Interpolation
is piecewise linear RGB, rounded halves up and clamped at the endpoints.
Every report lists the resulting exact Y stops.

X increases east, Z south. Derivatives divide height differences by the actual
sample-coordinate distance, including a shortened distance to a clipped last
cell. Interior samples require both opposite neighbours; true outer edges use
one-sided differences. Missing interior neighbours leave that derivative
unavailable. An axis containing only one sample is insufficient. Slope is
`degrees(atan(hypot(dx,dz)))`.

Illumination uses azimuth 315°, altitude 45° and vertical scale 1. With east
and south derivatives, the upward normal is `(-dx,1,-dz)` and light direction
is `(-0.5,sqrt(0.5),-0.5)`. Negative dot products clamp to zero. Hillshade PNG
gray is `32 + floor(223 * illumination + 0.5)`, preserving the historical
diagnostic display range. Topography multiplies land RGB by
`0.55 + 0.45 * illumination`, bounded to this range, then rounds halves up.
Palette changes do not affect the heights, derivatives, slope or illumination.

Transparency represents unavailable layer values. Topography keeps a valid
base colour when relief is unavailable. Coverage reports distinguish known
ground, available relief, ground without relief and shaded land. A valid model
height can still have degraded source support; these colours do not certify
geographic accuracy or final placed blocks.

## Water and tile seams

Water colouring uses the retained mapped candidate and production eligibility,
never a biome or an inferred coast colour. Ocean needs an accepted ocean mask
and a bed below `sea_level - 1`. Inland candidates need enabled inland water,
a non-NONE kind and a valid resolved head; an inland band also needs bed and
head in build range with bed below head. Interior classification alone cannot
create a band. Out-of-range or suppressed candidates are counted and remain
unpainted as water.

`mapped-water-depth-v1` interpolates blue RGB stops at depths 0, 4, 16, 64,
256 and 1024 blocks: `#a8d8ea`, `#78b8d9`, `#3a90c1`, `#236a9d`, `#12385e`
and `#0b203a`. Depth is displayed eligible head minus effective bed. These
shared primitives also supply the [water-map layers](water-maps.md). Water receives
depth colour without ground hillshading, so a flat mapped water surface is
visually flat. This observes mapped candidates rather than actual fluids.

The public producer and offline reader accept bounded scenes and
[resumable regional previews](regional-previews.md). The reusable `ReliefRaster.from_tiles` and
`ReliefRenderer.render_tiles` accept aligned adjoining tiles with one global
sample grid and identical effective settings. They use neighbours across seams
and recompute derivatives when coverage changes. Supply the full region bounds
when outer tiles are absent; otherwise the supplied union defines the edge.
Missing tiles stay gaps. Misaligned seams, overlapping tiles and incompatible
spacing/settings fail rather than inventing coverage.

Regional reports initially fit the view to sampled tile bounds and offer
**Show entire planned area**. Raw PNG dimensions stay aligned to the planned
grid. A one-tile pilot contains only that tile's observations. Uncertainty
overlays in separate water views leave unobserved tiles transparent; their
**Show source uncertainty** control toggles the overlay without changing support
counts. `--uncertainty-overlay off` omits those overlay PNGs at generation time.

The [raster arithmetic](../../scripts/visualtest/lib/relief.py),
[renderer](../../scripts/visualtest/lib/relief_renderer.py) and
[static report](../../scripts/visualtest/lib/relief_report.py) are test tools.
[Synthetic acceptance tests](../../scripts/visualtest/tests/test_relief.py)
cover gradients, missing neighbours, clipped bounds, seams and palette
independence. The [shared Java arithmetic](../../scripts/visualtest/java/com/github/intplex/visualtest/ReliefMath.java)
preserves older diagnostics; Java and Python check the same
[golden illumination values](../../scripts/visualtest/tests/fixtures/relief-math-v1.json).
Measured runtime acceptance belongs to the
[plan 05 verification record](../visualtest-expansion/05-relief-maps.md#implementation-verification--2026-12-19).
