# 07 · Source quality and recovery evidence

**Status** — Proposed. Requires [03](03-java-preview.md). Read the [handoff index](README.md), [contract](contract.md) and [existing provenance policy](../visualtest/diagnostics.md).

## Outcome

Explain whether a feature came from primary terrain, a recovery decision or an observation with limited source support. Let a later comparison determine whether both runs had the same source bytes. Preserve the distinction between knowing a rule was configured and knowing what it did at a particular sample.

## Implementation

1. Trace [EarthSamplingFacade](../../common/src/main/java/com/github/intplex/earth/terrain/EarthSamplingFacade.java), [OSM coastline recovery](../../common/src/main/java/com/github/intplex/earth/terrain/OsmCoastlineResolver.java), [terrain tiles](../../common/src/main/java/com/github/intplex/earth/terrain/TerrariumTile.java) and [the existing archive](../../fabric/src/gametest/java/com/github/intplex/visualtest/SourceArchive.java). Add a tool-scoped inventory of inputs actually consumed, including terrain, supplemental depths, mask regions, water, ecoregions, temperature and mapping assets. Key by dataset, normalized provider identity, zoom and tile or resource. Hash the bytes decoded, including cache hits. Capture missing outcomes and changed bytes under one key. Keep URLs free of credentials.
2. Account for shared snapshots, halo samples and lake lookups. A conservative batch inventory is acceptable when per-tile attribution is unavailable. Label its scope and prevent unsupported claims of equality. Record code and source hashes separately. Hashes can verify a later copy but cannot reconstruct input bytes. Keep optional frozen fixture bytes in the existing evidence area.
3. Always retain base validity, disabled states and known snapshot degradation. For `--layers quality` render a coverage map with separate categories for valid, degraded, unavailable, outside coverage and pending. Derive a second recovery overlay only where decision evidence exists. Include a legend, observation counts, sample coordinates, dataset IDs and links to exact records. Leave unexamined decisions unclassified.
4. Add optional `preview --source-provenance` for a deterministic bounded replay of at most 4,096 retained points across the plan. Record the chosen grid and parent coordinates in the immutable plan. Use [TerrainSampleProvenance](../../common/src/main/java/com/github/intplex/earth/terrain/TerrainSampleProvenance.java) and production sampling. Factor the trace so the preview receives a distinct `preview-replay` phase. Preserve the original post-generation phase on existing runs. Archive raw and effective metres, sampled Y, seam adjustment, applied OSM or bathymetry reason, fallback pixels and uncertainty where observed. A replay occurs before snapshot-level refinement in the algorithm, even when executed later.
5. Separate any additional replay reads and their timing from the inventory used to generate the preview. Keep tracing allocation and extra reads out of normal gameplay. Never promote a failed replay into a successful claim about original generation.

## Acceptance

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --layers quality --source-provenance --output documentation/visualtest/evidence/quality-a
```

Test cached and cold reads, configured recovery that preserves an input, an OSM shallow channel, an actual replacement, an unknown water pixel, a missing tile and changed bytes at the same URL. Reuse [provenance tests](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainSampleProvenanceTest.java). Turning replay on must leave base values identical on frozen fixtures. Check the global sample cap across resumed batches, correctly labelled legends, and that optional tracing off adds no replay reads. A required input failure keeps the affected tile incomplete.
