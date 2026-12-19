# 05 · Shaded relief and elevation

**Status** — Implemented. Requires [03](03-java-preview.md). Read the [handoff index](README.md), [contract](contract.md) and [operator guide](../visualtest/relief-maps.md). All inputs come from stored numeric fields. Public production/rendering remains single-tile; reusable seam arithmetic is covered with adjoining-tile fixtures. Linux runtime acceptance remains pending.

## Outcome

Make the default preview useful at a glance. A reviewer should recognize a shoreline, steep valley, mountain ridge and underwater shelf, then inspect numeric Y without decoding a color. Provide separate `height`, `slope` and `hillshade` views to explain the composite.

```mermaid
flowchart LR
    A[Effective solid top Y] --> B[Land elevation ramp]
    A --> C[Finite differences in block units]
    C --> D[Slope in degrees]
    C --> E[Northwest hillshade]
    F[Mapped surface and ocean mask] --> G[Water color by depth]
    B --> H[Topography]
    E --> H
    G --> H
```

## Implementation

1. Use the [shared raster reader and layer interface](03-java-preview.md). Support `preview --layers` and an offline `render PREVIEW --layers ... --output DIR` that reads stored data without contacting tile providers. Share or extract the arithmetic in [WorldDiagnostics.hillshade](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java). Preserve older diagnostic output. Supply reusable rendering primitives for [water maps](06-water-maps.md).
2. Use `effectiveSolidTopY` for displayed ground, including submerged beds. Keep `terrainY` accessible for the pre-bed value. Write a grayscale `height.png` with an explicit block-Y scale. Choose fixed, versioned breakpoints tied to the profile and build range, never per-tile extrema. Include the exact elevation stops and interpolation in the legend. Handle negative Y and narrow configured ranges.
3. Compute east and south derivatives using actual sample distances. Use opposite neighbours inside the region, one-sided derivatives at true outer edges and a one-sample halo across tile seams. Missing neighbours inside the region leave the derivative unavailable. Rebuild affected edges when the neighbouring tile arrives. Mark an axis with only one sample as insufficient. Slope is `degrees(atan(hypot(dx,dz)))`. Use northwest illumination, azimuth 315°, altitude 45°, vertical scale 1. Record conventions. Emit `slope.png` and `hillshade.png`.
4. Render `topography.png` with lowland greens, ochre uplands, brown ridges and pale peaks. Apply bounded shading only to known ground. Use the common mapped-water predicates and a blue depth ramp with a crisp shoreline. A mapped flat water surface should stay flat visually. Reserve transparency for gaps. Where relief is unavailable keep the valid base color and expose shading coverage. Use the same water colors as 06.
5. Produce a north arrow, coordinate range, elevation legend, sampling interval, scale in blocks and missing-data key outside the raw image. Preserve pixel alignment for overlays. Ship topography as the default preview layer and a small static report until [09](09-map-viewer.md) is available.

## Acceptance

```console
python scripts/visualtest/cli.py render documentation/visualtest/evidence/preview-a --layers topography,height,hillshade,slope --output documentation/visualtest/evidence/relief-a
```

Test a flat plane, a 45° ramp, opposing slopes, a plateau, a clipped last cell and an internal hole. Compare pixel values for one tile and four adjoining tiles at spacing 1 and 8. Confirm identical gradients on an affine surface. Test that changing the palette cannot change any numeric field. Inspect a bounded coastal render at thumbnail and native scale. Record coordinates of a shelf, shoreline and ridge and match them to stored values.

## Implementation verification — 2026-12-19

The [operator guide](../visualtest/relief-maps.md) documents the shipped
commands, fixed profile/build-range scales, exact interpolation, water
eligibility, coverage and report format. Topography is the default for preview
and offline render; `preview --layers none` retains the numeric-only mode.
All five installed layers include the optional surface biome source map.

| Component | Implementation and checks |
| --- | --- |
| Grid assembly, clipped-distance derivatives, missing data and palettes | [relief.py](../../scripts/visualtest/lib/relief.py), [synthetic acceptance tests](../../scripts/visualtest/tests/test_relief.py) |
| Layer registration, PNGs, coverage and coordinate-linked values | [relief_renderer.py](../../scripts/visualtest/lib/relief_renderer.py), [preview_layers.py](../../scripts/visualtest/lib/preview_layers.py) |
| Offline static pages and annotation-free PNG primitives | [relief_report.py](../../scripts/visualtest/lib/relief_report.py), [raster_png.py](../../scripts/visualtest/lib/raster_png.py) |
| Preserved diagnostic illumination and shared golden values | [ReliefMath](../../scripts/visualtest/java/com/github/intplex/visualtest/ReliefMath.java), [Java tests](../../common/src/test/java/com/github/intplex/visualtest/ReliefMathTest.java), [fixture](../../scripts/visualtest/tests/fixtures/relief-math-v1.json) |
| Java accepts relief without requesting biome production | [PreviewWorker tests](../../common/src/test/java/com/github/intplex/visualtest/PreviewWorkerTest.java) |

