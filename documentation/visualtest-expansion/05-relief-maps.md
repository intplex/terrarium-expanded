# 05 · Shaded relief and elevation

**Status** — Proposed. Requires [03](03-java-preview.md). Read the [handoff index](README.md) and [contract](contract.md). All inputs come from stored numeric fields.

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
