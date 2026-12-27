# Visual testing expansion

These are proposed implementation plans. The [current operator guide](../visualtest/README.md) describes what works today. Commands added by these plans are examples for their acceptance tests. Run commands from the repository root. The target checkout uses Minecraft 1.21.11 on Fabric.

Plan 01 is implemented with automated checks and a successful Windows dedicated-server render/export/resume pilot; its generated-world Linux acceptance remains pending. See its [verification status](01-headless-squaremap.md#implementation-verification--2026-12-19) for the completed checks and environment limits. Plan 02 implements the [shared terrain sampling boundary](../visualtest/shared-terrain-sampling.md); see its [verification status](02-shared-terrain-sampling.md#implementation-verification--2026-12-19). Plan 03 implements the [standalone numeric Java preview](../visualtest/java-preview.md), with Windows acceptance and automated protocol checks; its Linux runtime acceptance remains pending. Plan 04 adds [surface biome IDs, maps and offline rendering](04-surface-biomes.md). Plan 05 implements [height, slope, hillshade and default topography](../visualtest/relief-maps.md), with a static offline report. See its [verification status](05-relief-maps.md#implementation-verification--2026-12-19) for measured acceptance and environment limits. Plan 06 adds [ocean classification, water types, heads and bathymetry](../visualtest/water-maps.md), with observed-neighbour boundaries and visible uncertainty. Plan 13 adds [bounded cave drainage geometry](../visualtest/cave-drainage.md). Plan 14 adds [paired aquifer observations](../visualtest/aquifer-behavior.md). Plan 15 adds [placed vegetation and canopy observations](../visualtest/vegetation.md). Plan 16 adds [actual structure starts and crossing boxes](../visualtest/structures.md). Plan 17 adds [time-separated fluid observations](../visualtest/fluid-updates.md). Plan 18 adds [mapped-versus-placed water observations](../visualtest/water-placement.md). Plan 19 implements [offline exact preview parity](../visualtest/preview-parity.md), with independent placement observations and explicit input-attribution limits.

**Start with a preview to find interesting locations.** Java calls the mod's production methods directly, as the unit tests do. It loads Minecraft classes and registry data without opening a client, running a server or writing a world. Use a dedicated server for actual blocks and Squaremap. Reserve the graphical client for camera work.

Plan 07 now implements [source quality](../visualtest/source-quality.md):
consumed-input inventories, coverage maps and optional bounded production replay.
Its [verification status](07-source-quality.md#implementation-verification--2026-12-19)
records tested environments and remaining limits.

Plan 08 implements [bounded, resumable regional previews](../visualtest/regional-previews.md)
with one global grid, shared Java batches and partial offline maps. Its
[verification status](08-regional-previews.md#implementation-verification--2026-12-19)
records automated checks, verified Windows cold/warm and split/resume comparisons,
and pending Linux runtime acceptance.

Plan 09 adds the [local map viewer](../visualtest/map-viewer.md): offline layer
switching, synchronized navigation, pinned sample values, linked panes and bounded
local data loading. Plan 11 adds copyable offline point-query commands. See its
[verification status](09-map-viewer.md#implementation-verification--2026-12-19)
for tested cases and environment limits.

Plan 10 adds [offline before-and-after comparisons](../visualtest/comparisons.md):
strict input attribution, aligned numeric deltas, directional transitions,
seam-spanning changed regions and local maps. See its
[verification status](10-before-after.md#implementation-verification--2026-12-19)
for automated acceptance and remaining environment limits.

Plan 11 implements [offline agent analysis](../visualtest/agent-analysis.md):
bounded coordinate queries, deterministic ranked leads, parent-pinned paging,
explicit supported checks and retained findings. Its
[verification status](11-agent-analysis.md#implementation-verification--2026-12-20)
records Windows numeric-bundle and browser acceptance. Scientific verification
and parity producers are installed by plans 12–19; their individual acceptance
records retain input-attribution and environment limits. Linux execution remains
pending.

Plan 12 installs the [Minecraft verification runner foundation](../visualtest/minecraft-verification.md):
strict retained inputs, bounded opt-in observer dispatch, a common post-FULL
end-of-tick phase and durable lifecycle outcomes. Plans 13–18 install cave
geometry, paired aquifer observations, vegetation, structures, timed fluids and
water placement. Its
[verification status](12-minecraft-verification.md#implementation-verification--2026-12-20)
separates synthetic lifecycle acceptance from scientific integration and pending
Linux generated-world acceptance.

Plan 14 implements [paired aquifer observations](../visualtest/aquifer-behavior.md)
with a controlled Windows two-world smoke test, exact interval accounting and
automated failure/identity checks. Its
[verification status](14-aquifer-behavior.md#implementation-verification--2026-12-20)
records measured counts, timings, retained evidence and pending Linux execution.

Plan 15 implements [placed vegetation](../visualtest/vegetation.md), with
lossless category observations, ground-relative canopy heights and offline
coordinate lookup. Its
[verification status](15-vegetation.md#implementation-verification--2026-12-26)
records automated checks and a Windows forest pilot; Linux generated-world
acceptance remains pending.

Plan 16 implements [actual structure observations](../visualtest/structures.md),
with a deduplicated start census, independent crossing boxes and same-type halo
neighbors under retained generation settings. Its
[verification status](16-structures.md#implementation-verification--2026-12-26)
records automated checks and a bounded Windows empty-census pilot; Linux
generated-world acceptance remains pending.

Plan 17 implements [timed fluid observations](../visualtest/fluid-updates.md),
with two immutable end-of-tick snapshots, exact elapsed-tick accounting,
per-chunk ticking coverage and offline voxel transitions. Its
[verification status](17-fluid-updates.md#implementation-verification--2026-12-26)
records automated checks and generated-world acceptance limits.

Plan 18 implements [water placement observations](../visualtest/water-placement.md),
joining full-resolution mapped bands with actual water, ice, support and fluid
intervals at one recorded tick. Original preview samples remain a separate join.
Its [verification status](18-water-placement.md#implementation-verification--2026-12-26)
records a Windows inland-water pilot and separates automated checks from
attribution and environment limits. Linux generated-world acceptance remains
pending.

```mermaid
flowchart TD
    A[Scenario and resolved Earth preset] --> B[Shared production terrain code]
    B --> C[Java preview worker]
    C --> D[Numeric tiles and maps]
    D --> E[Offline viewer and analysis]
    D --> F[Before and after comparison]
    E --> G[Selected coordinates]
    F --> G
    B --> H[Fabric dedicated server]
    G -->|Explicit verify flags| H
    H --> I[Squaremap and block evidence]
    I --> J[Match coordinates and compare stages]
    D --> J
    G -->|Explicit screenshots or live review| K[Graphical client]
```

## Choose one feature

The numbers identify documents. The dependency column gives the build order. A reader can develop against fixtures while waiting for a producer. Mark integration pending until it runs against that producer.

| Plan | Deliverable | Depends on |
| --- | --- | --- |
| [01 · Headless Squaremap](01-headless-squaremap.md) | Real maps on Linux with no display, GPU or Xvfb | Existing harness |
| [02 · Shared terrain sampling](02-shared-terrain-sampling.md) | One read-only interface to production surface decisions | Existing common code |
| [03 · Java preview](03-java-preview.md) | One bounded numeric preview with the real preset and services | 02 |
| [04 · Surface biomes](04-surface-biomes.md) | Registered biome IDs and a color key | 03 |
| [05 · Shaded relief](05-relief-maps.md) | Height, slope, hillshade and a readable topographic map | 03 |
| [06 · Water maps](06-water-maps.md) | Coastline, water type, head elevation and bathymetry | 03 |
| [07 · Source quality](07-source-quality.md) | Coverage, recovery decisions and input identity | 03 |
| [08 · Regional previews](08-regional-previews.md) | Bounded, resumable tiling and performance measurements | 03 |
| [09 · Map viewer](09-map-viewer.md) | Local layer switching and coordinate inspection | 05, consumes other available layers |
| [10 · Before and after](10-before-after.md) | Aligned numeric deltas, transition maps and changed regions | 03, 07 for strict input matching |
| [11 · Agent analysis](11-agent-analysis.md) | Machine queries, ranked locations and explicit checks | 03, other readers as their formats ship |
| [12 · Minecraft verification](12-minecraft-verification.md) | Installed runner foundation for selected preview bounds; scientific probes pending | 01, 03 |
| [13 · Cave drainage](13-cave-drainage.md) | Observed openings and bounded path evidence | 12 |
| [14 · Aquifer behavior](14-aquifer-behavior.md) | Controlled comparison of two fresh worlds | 12 |
| [15 · Vegetation](15-vegetation.md) | Placed cover and canopy observations | 12 |
| [16 · Structures](16-structures.md) | Actual deduplicated structure starts | 12 |
| [17 · Fluid updates](17-fluid-updates.md) | Time-separated fluid observations | 12 |
| [18 · Water placement](18-water-placement.md) | Mapped water compared with placed blocks | 12 |
| [19 · Preview parity](19-preview-parity.md) | Repeatable check against existing production reference samples | 03, 07 for strict matching |

**Recommended first milestone.** Implement 02 and 03 alongside 01. Establish a small reference case with 19 before scaling up. Add readable maps, then regional previews, comparison and analysis. Implement 12 with 18 as its first real consumer. The remaining probes can follow independently. The [shared contract](contract.md) defines names and semantics across plans.

## Handoff instructions

1. Read [AGENTS.md](../../AGENTS.md), the [visual testing overview](../visualtest/README.md), [agent workflow](../visualtest/agent-workflow.md), [compatibility policy](../visualtest/compatibility.md), [script map](../../scripts/visualtest/README.md) and the selected plan. Read [surveys](../visualtest/surveys.md) for regional work. Check the worktree and actual prerequisites. Preserve unrelated changes.
2. Discover current commands with `python scripts/visualtest/cli.py --help`. Check `gradle.properties` and `python scripts/visualtest/cli.py status` before a runtime test. Keep disabled profiles isolated. Never force a version mismatch. Use Java 21+ and Python 3.11+ with the existing build and CLI.
3. Implement the chosen feature and its tests. Keep changes to shared interfaces small and update consumers together. Keep tools, fixtures and test mods out of distributed mod JARs. Preserve existing commands, old evidence readers and plan semantics. Document shipped behavior in the operator guides and CLI help.
4. Run the relevant automated checks and the plan's acceptance cases. Use synthetic fixtures first. Plan one bounded pilot with a fresh ID before expanding. Keep evidence under `documentation/visualtest/evidence/`. Protect saves and prior results. Minecraft launches need an existing accepted EULA. No plan authorizes accepting it, publishing evidence or approving baselines.
5. Return changed paths, commands, settings, counts, timings, evidence paths and failures. Distinguish measured results from pending environments and unsupported input. Report a missing prerequisite explicitly. Finish each plan with a short status update and links to the tests that establish it.

### Example assignment

> Implement only [03 · Java preview](03-java-preview.md) using the handoff index and shared contract. Check that plan 02 is present. Exercise the single-tile acceptance cases and show that the preview creates no world. Report any unsupported settings precisely. Leave the map viewer and server probes for their own plans.
