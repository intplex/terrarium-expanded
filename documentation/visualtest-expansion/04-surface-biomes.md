# 04 · Surface biome map

**Status** — Proposed. Requires the [Java preview](03-java-preview.md). Read the [handoff index](README.md) and [contract](contract.md).

## Outcome

Show the biome the Earth surface source selects at each retained location. Provide stable registry IDs for analysis and a readable color key. Label this layer **Surface biome source**. A player can observe a different biome at a particular height or at a blended boundary.

Proposed example

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --layers biomes --output documentation/visualtest/evidence/gibraltar-biomes
```

## Implementation

1. Load real vanilla biome holders using the mapped runtime's registry bootstrap and the supported data resources. Check for required keys, verify integration selection through [EcoregionBiomeMappings](../../common/src/main/java/com/github/intplex/earth/biome/EcoregionBiomeMappings.java), and record resolved mapping and registry identities. The [shared sampling test](../../common/src/test/java/com/github/intplex/earth/terrain/EcoregionBiomeSourceSharedSamplingTest.java) is useful for fixture setup. Its synthetic holders cannot establish registry parity.
2. Reuse [EcoregionBiomeSource](../../common/src/main/java/com/github/intplex/earth/biome/EcoregionBiomeSource.java). The constructor taking a biome lookup, profile and integration mode has no underground delegate. Share its surface branch directly, retaining its cache, ocean depth and temperature selection, ecoregion fallbacks and frozen river overrides. Avoid duplicating lookup rules in Python. Confirm constructing the source leaves the worker on its intended active profile.
3. Query at `floorDiv(x,4)` and `floorDiv(z,4)`, using the production conversion back to a block position. Cache once per quart cell. Keep the surface-only policy explicit. For generated-chunk comparisons retain the separate observed sample Y and quart Y from [WorldDiagnostics](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java). Underground delegation or block-level biome blending is outside this layer.
4. Write `biomeId` with a per-tile dictionary of fully qualified identifiers. Sort IDs deterministically and compare decoded names across tiles. Render `biomes.png` using the existing versioned biome palette function, moved into shared tooling if needed. Include labelled swatches, sample counts, coverage and a searchable ID list. Allow inspecting the underlying ID when colors are similar. Unknown values remain transparent.
5. Load these registries only when the layer is requested or another selected operation requires them. Surface water and elevation still use any production ecoregion hints they normally need. Report a missing resource as a component failure with affected coordinates.

## Acceptance

- Test quart boundaries −5, −4, −1, 0, 3 and 4, repeated cells across a seam, inland water off, frozen and ordinary rivers, ocean temperature bands and an unmapped color. Compare to direct production surface calls.
- Run an actual vanilla registry fixture in addition to synthetic tests. Check unsupported add-on mappings, missing temperature bytes and unregistered holders fail visibly. Verify no game or save was created.
- Use a small closed diagnostic case to count matching surface IDs at aligned coordinates. List disagreements with sampling heights and policy. Keep the direct source check distinct from final chunk agreement. Verify palette IDs survive a render-only pass and different dictionary orderings.
