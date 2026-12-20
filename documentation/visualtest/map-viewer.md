# Offline terrain map viewer

Open `report.html` in a browser to explore retained terrain without Minecraft,
a local web server or an internet connection. The report switches between its
rendered layers while preserving the map centre, zoom and pinned sample. It also
keeps native PNGs, JSON metadata and legends available as plain links.

Create a view from an existing verified single-tile or regional preview:

```console
python scripts/visualtest/cli.py render documentation/visualtest/evidence/preview-a --layers topography,water,biomes,quality --output "documentation/visualtest/evidence/map viewer a"
```

Choose layers whose numeric inputs the preview retained. For example, `biomes`
requires stored `biomeId` planes; rendering never downloads missing inputs or
starts a producer. `--layers all` requires every installed layer's inputs.
The output directory must be new. Keep the whole report directory together when
moving it; copying only `report.html` omits the local viewer assets and data.
New previews with maps also include the viewer. A regional report with no
completed tiles displays its pending coverage without inventing terrain.

## Navigate and inspect

Select a layer, drag to pan and use the zoom controls or wheel to zoom. North
stays up, X increases east and Z increases south. **Reset view** fits observed tile
extents, and **Show entire planned area** includes pending outer tiles. Empty
coverage is shown explicitly rather than filled with terrain or ocean.

Click to pin a sample. Switching layers, moving the map or zooming preserves
that selection. Enter an integer X and Z to navigate directly, including negative
coordinates. Focus the map and use arrow keys to pan, Shift with arrows for
larger steps, `+`/`-` to zoom, Home to reset, Enter or Space to pin the centre,
and Escape to unpin. A linked second pane compares two rendered layers on
the same verified grid, using the shared map position and crosshair.

The selected-sample panel separates the cursor's block coordinate from the
actual sampled coordinate. At spacing above one, a displayed cell represents
one retained observation rather than every block in that cell. The last row or
column can be shorter. For X bounds `[-5,5)` and spacing four, the actual sampled
X coordinates are −3, 1 and 4. Crossing a regional tile boundary does not restart
the sampling grid.

When present, the panel shows terrain Y, effective bed Y, stored and eligible
mapped water heads, mapped depth, surface biome ID, source-support flags and
links to retained evidence. Unobserved and inapplicable values have explicit
labels. Geographic coordinates use the verified Earth zoom and production
projection convention; outside-Earth positions have no geographic coordinate.
Mapped water describes production model decisions, not measured placed fluids.
Source inventories describe a conservative batch, which can include halo and
shared reads; an inventory link does not attribute every source record to the
selected column. Separate replay evidence keeps its original phase and scope.

Copy coordinates to retain a reproducible location. Reports with a verified
numeric parent also offer **Copy inspect command** for PowerShell and POSIX sh.
These commands query the actual retained sample with the offline
[agent analysis command](agent-analysis.md), including from a comparison viewer;
copying never executes a query. The
[before-and-after command](comparisons.md) creates aligned delta and transition
products with this viewer's linked panes and exact numeric inspection. A
cross-parent swipe view is not installed. Report interaction never starts Minecraft.

## Offline assets and limits

The exporter verifies the preview's receipts and numeric planes before generating
local data scripts. These scripts contain at most 128 by 128 samples and encoded
dictionaries; the browser loads a sample chunk when needed rather than decoding
the entire region at startup. Raster pyramid tiles contain at most 256 by 256
pixels and supply the visible map at bounded zoom, with nearest-neighbour
display preserving masks and exact retained pixels at high zoom. Viewer caches
retain at most eight numeric chunks and 64 raster tiles while navigating.
Native aligned PNGs retain the original layer dimensions and palettes.

Viewer assets use relative local paths and no external libraries or services.
Opening the report under `file://`, including from a directory with spaces,
does not require unrestricted local-file access. The exporter escapes labels,
links and embedded strings; it does not turn source labels into executable code.

`--map-details none` remains the compact per-layer format: small JSON metadata
and no standalone layer inspector pages. The common report viewer uses its own
bounded data chunks independently of that option. `json`, `html` and `all` still
request the optional full per-layer arrays or inspectors, which can be large for
regional grids. `--layers none` retains numeric evidence without derived maps.
Existing historical reports remain readable; use a new offline render to add
the current viewer without editing original evidence.

Without JavaScript, the static map overview, native images, coverage summaries
and legends remain available. Numeric planes and immutable receipts stay in the
parent preview. An offline render pins that parent's ID and index digest; retain
the parent alongside the derived view when its evidence links are needed.

Python rendering still uses memory proportional to the selected raster size and
the number of retained samples. Browser tiling does not remove the producer's
regional workload limits. Coarse samples, missing source support and partial
coverage remain limitations even when every displayed sample has a model value.

Implementation and acceptance evidence are tracked in
[plan 09](../visualtest-expansion/09-map-viewer.md).

## Automated browser verification

The [viewer CI workflow](../../.github/workflows/visualtest-viewer.yml) runs on
relevant script and documentation changes. Its Ubuntu job uses Python 3.12 and
checks the viewer's JavaScript syntax with Node, runs the focused Python
exporter/report tests, then executes the opt-in browser checker with pinned
Playwright and headless Chromium. It builds synthetic local reports, including
a path with spaces, so it requires no Java, Minecraft or geographic downloads.
The workflow retains its synthetic reports, logs and acceptance receipts for
five days on success or failure. A workflow definition is not evidence of a
passing Linux run; inspect the job's actual result and receipt.

Run the same browser acceptance locally after installing the development-only
browser dependency:

```console
python -m pip install playwright==1.62.0
python -m playwright install chromium
python scripts/visualtest/tests/check_map_viewer_browser.py --fixture-dir "documentation/visualtest/evidence/viewer browser fixture" --output documentation/visualtest/evidence/viewer-browser-check.json
```

Both paths must be new. Use `--report PATH/report.html` instead of `--fixture-dir`
to check an existing report, or `--browser-executable PATH` to select an existing
Chromium/Chrome binary. A bare Linux runner can install browser system libraries
with `python -m playwright install --with-deps chromium`, as CI does. The checker
opens the packaged report under
`file://`, checks numeric sample values, navigation, cache bounds, responsive and
no-script views, and rejects remote requests or JavaScript errors. Browser
installation is a test dependency download; opening the resulting report itself
requires no network access.
