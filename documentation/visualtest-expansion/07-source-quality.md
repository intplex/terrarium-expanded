# 07 · Source quality and recovery evidence

**Status** — Implemented for the single-tile Java preview and offline renderer.
See the [operator guide](../visualtest/source-quality.md) and verification below.
Requires [03](03-java-preview.md). Read the [handoff index](README.md), [contract](contract.md) and [existing provenance policy](../visualtest/diagnostics.md).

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

## Implementation verification — 2026-12-19

Implemented for Fabric/Minecraft 1.21.11, Java 22 and Python 3.12.3 on Windows.
Fresh `status` reported supported and enabled. Commands:

```console
python scripts/visualtest/cli.py check --group python
java -classpath gradle/wrapper/gradle-wrapper.jar org.gradle.wrapper.GradleWrapperMain --console=plain --no-problems-report :common:test :fabric:test
python scripts/visualtest/cli.py check --group gradle
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --layers quality --source-provenance --output documentation/visualtest/evidence/quality-07-20261219-a
python scripts/visualtest/cli.py render documentation/visualtest/evidence/quality-07-20261219-a --layers quality --output documentation/visualtest/evidence/quality-07-20261219-render-a
```

All 345 Python tests passed. Common: 706 tests, no failures/skips. Fabric: 172
tests, no failures, four existing skips. Gradle maintenance checks and Ruff
passed. Java tests used `C:/SSD-dev/java-jdk/jdk-22.0.1` and
`JDK_JAVA_OPTIONS=-Djava.io.tmpdir=C:/SSD-dev/github-repos/terrarium-expanded/build/quality-test-tmp`;
the default user temp directory denied sandbox traversal. All production common
JARs were inspected and contained no collector or preview worker classes.

The Gibraltar pilot used seed `7123456`, zoom 10, the vanilla server-earth preset,
inland water enabled and spacing one. Bounds were X `[-4048,-3792)`, Z
`[-28256,-28000)`. It completed 65,536/65,536 model samples across 256 snapshots:
51,520 supported and 14,016 degraded due to unknown water pixels. All 4,096 replay
points completed; 884 observed unknown water pixels. This scene examined no
replacement at those selected points; it does not demonstrate an actual recovery.
Generation and replay inventories contained 11 and nine keys, respectively,
with no missing or changed keys and stable observed batch identities.

CLI wall time was 40.0 seconds, generation inventory phase 22.082 seconds and
replay phase 0.276 seconds. Final retained evidence was 46,981,992 bytes. No
`level.dat` or region files were created. Offline rendering completed and its
coverage PNG was byte-identical to the original. The coverage PNG was visually
inspected. Browser interaction validation was unavailable because the connected
Chrome profile was already in use; static renderer/inspector checks passed.

Tests establish the edge cases beyond this pilot:

- [SourceInputInventoryTest](../../common/src/test/java/com/github/intplex/visualtest/SourceInputInventoryTest.java): cold/disk/memory reads, replay scopes, changed bytes at one URL, rejected cache bytes, cached missing outcomes, disabled allocation and normalized providers.
- [TerrainSampleProvenanceTest](../../common/src/test/java/com/github/intplex/earth/terrain/TerrainSampleProvenanceTest.java), [OsmCoastlineResolverTest](../../common/src/test/java/com/github/intplex/earth/terrain/OsmCoastlineResolverTest.java), [EarthSamplingPixelKnownTest](../../common/src/test/java/com/github/intplex/earth/terrain/EarthSamplingPixelKnownTest.java): preserved/replaced inputs, real shallow-channel decision logic and unknown water pixels.
- [PreviewWorkerTest](../../common/src/test/java/com/github/intplex/visualtest/PreviewWorkerTest.java), [PreviewProvenanceTest](../../common/src/test/java/com/github/intplex/visualtest/PreviewProvenanceTest.java): byte-identical base planes with replay on/off, reproducible runtime configuration, required failure with incomplete tile, distinct phases and bounded selection.
- [Python protocol tests](../../scripts/visualtest/tests/test_source_quality.py), [quality renderer tests](../../scripts/visualtest/tests/test_quality.py): receipt verification, malformed/failed evidence, five coverage categories, exact record links, historic readers and no inferred decisions.

Linux runtime acceptance remains pending. Public regional production/resume is
plan 08; this implementation freezes a single parent selection and verifies its
4,096 cap independently of batch partitioning, without claiming a resumed
regional run. Frozen HTTP fixtures exercise the source/recovery cases; the live
pilot's observations remain separate.
