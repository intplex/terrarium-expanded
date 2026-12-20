# 09 · Local map viewer

**Status** — Implemented for verified single-tile and regional previews, with
the [operator guide](../visualtest/map-viewer.md) and verification record below.
Requires [05](05-relief-maps.md), and discovers rendered layers dynamically.
Strict comparison products and bounded agent-query commands remain dependent on
plans 10 and 11. Read the [handoff index](README.md) and [contract](contract.md).

## Outcome

A person opening `report.html` can find a suspicious shoreline, inspect a coordinate, switch to the terrain and biome views without losing their place, and copy a reproducible query. Work on a disconnected computer with no game running.

## Proposed layout

```text
Gibraltar  /  Earth zoom 10  /  1 block per sample  /  98% covered
┌──────────────┬─────────────────────────────────┬─────────────────────┐
│ Layers       │ N ↑                             │ Selected sample     │
│ Topography   │                                 │ X / Z and lon / lat │
│ Coastline    │        Map with crosshair       │ Terrain Y, bed Y    │
│ Water        │                                 │ Water, depth, biome │
│ Biomes       │                                 │ Source support      │
│ Coverage     │ Scale in blocks                 │ Copy query          │
└──────────────┴─────────────────────────────────┴─────────────────────┘
Legend for active layer  ·  Missing and pending coverage  ·  Evidence
```

The example coverage is illustrative. Populate all values from verified receipts.

## Implementation

1. Extend the offline `render` operation. Reuse the local asset approach in [survey reports](../../scripts/visualtest/lib/survey_report.py). Produce a static overview, per-layer legends, keyboard-accessible layer selector, synchronized pan and zoom, reset, click-to-pin and numeric X/Z navigation. Keep north up, use nearest-neighbour display for masks and preserve the map centre when switching layers. Bound zoom and virtualize large tile sets.
2. Support direct opening from disk. Package viewer logic locally with bounded per-tile data files that work under `file://` restrictions. For example, generate local script data containing only validated numeric arrays and safely encoded dictionaries loaded on demand. Avoid external CDNs and unrestricted local file reads. Escape all labels, links and embedded strings. Include plain links to native images, JSON and legends without JavaScript.
3. Convert the cursor through the active transform to a global cell. Show cursor and actual sampled position separately for coarse spacing. Display geographic coordinates, block coordinates, elevation, bed, mapped water type, head, depth, biome ID, quality and source evidence when present. Show missing or inapplicable values explicitly. Distinguish mapped water from measured blocks.
4. Add a linked second pane with a shared crosshair and optional swipe comparison when [10](10-before-after.md) provides compatible products. Keep the same numeric scales between panes. Refuse misleading synchronized overlays for incompatible grids. Copy coordinates and a bounded command from [11](11-agent-analysis.md) when available. Never launch a game from report interaction.

## Acceptance

Open a one-tile and a partially resumed report offline from a path containing spaces. Test keyboard navigation, narrow and desktop layouts, no-script fallback, a negative coordinate, a tile boundary, a clipped final cell and an empty region. Pin a known sample, change layers and zoom, and confirm values match the binary reader. Check legends against actual colors and inspect the first and last pixel at high zoom. Missing data must stay visibly different from an ocean. Verify no remote requests and bounded memory during repeated navigation.

## Implementation verification — 2026-12-19

New previews with maps and offline `render` products include a common local
viewer. Regional reports also retain an explicit empty state before any tile
completes. Layer selection, linked panes, pan/zoom and a pinned crosshair share
one verified global grid. The coordinate panel distinguishes cursor and retained
sample positions, exposes validity, mapped-water and source-support values, and
links immutable numeric and batch-scope source evidence. Geographic coordinates
require the verified Earth zoom. No interaction starts a game or producer.

The [exporter](../../scripts/visualtest/lib/map_viewer.py) writes data-only scripts
of at most 128 by 128 samples, tiled raster pyramids of at most 256 by 256 pixels,
and a local manifest. The [browser viewer](../../scripts/visualtest/assets/map-viewer.js)
uses bounded numeric/image caches and preserves masks with nearest-neighbour
display. Static evidence cards use bounded overview images while linking the
native full-resolution PNGs and JSON. The common viewer is independent of
`--map-details`, which continues to select the optional dense standalone
per-layer JSON and inspector pages. Historical numeric bundles remain unchanged.