Verification on Windows with Oracle JDK 22.0.1 and Python 3.12:

- `python scripts/visualtest/cli.py check --group python`: **314 tests passed**,
  including 21 relief acceptance tests. They cover flat and affine planes,
  45°/opposing slopes, a plateau, negative/clipped coordinates, internal holes,
  insufficient axes, missing tiles and rebuilt neighbours. Actual PNG bytes for
  all four layers match one tile versus four adjoining tiles at spacing 1 and 8.
  Palette changes preserve numeric fields; eligible flat water has depth colour
  without ground hillshade. Offline CLI checks preserve parent hashes and never
  call a producer. Ruff check and formatting passed for all visualtest Python.
- `:common:test :fabric:test :fabric:compileGametestJava
  :fabric:compileServerVisualTestJava`: **681 common and 172 Fabric tests**, zero
  failures/errors, four Fabric skips. Both observer source sets compile with the
  shared arithmetic. The run used the existing
  [workspace temporary-directory init script](../visualtest/evidence/java-preview-20261219/workspace-test-temp.gradle),
  `--offline --no-problems-report` and JDK 22. It completed in 1m 25s.
- `python scripts/visualtest/cli.py check --group gradle --offline`: 36
  compatibility, four publication, 35 finalizer and 14 server-finalizer checks
  passed. Current `status` reported the exact supported/enabled 1.21.11 profile.

The bounded coastal pilot used the existing Gibraltar scenario, seed `7123456`,
zoom 10, sea level 63, build Y `[-64,320)`, effective mountain cap 256 and enabled
inland water. It retained 65,536 samples in one 256×256 tile, spacing 1, bounds
X `[-4032,-3776)`, Z `[-28384,-28128)`. Reproducible commands (use new outputs):

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --block-bounds -4032 -28384 -3776 -28128 --layers topography,height,hillshade,slope --output documentation/visualtest/evidence/relief-maps-20261219/coastal-preview --offline
python scripts/visualtest/cli.py render documentation/visualtest/evidence/relief-maps-20261219/coastal-preview --layers topography,height,hillshade,slope --output documentation/visualtest/evidence/relief-maps-20261219/coastal-offline
```

Preview took **40.937 s**, including **22.174 s** in the Java worker; offline
render took **3.531 s**. Retained bytes before the preview index: 31,132,377.
All ground and relief samples are available: 24,392 land-coloured and 41,144
water-coloured samples, zero suppressed candidates. All four offline PNGs are
byte-identical to their preview counterparts; every derived ground/pre-bed Y
matches its verified stored plane. The output contains no world, `level.dat`,
region files or saves. No Minecraft client/server or screenshot was launched.

Native 256×256 and 64×64 thumbnail inspection shows a distinct coastline, bay,
land relief and submerged shelf. Coordinate observations match stored numbers:

| Feature | X, Z | Stored effective Y / mapped head | Observation |
| --- | --- | --- | --- |
| Shelf | -3777, -28287 | 52 / 62 | Depth 10 blocks; slope 0° |
| Shoreline land | -3847, -28380 | 62 / inapplicable | Non-ocean, dry |
| Adjacent shoreline water | -3846, -28380 | 61 / 62 | Ocean mask accepted; depth 1 |
| Ridge candidate | -4022, -28217 | 78 / inapplicable | Retained local maximum; slope 35.264° |

The numeric model has **23,954 degraded-source samples** despite complete
retained heights and required water inputs. The source-support qualification
remains in the evidence; the map does not establish geographic truth or placed
blocks. Browser automation could not open the report because its existing Chrome
profile was in use; offline report protocol/escaping checks passed and raw PNGs
were inspected directly. Linux runtime acceptance remains pending on this
Windows host. Public regional scheduling remains plan 08.

The local [verification record](../visualtest/evidence/relief-maps-20261219/verification.json)
pins preview ID/index hash, settings, counts, timings, image equality and the
observed coordinates. The [recheck script](../visualtest/evidence/relief-maps-20261219/verify_relief.py)
reads retained data only. Open the
[coastal report](../visualtest/evidence/relief-maps-20261219/coastal-offline/report.html)
or [thumbnail](../visualtest/evidence/relief-maps-20261219/topography-thumbnail.png).
