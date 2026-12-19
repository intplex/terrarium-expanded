# 03 · Standalone Java preview

**Status** — Proposed. Requires [02](02-shared-terrain-sampling.md). Read the [handoff index](README.md) and implement the [bundle contract](contract.md) for one tile first.

## Outcome

Produce a numeric preview from an actual Earth scenario on a host with no display. Launch one Java worker with the mod and Minecraft libraries on its classpath. No game loop, dedicated server, client, world directory, block sections or region files are needed. Geographic tiles may still come from the network or cache.

Proposed first acceptance command

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --block-bounds -32 -32 32 32 --output documentation/visualtest/evidence/preview-a
```

Here the explicit bounds replace only the scored area. The named scenario supplies settings and seed. Omitting the bounds uses the actual Gibraltar region.

## Implementation

1. Add a non-shipping Java source set and `JavaExec` task using [common's mapped runtime](../../common/build.gradle) and generated resources. Mirror [ServerEarthDatapackTest](../../common/src/test/java/com/github/intplex/earth/ServerEarthDatapackTest.java) with `SharedConstants.tryDetectVersion()` and `Bootstrap.bootStrap()`. Run with headless AWT. Exclude GameTest, Squaremap and client entry points from the launch path. Honour the [compatibility policy](../../scripts/visualtest/gradle/visual-test-support.groovy) and report preview support separately. Disabled builds must still configure.
2. Share the pure preset-resolution portion of [ScenarioDefinition](../../fabric/src/gametest/java/com/github/intplex/visualtest/ScenarioDefinition.java) via a test-tool source directory used by both workers. Split map-only evidence validation from preset resolution. Preserve schema validation, exact seed parsing, recursive overrides, relative file resolution, pack precedence and explicit structure settings. Keep the original request, resolved bytes and effective profile distinct. Captures and Minecraft expectations on a template remain unexecuted.
3. Initially support bundled auto resolved to vanilla, vanilla `server-earth` and equivalent validated `presetFile`. Verify the noise settings key, overworld type, dimension height and registry assumptions. Reject unsupported packs, integrations and expected-startup-failure cases with a specific reason. Never silently replace them with defaults. Decode the real overworld `biome_source` using [EarthGenerationProfile.CODEC](../../common/src/main/java/com/github/intplex/earth/terrain/EarthGenerationProfile.java) and decode `biome_integration` separately. Match [the mixin's height cap](../../common/src/main/java/com/github/intplex/mixin/NoiseBasedChunkGeneratorMixin.java) before sampling.
4. Use [TerrainServices.bootstrap](../../common/src/main/java/com/github/intplex/earth/terrain/TerrainServices.java) with a tool-owned data directory and controlled cache. Apply `syncEarthProfile` and verify effective settings. Handle one active profile per JVM because runtime state is static. Group retained samples by snapshot, visit each once and write all base fields together. Always call `shutdown` in a finally block, including on cancellation. Use production data sources, recovery and retry rules. Never synthesize results after an exception.
5. Extend [cli.py](../../scripts/visualtest/cli.py) with `preview`, scenario path or catalogue ID, optional block bounds, spacing, output and the existing build options. Forward paths as arguments. Cap the initial scene at 512 blocks per axis. Reject oversized work with guidance to use [08](08-regional-previews.md) once available. Use one request file and a child result manifest. Propagate exit status and independently verify receipts before publishing `preview.json`.
6. Implement the compact writer and a matching streaming Python reader. Include a small versioned schema, a cross-language fixture, valid counts, height ranges, source completeness, wall time and retained bytes. Keep renderers optional during initial development. Define a shared layer interface taking verified planes and returning images, legends and coverage. The first layer implementation wires up `--layers` and offline `render` through that interface. Later layers register with it.

## Acceptance

- On Windows and headless Linux, exercise the example and a scenario-relative preset containing non-default sea level and water settings. Compare effective values to the scenario resolver. Inspect the task graph and output tree for any client or server invocation, save, `level.dat`, chunk data or Squaremap load.
- Round-trip an asymmetric fixture across Java and Python. Include a negative height, an exact zero, valid dry land, degraded data and clipped bounds. Check a seed above JavaScript's safe integer range.
- Test invalid preset, unsupported integration, disabled version, truncated payload, wrong hash, output collision and failed tile download. Failed output remains inspectable and cannot be mistaken for a complete sample.
- Run common and Fabric tests plus `python scripts/visualtest/cli.py check --group python`. Record the reproducible preview command for [parity checks](19-preview-parity.md). Image appearance is assessed in the renderer plans.
