# 03 · Standalone Java preview

**Status** — Implemented for a single numeric tile. Windows acceptance and automated checks are recorded below; Linux runtime acceptance remains pending. Read the [operator guide](../visualtest/java-preview.md) for shipped behavior. Map renderers and regional resume remain separate plans.

## Outcome

Produce a numeric preview from an actual Earth scenario on a host with no display. Launch one Java worker with the mod and Minecraft libraries on its classpath. No game loop, dedicated server, client, world directory, block sections or region files are needed. Geographic tiles may still come from the network or cache.

Proposed first acceptance command

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --block-bounds -32 -32 32 32 --output documentation/visualtest/evidence/preview-a
```

Here the explicit bounds replace only the scored area. The named scenario supplies settings and seed. Omitting the bounds uses the actual Gibraltar region.

## Implementation

1. Add a non-shipping Java source set and `JavaExec` task using [common's mapped runtime](../../common/build.gradle) and generated resources. Mirror [ServerEarthDatapackTest](../../common/src/test/java/com/github/intplex/earth/ServerEarthDatapackTest.java) with `SharedConstants.tryDetectVersion()` and `Bootstrap.bootStrap()`. Run with headless AWT. Exclude GameTest, Squaremap and client entry points from the launch path. Honour the [compatibility policy](../../scripts/visualtest/gradle/visual-test-support.groovy) and report preview support separately. Disabled builds must still configure.
2. Share the pure preset-resolution portion of [ScenarioDefinition](../../scripts/visualtest/java/com/github/intplex/visualtest/ScenarioDefinition.java) via a test-tool source directory used by both workers. Split map-only evidence validation from preset resolution. Preserve schema validation, exact seed parsing, recursive overrides, relative file resolution, pack precedence and explicit structure settings. Keep the original request, resolved bytes and effective profile distinct. Captures and Minecraft expectations on a template remain unexecuted.
3. Initially support bundled auto resolved to vanilla, vanilla `server-earth` and equivalent validated `presetFile`. Verify the noise settings key, overworld type, dimension height and registry assumptions. Reject unsupported packs, integrations and expected-startup-failure cases with a specific reason. Never silently replace them with defaults. Decode the real overworld `biome_source` using [EarthGenerationProfile.CODEC](../../common/src/main/java/com/github/intplex/earth/terrain/EarthGenerationProfile.java) and decode `biome_integration` separately. Match [the mixin's height cap](../../common/src/main/java/com/github/intplex/mixin/NoiseBasedChunkGeneratorMixin.java) before sampling.
4. Use [TerrainServices.bootstrap](../../common/src/main/java/com/github/intplex/earth/terrain/TerrainServices.java) with a tool-owned data directory and controlled cache. Apply `syncEarthProfile` and verify effective settings. Handle one active profile per JVM because runtime state is static. Group retained samples by snapshot, visit each once and write all base fields together. Always call `shutdown` in a finally block, including on cancellation. Use production data sources, recovery and retry rules. Never synthesize results after an exception.
5. Extend [cli.py](../../scripts/visualtest/cli.py) with `preview`, scenario path or catalogue ID, optional block bounds, spacing, output and the existing build options. Forward paths as arguments. Cap the initial scene at 512 blocks per axis. Reject oversized work with guidance to use [08](08-regional-previews.md) once available. Use one request file and a child result manifest. Propagate exit status and independently verify receipts before publishing `preview.json`.
6. Implement the compact writer and a matching streaming Python reader. Include a small versioned schema, a cross-language fixture, valid counts, height ranges, source completeness, wall time and retained bytes. Keep renderers optional during initial development. Define a shared layer interface taking verified planes and returning images, legends and coverage. The first layer implementation wires up `--layers` and offline `render` through that interface. Later layers register with it.

## Acceptance

- On Windows and headless Linux, exercise the example and a scenario-relative preset containing non-default sea level and water settings. Compare effective values to the scenario resolver. Inspect the task graph and output tree for any client or server invocation, save, `level.dat`, chunk data or Squaremap load.
- Round-trip an asymmetric fixture across Java and Python. Include a negative height, an exact zero, valid dry land, degraded data and clipped bounds. Check a seed above JavaScript's safe integer range.
- Test invalid preset, unsupported integration, disabled version, truncated payload, wrong hash, output collision and failed tile download. Failed output remains inspectable and cannot be mistaken for a complete sample.
- Run common and Fabric tests plus `python scripts/visualtest/cli.py check --group python`. Record the reproducible preview command for [parity checks](19-preview-parity.md). Image appearance is assessed in the renderer plans.

## Implementation verification — 2026-12-19

The single-tile producer is implemented. The [operator guide](../visualtest/java-preview.md)
documents its shipped bundle schema, reader API, supported inputs and limits.

| Component | Implementation |
| --- | --- |
| Isolated source set, JavaExec and support/graph checks | [java-preview.gradle](../../scripts/visualtest/gradle/java-preview.gradle) |
| Shared scenario resolver and effective settings | [ScenarioDefinition](../../scripts/visualtest/java/com/github/intplex/visualtest/ScenarioDefinition.java), [PreviewScenario](../../scripts/visualtest/java/com/github/intplex/visualtest/PreviewScenario.java) |
| Production sampler and compact writer | [PreviewWorker](../../common/src/preview/java/com/github/intplex/visualtest/PreviewWorker.java), [PreviewPlanes](../../common/src/preview/java/com/github/intplex/visualtest/PreviewPlanes.java), [PreviewBundleWriter](../../common/src/preview/java/com/github/intplex/visualtest/PreviewBundleWriter.java) |
| CLI, streaming verification and layer registration | [preview.py](../../scripts/visualtest/lib/preview.py), [preview_bundle.py](../../scripts/visualtest/lib/preview_bundle.py), [preview_layers.py](../../scripts/visualtest/lib/preview_layers.py) |

Automated verification on Windows with Oracle JDK 22.0.1:

- Full `:common:test :fabric:test`: 656 common tests and 172 Fabric tests,
  zero failures, four Fabric skips. The final targeted rerun also passed all
  seven preview common tests and six preset tests after the added failure checks
  and explicit-default receipt change. See [sampling/writer tests](../../common/src/test/java/com/github/intplex/visualtest/PreviewPlanesTest.java),
  [worker failure tests](../../common/src/test/java/com/github/intplex/visualtest/PreviewWorkerTest.java)
  and [preset tests](../../fabric/src/test/java/com/github/intplex/visualtest/PreviewScenarioTest.java).
- `python scripts/visualtest/cli.py check --group python`: 261 tests passed,
  including 20 [preview checks](../../scripts/visualtest/tests/test_preview.py).
  The [shared fixture](../../scripts/visualtest/tests/fixtures/preview-v1/fixture.json)
  is exercised by both languages. Ruff check and format checks passed.
- Disabled support/status and script checks passed. Explicit disabled preview
  `--dry-run` failed as required. The compatibility matrix covers unsupported
  versions, including 1.21.1. Enabled task-graph/classpath checks passed with no
  game launch or Squaremap dependency. Production common/Fabric JAR inspection
  found zero `com/github/intplex/visualtest/` entries.
- This sandbox initially denied `toRealPath` for Windows user-profile temporary
  directories, causing existing Fabric tests to fail. Both suites passed with
  the local [workspace-temp init script](../visualtest/evidence/java-preview-20261219/workspace-test-temp.gradle).
  This is a verification-environment adjustment; production path checks remain enabled.

Reproducible runtime acceptance commands, also suitable as the initial inputs for
plan 19 (choose a new output for each independent run):

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --block-bounds -32 -32 32 32 --output documentation/visualtest/evidence/java-preview-20261219/example-effective --offline
python scripts/visualtest/cli.py preview --scenario documentation/visualtest/evidence/java-preview-20261219/relative-input/scenario.json --blocks-per-pixel 4 --output documentation/visualtest/evidence/java-preview-20261219/relative-effective --offline
```

