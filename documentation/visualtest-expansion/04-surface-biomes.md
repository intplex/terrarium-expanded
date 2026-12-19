# 04 · Surface biome map

**Status** — Implemented for the single-tile Java preview, including offline rendering. Windows verification is recorded below; Linux runtime verification remains pending. Read the [operator guide](../visualtest/java-preview.md), [handoff index](README.md) and [contract](contract.md).

## Outcome

Show the biome the Earth surface source selects at each retained location. Provide stable registry IDs for analysis and a readable color key. Label this layer **Surface biome source**. A player can observe a different biome at a particular height or at a blended boundary.

Example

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

## Implementation verification — 2026-12-19

The optional `--layers biomes` component loads real vanilla holders through
`VanillaRegistries.createLookup`, verifies production ecoregion selections and
retains 65 registered biome identities, 847 resolved color mappings and the
mapping/temperature resource digests. Explicit vanilla resolution no longer
queries the mod loader, so it works in standalone Java. Other integration modes
keep their production behavior and remain outside this preview's supported scope.

[PreviewBiomes](../../common/src/preview/java/com/github/intplex/visualtest/PreviewBiomes.java)
calls the production surface-only source and caches successful results per quart
cell. [PreviewPlanes](../../common/src/preview/java/com/github/intplex/visualtest/PreviewPlanes.java)
and [the writer](../../common/src/preview/java/com/github/intplex/visualtest/PreviewBundleWriter.java)
publish a sorted unsigned dictionary plane, validity, counts and explicit surface
policy. The [reader](../../scripts/visualtest/lib/preview_bundle.py) checks those
policies, hashes, lengths, IDs, quart counts, requested layers and component identities.

The [renderer](../../scripts/visualtest/lib/biome_renderer.py) produces north-up
`biomes.png`, labelled swatches with counts/coverage, searchable IDs and a click
inspector showing the retained coordinate and quart origin. Unknown samples stay
transparent. The [shared Java palette](../../scripts/visualtest/java/com/github/intplex/visualtest/BiomePalette.java)
and [Python palette](../../scripts/visualtest/lib/biome_palette.py) preserve the
existing `vanilla-biome-id-sha256-hsv-v1` colors through a shared golden fixture.
`render PREVIEW --output NEW-DIRECTORY` redraws verified retained numbers with
Python only and pins its immutable parent ID/index digest.

Automated verification covers:

- [Production-source tests](../../common/src/test/java/com/github/intplex/visualtest/PreviewBiomesTest.java):
  negative quart boundaries −5, −4, −1, 0, 3 and 4, repeated cells across a seam,
  cold and ordinary rivers using actual vanilla biome temperatures, disabled
  inland water, ocean temperature/depth bands, unmapped colors, source failures
  with coordinates and unregistered holders.
- [Registry/resource tests](../../common/src/test/java/com/github/intplex/visualtest/PreviewBiomeResourcesTest.java):
  actual vanilla registry/catalogue bootstrap, effective profile cap, unsupported
  add-ons, missing/truncated temperature bytes and absence of a saved world.
- [Worker integration](../../common/src/test/java/com/github/intplex/visualtest/PreviewWorkerTest.java):
  a localhost source fixture passes 100/100 comparisons to a separate direct
  production surface source, using two registered biome IDs, 16 quart cells and
  disabled inland water. Required source failure leaves inspectable inputs and
  no complete tile. This establishes direct surface-source agreement separately
  from final generated-chunk agreement.
- [Plane/writer tests](../../common/src/test/java/com/github/intplex/visualtest/PreviewPlanesTest.java),
  [reader tests](../../scripts/visualtest/tests/test_preview_biomes_bundle.py),
  [renderer tests](../../scripts/visualtest/tests/test_biome_renderer.py) and
  [CLI integration](../../scripts/visualtest/tests/test_preview_render.py):
  unsigned encoding, policy rejection, corruption, unknown transparency, palette
  stability, dictionary permutation, render-only preservation and parent mutation.

Runtime pilot on Windows with Oracle JDK 22.0.1, seed `7123456`, zoom 10 and sea
level 63, using production online/cache sources (Gradle dependencies offline):

```console
python scripts/visualtest/cli.py preview --scenario documentation/visualtest/evidence/surface-biomes-20261219/scenario.json --layers biomes --output documentation/visualtest/evidence/surface-biomes-20261219/gibraltar-preview --offline
python scripts/visualtest/cli.py render documentation/visualtest/evidence/surface-biomes-20261219/gibraltar-preview --output documentation/visualtest/evidence/surface-biomes-20261219/gibraltar-render
```

The bounded Gibraltar tile scores X `[-3920,-3904)`, Z `[-28128,-28112)` at one
block per sample: 256/256 valid biome samples, 16 unique quart cells, one terrain
snapshot, zero missing/degraded samples and `minecraft:deep_lukewarm_ocean` at
every sampled location. CLI time was 39.063 seconds, with 458,123 bytes retained
before the index. Render-only PNG and ID data match byte-for-byte. No preview
world, `level.dat` or region files were created. This small ocean fixture measures
implementation behavior; it does not establish regional biome variety or geographic truth.

The separate dedicated-server diagnostic `20261219-211441-3ba918ff` passed its
results and launcher checks, confirmed saved settings and stopped normally.
All 256 aligned final chunk biome IDs match the preview. Observed `sampleY` is
62 and observed quart Y is 15; the preview's ignored surface-only quart Y is 0.
There are no disagreements in this small case. The retained
[aligned sample list](../visualtest/evidence/surface-biomes-20261219/aligned-chunk-samples.json)
contains both heights and every compared ID. This is observed agreement for one
ocean tile, not a strict per-column source-identity certification or proof about
underground and blended boundaries. The closed diagnostic was exported intact to
`documentation/visualtest/evidence/runs/20261219-211441-3ba918ff/`.

The server command was:

```console
python scripts/visualtest/cli.py run documentation/visualtest/evidence/surface-biomes-20261219/scenario.json --backend server --gradle-user-home C:/Users/Emu/.gradle --offline
```

It completed in 2m45s, including build/startup and vanilla's global spawn search;
the explicitly requested footprint was one scored chunk plus eight halo chunks.
The retained bundle has 1,671 files. The first attempt lacked Squaremap in the
default offline dependency cache; the successful attempt used the existing
accepted EULA and existing user cache with its required lock-file access.

Final automated checks: 678 common tests passed; 172 Fabric tests had zero
failures and four skips. `python scripts/visualtest/cli.py check --group python`
passed 291 tests, including 45 preview and five renderer checks. The Gradle group
passed 36 compatibility, four publication, 35 finalizer and 14 server-finalizer
checks. Ruff check/format and whitespace checks passed. Java tests used the
existing workspace-temp init script because this sandbox cannot write the
Windows user-profile temp directory.

Production common/Fabric JARs were rebuilt and inspected: neither contains
`com/github/intplex/visualtest/` classes. Packaging also used a workspace JVM
temp directory. The [verification ledger](../visualtest/evidence/surface-biomes-20261219/verification.json)
retains IDs, hashes, timings, counts, input references and the comparison policy;
the [packaging ledger](../visualtest/evidence/surface-biomes-20261219/packaging-verification.json)
records the inspected artifact hashes.

Local evidence is under `documentation/visualtest/evidence/surface-biomes-20261219/`.
Linux runtime verification remains pending on a suitable host.
