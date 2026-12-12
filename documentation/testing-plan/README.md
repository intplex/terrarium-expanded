# Terrarium vanilla terrain testing plan

Status: **All four stages are implemented and their exit gates passed.** Stage 1's reviewed run is `20261211-230855-58861da0`; Stage 2 includes the matching repeat pair `20261212-014102-71ece5e8` / `20261212-014429-5583b873`, edited presets and three geographic scenes. Stage 3 includes successful bundles `20261212-025019-c6e2379b` / `20261212-031851-29ef3171` and deliberate terrain failure `20261212-030524-66586731`. Stage 4's successful live loop is `20261212-051303-1508b622`; its larger batch is `20261212-052249-e6e3cb87`. Issue findings remain explicitly unverified or insufficient-sample. Target Minecraft **1.21.11** with **Fabric** and its official client GameTest framework. See the [Stage 1 handoff](01-foundation-handoff.md), [Stage 2 handoff](02-world-scenarios-handoff.md), [Stage 3 handoff](03-maps-and-artifacts-handoff.md), and [Stage 4 operating handoff](04-agent-review-handoff.md) for commands, retained evidence, and validation results.

## Goal and scope

The [December 12 regional investigation](investigations/2026-12-12/README.md) extends discovery to reported-coordinate leads, matched order/zoom/aquifer controls, a tiled monument census and saved-block connectivity audits. Its current-code findings remain distinct from historical reproduction and the stage exit gates above.

Generate actual Terrarium Earth worlds with vanilla Minecraft biomes, blocks, features, and structures, then give developers and AI agents repeatable maps, diagnostic layers, and real Minecraft screenshots of those worlds.

Fabric is the testing platform because its official client GameTest API provides the lifecycle, input, thread coordination, rendering waits, screenshots, and image comparisons needed here. The configured versions are Fabric API `0.141.3+1.21.11`, Fabric Loader `0.18.5`, Architectury API `19.0.1`, and Java 21+.

The generation baseline contains Terrarium Expanded and its required dependencies. No biome, structure-spacing, world-wrapping, or other world-generation add-ons enter the runtime. Use `biome_integration=vanilla` for explicit scenario profiles; the bundled-default case may retain `auto`, which must resolve to vanilla when no optional biome providers are installed. Squaremap is an observation tool added in stage 3, not another terrain generator.

Use the actual `terrarium_expanded:earth` preset and the player-editable server-earth datapack. Online tiles and valid cached tiles are the normal data path. Record the input bytes and settings so code changes can be distinguished from source-data changes. Keep execution and artifacts local. CI and additional-loader visual testing are outside this implementation scope.

## Implement the plans in this order

Each numbered document is a stage. Complete its exit gate and record its handoff before starting the next. A later document can explain a future consumer, but it must not become an unstated prerequisite for an earlier stage.

| Stage | Plan | Prerequisite | Result handed to the next stage |
| --- | --- | --- | --- |
| 1 | [Official Fabric test foundation](01-minecraft-test-framework.md) | Existing project and pinned dependencies | A working official client GameTest task, one genuine vanilla-biome Earth world, verified seed/profile, initial Minecraft PNG, logs, and run identity. |
| 2 | [Vanilla region runner and scenarios](02-world-scenarios.md) | Stage 1 exit gate | A local `region-review` runner, canonical scenario input and minimal manifest, player-setting validation, bounded FULL-chunk generation, fixed captures, and a vanilla scenario catalogue. |
| 3 | [Maps, diagnostics, and reports](03-maps-and-artifacts.md) | Stage 2 exit gate | Verified squaremap output, block-derived diagnostic layers, complete result/artifact contracts, and a readable local report at matched coordinates. |
| 4 | [Agent review and terrain regressions](04-implementation-handoff.md) | Stage 3 exit gate | Live `capture-followup`, coordinate-linked review receipts, controlled investigations for issues #6 and #7, and a final handoff another agent can execute. |

```mermaid
flowchart LR
    A[1. Framework and Earth screenshot] --> B[2. Vanilla region runner and settings]
    B --> C[3. Maps, diagnostic data, and report]
    C --> D[4. Agent follow-up and issues 6 and 7]
```

This sequence also defines contract ownership:

- Stage 1 records the minimum proof that the framework sees the correct actual world.
- Stage 2 owns `scenario.json`, the initial run manifest, region bounds, and the runner's initial result.
- Stage 3 extends that manifest with artifact and extraction metadata, and defines full `results.json`, map layers, and report behavior.
- Stage 4 adds capture-request/session/receipt contracts and issue-investigation records.

Preserve established fields as later stages extend them. The schema version must change if an extension breaks a consumer. Do not implement a later protocol merely to satisfy an earlier stage's smoke test.

## What the completed pipeline does

```mermaid
flowchart TD
    A[Actual Earth preset and vanilla settings] --> B[Official Fabric client GameTest]
    C[Cached tiles or normal online fetches] --> B
    B --> D[Verify profile and generate region plus halo]
    D --> E[Fixed Minecraft captures]
    D --> F[squaremap north-up surface image]
    D --> G[Ground, water, biome, cave, and structure data]
    E --> H[Local report and immutable evidence]
    F --> H
    G --> H
    H --> I[Agent identifies a world coordinate]
    I --> J[Follow-up capture inside the active test]
    J --> H
```

The framework supplies client automation. Project-specific code selects player settings, generates regions, measures Minecraft state, collects map images, and assembles review artifacts. Do not build another camera, input, screenshot, or general remote-control framework.

The same active GameTest can generate and inspect a world. It advances through official tick/wait helpers, and closes normally when review finishes. A stopped session must be reported honestly; arbitrary cross-process save reopening is not assumed to be a public framework feature. All stages preserve player saves and earlier evidence. In particular, the framework's fresh-world builder must only target a new run-owned path.

## Terrain issues in scope

Only these reports drive issue-specific work in this plan:

| Report | Focus | Evidence needed |
| --- | --- | --- |
| [#6: ocean monument density](https://github.com/intplex/terrarium-expanded/issues/6) | Vanilla structure density in Terrarium oceans | Unique structure starts, eligible ocean coverage, spacing measurements, and a map overlay. |
| [#7: Canadian coastline and cave water](https://github.com/intplex/terrarium-expanded/issues/7) | Coastal discontinuities and inconsistent cave flooding | Ground/source comparison, water surfaces and floors, cave slices/connectivity, chunk boundaries, and real client views. |

The reports supply useful image/coordinate leads. Missing seeds, zooms, profiles, or precise defect locations remain explicit intake gaps. A scene with the same type of symptom is useful coverage; label it as an issue-inspired case until the original reproduction is verified. Other reports and add-on compatibility work are outside the current plan.

## Completion

All four exit gates must pass in order. The final demonstration is a local vanilla Earth scenario with reviewed maps and diagnostic images, a real Minecraft screenshot, an agent-selected follow-up view of that same active world, and actionable evidence for the #6/#7 investigations. Retain settings, data fingerprints, results, logs, and the save even when a required stage fails.

Repository references: [versions](../../gradle.properties), [Fabric build](../../fabric/build.gradle), [player setup](../SERVER_SETUP.md), [actual starter datapack](../../datapacks/server-earth/), [preset schema](../../datapacks/server-earth/schema/earth-world-preset.schema.json), and [world-generation implementation](../WORLDGEN.md).