| Case | Retained samples / snapshots | CLI / worker seconds | Bytes before index |
| --- | --- | --- | --- |
| Example, `[-32,32)` on both axes, spacing 1 | 4,096 / 16 | 39.203 / 24.765 | 586,628 |
| Relative preset, X `[-5,5)`, Z `[-3,4)`, spacing 4 | 6 / 4 | 48.828 / 29.750 | 582,331 |

Both have complete numeric coverage with zero missing/degraded samples and 14
verified planes. The example retains seed `7123456`, zoom 10, sea level 63 and
enabled inland water. Explicit bounds sample the equatorial origin, rather than
the named scenario's Gibraltar region. The relative preset's bytes match exactly;
it retains seed `9007199254740993`, sea level 81, ocean floor 7, disabled inland
water, threshold 4 and disabled infill. Requested mountain 600 resolves to 319,
matching the production dimension cap. Disabled water is reported separately
from complete required inputs. This confirms producer behavior, not geographic
truth or placed-block parity.

The final [verification record](../visualtest/evidence/java-preview-20261219/verification.json)
contains immutable preview IDs, index hashes, effective settings and counts.
Both output trees and the worker's working directory contain no world, `level.dat`,
region/chunk data or saves. Launcher logs are retained alongside that evidence.
The source cache is fresh and isolated, with a 96 MB production memory budget,
four tile threads and zero prefetch radius; JVM heap is capped at 1 GB. Geographic
downloads use production retries/recovery even with Gradle `--offline`.

Linux runtime acceptance remains pending because this verification host is
Windows. No Linux result, image renderer, strict per-column source identity or
Minecraft parity is claimed. Layers and offline `render` become operational when
the first renderer plan ships; unavailable layers currently fail before sampling.
