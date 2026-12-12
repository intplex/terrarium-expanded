# Local issue investigations

The offline analyzer uses Python 3.11+ and the standard library. It reads actual Stage 3/4 generated-block evidence, creates new files under the parent `reviews/` directory, and refuses to replace an existing finding ID. Parent manifests, results and images are preserved. It does not modify terrain or establish an approved terrain/image regression.

```powershell
python scripts/terrain-investigate.py --run build/visual-tests/<run-id> --case monuments --finding-id ocean-census-001
python scripts/terrain-investigate.py --run build/visual-tests/<run-id> --case coast --finding-id canadian-coast-001
python scripts/terrain-investigate.py --run build/visual-tests/<run-id> --case cave --finding-id cave-water-001
```

Each finding has JSON numeric evidence, a Markdown explanation, a north-up SVG map overlay, and, when a meaningful measured coordinate is available, a `*.request.json` payload for the live capture command. Camera poses are absolute; they derive Y from measured ground/water and are clamped so their four-chunk footprint fits the recorded generated halo. The finding retains the selected pixel/block target even when the camera must move inward. A cave target may be obstructed; an image provides context without changing blocks or fluids.

Cave requests use `presentation.nightVision=true` and place the spectator eye at the measured water/air cell center. `selectedTarget.y` is that cell-center height; `position.y` is player feet, 1.62 blocks lower. These are recorded presentation changes, with no block or fluid edits. A waterlogged cell or a camera moved inward to satisfy coverage can still be obstructed, so inspect the actual image and receipt before treating the view as useful evidence.

Supply `--receipt <parent-run>/capture-sessions/<session-id>/receipt.json` under a **new finding ID** to link a successful follow-up. Receipt parent/session identity, terminal success, completed image write, containment and actual image hash are checked. Both requested and actual dimension, pose, orientation and resolution must match the analyzer's current selected view, and requested presentation controls must match; IDs may differ so a new finding can link an earlier matching request. An unrelated view of the same parent is rejected. Inspect the image and numeric evidence before drawing a supported conclusion. A successful screenshot does not automatically resolve an issue.

```powershell
python scripts/terrain-investigate.py --run build/visual-tests/<first-run> --case coast --finding-id coast-order-comparison-001 --compare-run build/visual-tests/<second-run>
```

Comparability requires the same seed, resolved preset, mapping/recovery assets, runtime fingerprints, scored bounds, production source samples and conservative cache path/hash inventory. It reports column differences separately from comparability; snapshot ticks and live fluid updates remain explicit. A changed zoom or fluid mode intentionally changes input settings and cannot pass this strict order comparison. Compare matching geographic features and the declared mode semantics instead. Exact consumed input requests are not instrumented by the cache inventory.

Current findings deliberately report `status=incomplete` with an explicit reason until scene-specific expectations and historical setup are verified. Exit zero means the evidence analysis was retained. Use `--require-conclusion` when a caller needs an unresolved investigation to return nonzero (exit 2); malformed/incomplete inputs or duplicate findings return exit 1. No insufficient/empty sample becomes a passing issue regression.

The [selection file](../../fabric/src/gametest/resources/stage4-selection.json) separates smoke, issue discovery, atlas, order and fluid-mode runs. These are explicit selections, not an automatic large batch. Run one scene, measure runtime and retained bytes, then choose further runs:

```powershell
.\scripts\region-review.ps1 issue6-ocean-z8
.\scripts\region-review.ps1 issue7-canada-coast-z10
.\scripts\region-review.ps1 issue7-cave-water-z10
# Explicit larger selection, after measuring the initial run:
.\scripts\region-review.ps1 issue6-ocean-z8-atlas
```

Monuments are deduplicated by actual `minecraft:monument` start chunk. Only start chunk origins inside half-open scored bounds count in density; halo starts inform nearest-neighbor spacing and may have footprints crossing scored edges. The overlay labels only measured starts. Surface biome tags describe sampled eligible coverage, not the full vanilla radius predicate or an expected density. The live exporter archives resolved placement/structure codecs, resolved biome tags and resource stacks in `configuration/vanilla-monument.json`.

Coast analysis ranks actual ground transitions and selected-water edges, records chunk boundary histograms, floor/top heights, biome IDs and generated-ground differences from separate source references. It imposes no universal cliff threshold. The live exporter writes `data/source-samples.json.gz`: production terrain/effective-solid heights, mapped water surfaces, local permitted fill ceilings, terrain tile identity and configured recovery source zoom. A configured recovery rule does not prove it was applied at each column; applied recovery and bathymetry requests remain explicit provenance limitations.

Cave analysis reconstructs six-face adjacency of **observed water-bearing block cells** from complete fluid intervals and keeps source, flowing, waterlogged and other fluids distinct. It records buried-water intervals, cell adjacency with selected surface water, ceiling exceedance leads, fixed-Y mask counts and snapshot age. This graph does not establish a hydraulic path: waterlogged collision shapes, fluid height/type and propagated water heads remain unmeasured. An edge-touching component is unresolved beyond diagnostic bounds. Air passage connectivity is not fully measured, so a contained wet component does not establish a sealed dry cave. Aquifers can legitimately create water independent of surface-water repair; ceilings describe source-repair limits, honor actual build limits and actual inland-repair enablement, and exceedances are leads until the selected mode and hydraulic expectation are reviewed. The `aquifers-off` scenario changes the real player toggle and does not promise dry surface-connected caves.

Focused checks:

```powershell
python -m unittest discover -s scripts -p test_terrain_investigate.py
.\gradlew.bat :fabric:test --tests '*TerrainInvestigationEvidenceTest'
```
