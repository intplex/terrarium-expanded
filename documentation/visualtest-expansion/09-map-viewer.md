# 09 · Local map viewer

**Status** — Proposed. Requires [05](05-relief-maps.md). Read the [handoff index](README.md) and [contract](contract.md). Discover other layers dynamically.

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