[Viewer tests](../../scripts/visualtest/tests/test_map_viewer.py) exercise
numeric/validity round trips, clamped coarse coordinates, global ownership,
partial and empty coverage, raster alignment, local paths and safely encoded
labels. Existing [preview integration](../../scripts/visualtest/tests/test_preview_render.py),
[regional rendering](../../scripts/visualtest/tests/test_regional_render.py) and
[map-detail CLI tests](../../scripts/visualtest/tests/test_map_output_cli.py)
cover the surrounding publication and retained-output behavior.

The final full Python check passed **433 tests in 74.543 seconds**, including
17 viewer tests. Ruff, Node syntax validation and diff whitespace checks also
passed. Windows browser acceptance used Playwright 1.62.0 and installed Chrome
`158.0.8127.109`, opening `file://` reports from paths with spaces and using no
special local-file access flags. Current-source pilots passed:

| Case | Valid / planned samples | Layers / numeric chunks | Retained files / bytes | Creation seconds | Browser seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| Retained Gibraltar single scene | 256 / 256 | 4 / 1 | 21 / 132,123 | 0.328 | 3.344 |
| Partial Arctic regional preview | 3,969 / 3,468,564 | 4 / 1 | 440 / 680,700 | 32.031 | 3.750 |
| Synthetic cache/validity fixture | 262,143 / 262,144 | 9 / 16 | 119 / 15,856,725 | 31.969 | 5.016 |
| Empty regional preview | 0 / 4,096 | 0 / 0 | — | — | 2.563 |

Creation clocks are observed outer Python render/fixture times, including final
publication; they are not a controlled performance benchmark. Gibraltar used a
16 × 16 grid, spacing one, Earth zoom 10 and seed `7123456`. The Arctic grid is
1,844 × 1,881 at spacing eight and zoom eight, with one complete tile of 870
planned. The cache fixture is 512 × 512 at spacing one and zoom 10; the empty
grid is 64 × 64. Parent preview index digests stayed unchanged. Offline rendering
launched no Java or Minecraft and created no world.

Each nonempty browser pilot checked a known numeric value, selection persistence
across layers, linked panes, keyboard navigation, nearest-neighbour zoom and
repeated chunk navigation. All four passed desktop, 390-pixel narrow and
no-script views, with no remote requests or JavaScript errors. After repeatedly
visiting 16 chunks, the cache pilot retained eight numeric chunks and 18 raster
tiles, with no active or queued data scripts. A separate explicit-GC check
compared retained JavaScript heap after 48 and 96 chunk visits: 16,997,872 to
17,057,196 bytes, an increase of 59,324 bytes (0.35%). It retained eight numeric
chunks and 52 raster tiles with no pending scripts. That check took 6.125 seconds.
These observations concern retained application data and JavaScript heap; total
Chromium RSS and peak process memory were not measured.

Evidence is retained under
`documentation/visualtest/evidence/map viewer 20261219/`: `single offline c/`,
`partial offline b/`, `cache offline b/` and `empty offline a/`, with matching
`single-browser-c.json`, `partial-browser-b.json`, `cache-browser-b.json` and
`empty-browser-a.json` receipts. `heap-check.json` and `check_heap.py` retain the
heap comparison; `python-check-final.log` records the full Python check.
The maintained synthetic CI fixture suite also passed four browser cases:
nine-chunk cache eviction, negative spacing-four coordinates with a physical
tile boundary and clipped final cell, partial coverage and an empty region.
Each nonempty case checked two exact opaque edge pixels at high zoom. Its
reports and latest receipt are `offline CI fixtures b/` and
`offline CI browser c.json` in the same evidence root. The final checks also
verified geographic coordinates, copied coordinate text and explicit missing
terrain values for pending regional coverage.

The [Ubuntu viewer workflow](../../.github/workflows/visualtest-viewer.yml)
defines Python 3.12 exporter tests, Node syntax validation and explicit
[headless Chromium acceptance](../../scripts/visualtest/tests/check_map_viewer_browser.py).
Synthetic fixture mode exercises cache eviction, negative/clipped coordinates
and partial/empty reports without Java or geographic sources. Logs and bounded
fixture evidence are retained for five days on success or failure. The workflow
definition and local Windows checks do not establish a passing Linux CI run.

Cross-bundle swipe comparison and generated bounded `inspect` commands are
pending their producers in plans 10 and 11. Browser cache bounds do not reduce
Python raster-rendering memory, which still scales with the selected regional
grid. Disconnected Linux browser acceptance remains pending; portable Python
and local assets alone do not establish that environment's runtime acceptance.
