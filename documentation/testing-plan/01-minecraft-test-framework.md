# Stage 1 — Establish the Fabric client GameTest foundation

Status: **implemented and exit gate passed** for **Minecraft 1.21.11 on Fabric**, with reviewed dedicated-world/screenshot run `20261211-230855-58861da0`. See the [implementation handoff](01-foundation-handoff.md) for the actual wiring, working command, retained evidence, and validation results. The steps below retain the original design rationale.

Start with [the plan overview](README.md). Complete this stage's exit gate before beginning [Stage 2 — scenarios and player settings](02-world-scenarios.md). The objective here is deliberately small: launch the real Earth preset with vanilla biomes, observe a small completed area, and save one actual Minecraft screenshot using the official framework.

## Prerequisites and scope

The repository must build with its pinned Minecraft `1.21.11`, Fabric API `0.141.3+1.21.11`, Fabric Loader `0.18.5`, Architectury API `19.0.1`, and Java 21 configuration. See [gradle.properties](../../gradle.properties), [the root build](../../build.gradle), and [the Fabric build](../../fabric/build.gradle).

Use Terrarium Expanded and its required loader/API dependencies only. Do not load biome, structure, terrain, or other world-generation addons. The unmodified Earth preset's `auto` biome selection must resolve to vanilla in this runtime. This means Terrarium's actual Earth generation using vanilla biomes and blocks, not Minecraft's normal noise preset.

Fabric is selected because its official client GameTest framework already supplies the client lifecycle, input, rendering waits, and screenshots required for local visual testing. Keep execution local. This stage does not require a custom client-control framework, a mapping mod, the scenario runner, an image baseline, or an agent request protocol.

## Existing capabilities to reuse

The configured Fabric API includes `fabric-client-gametest-api-v1:4.3.5+bfe9fcf43e`. Its inspected source artifact supplies:

| Need | Official API |
| --- | --- |
| Register a client test | `FabricClientGameTest.runTest(ClientGameTestContext)` with a `fabric-client-gametest` entrypoint |
| Execute client state changes correctly | `ClientGameTestContext.runOnClient(...)` and `computeOnClient(...)` |
| Inspect or act on the real server world | `TestServerContext.runOnServer(...)` and `computeOnServer(...)` |
| Advance controlled game execution | `waitTick()`, `waitTicks(...)`, and predicate waits |
| Wait for actual visible chunks | `TestClientWorldContext.waitForChunksDownload(...)` and `waitForChunksRender(...)` |
| Save an actual Minecraft framebuffer image | `ClientGameTestContext.takeScreenshot(...)` |
| Create and join a world | `TestWorldBuilder.create()` for singleplayer, or `createServer(Properties)` followed by `TestDedicatedServerContext.connect()` |

The API also provides input simulation and screenshot comparisons for later stages. They are not required for the first screenshot. The package is official and marked experimental; use the pinned API instead of copying examples for a different game version.

Sources: [client GameTest package](https://maven.fabricmc.net/docs/fabric-api-0.141.3%2B1.21.11/net/fabricmc/fabric/api/client/gametest/v1/package-summary.html), [versioned API source](https://github.com/FabricMC/fabric-api/tree/1.21.11/fabric-client-gametest-api-v1), and [the exact client-module source artifact](https://maven.fabricmc.net/net/fabricmc/fabric-api/fabric-client-gametest-api-v1/4.3.5%2Bbfe9fcf43e/fabric-client-gametest-api-v1-4.3.5%2Bbfe9fcf43e-sources.jar).

## Step 1 — Add an isolated official test runtime

Use `fabric/src/gametest/java/` and `fabric/src/gametest/resources/`, with separate test-only `fabric.mod.json` metadata. Preserve the normal Architectury common-code dependencies and the existing outage-test source set. The outage tests' injected flat-world behavior is not the Earth observation path.

The configured Architectury Loom artifact resolves to `1.14.476`. Its inspected classes contain `FabricApiExtension.configureTests`, `GameTestSettings`, and `FabricApiTesting`. The relevant DSL is available, but the combined compile/runtime classpath must still be demonstrated in this repository.

Proposed Fabric-subproject configuration:

```groovy
fabricApi.configureTests {
    createSourceSet = true
    modId = 'terrarium_expanded_visual_test'
    enableGameTests = false
    enableClientGameTests = true
    clearRunDirectory = false
}
```

This is a proposal, not an existing build edit. Disable the separate server GameTest run initially. The client GameTest can inspect its server through the official server context; an ordinary structure-test server would introduce different scene and world defaults.

Proposed test metadata:

```json
{
  "schemaVersion": 1,
  "id": "terrarium_expanded_visual_test",
  "version": "1.0.0",
  "environment": "client",
  "entrypoints": {
    "fabric-client-gametest": [
      "com.github.intplex.visualtest.EarthVisualGameTest"
    ]
  },
  "depends": {
    "minecraft": "1.21.11",
    "fabricloader": ">=0.18.5",
    "fabric-api": "*",
    "terrarium_expanded": "*"
  }
}
```

The test class implements `FabricClientGameTest`. The framework-managed dedicated server runs in the same process, so scenario code already loaded by the client entrypoint can execute through its server context. This is not proof of standalone server distribution coverage.

Confirm the generated tasks and test compilation. The expected local task is `:fabric:runClientGameTest` after configuration is added; it must not be documented as an implemented command until it runs successfully. Verify the real Terrarium and Architectury classes are available before adding dependencies or manual test-JAR injection. Keep all test classes and metadata out of player distributions.

Sources: [official 1.21.11 testing guide](https://github.com/FabricMC/fabric-docs/blob/main/versions/1.21.11/develop/automatic-testing.md) and [Loom testing DSL](https://github.com/FabricMC/fabric-docs/blob/main/versions/1.21.11/develop/loom/fabric-api.md).

## Step 2 — Create a fresh, authentic Earth world

Use a unique owned runtime directory beneath `build/visual-tests/<run-id>/`. Keep collected evidence outside the runtime subdirectory. Do not use the normal developer `fabric/run` world or a player save.

The world builder defaults to flat terrain, seed 1, disabled structures, and consistency-oriented settings. Disable those defaults with `setUseConsistentSettings(false)`, then use `adjustSettings(...)` to select the registered `terrarium_expanded:earth` preset and the chosen fixed seed. Use the bundled Earth resource unchanged, with no overriding player datapack at this stage. Record presentation settings separately from generation settings.

The inspected implementation opens the real `CreateWorldScreen` and constructs level data through its world-creation state. A `level-type` property alone does not prove that Earth was selected. Verify the actual biome-source/generator IDs, decoded Earth profile, seed, and `[TX-WORLDGEN]` summary before accepting the world. With no addon providers loaded, confirm the sampled generated biomes use vanilla IDs.

Prefer the framework's in-process dedicated-server context and its `connect()` method to establish the layout used by later stages. If that exact layout fails, record the cause; a singleplayer proof may diagnose it but must not silently stand in for a working dedicated layout.

The `createServer(Properties)` implementation deletes the directory selected by `level-name` before creating the world. Before calling it:

1. Resolve the destination and prove it lies within this fresh run's owned runtime directory.
2. Reject retained evidence, an existing meaningful world, a player save, or an outside path.
3. Use a new destination for each creation; the method is not a save-reopening operation.
4. Keep `clearRunDirectory=false`, while recognizing that it does not disable this independent world-creation deletion.

Use the existing EULA acceptance state for the chosen setup; do not silently copy an example that accepts it on the user's behalf. Sources: [world-builder implementation](https://github.com/FabricMC/fabric-api/blob/1.21.11/fabric-client-gametest-api-v1/src/client/java/net/fabricmc/fabric/impl/client/gametest/world/TestWorldBuilderImpl.java), [Earth editor integration](../../common/src/main/java/com/github/intplex/mixin/client/WorldCreationUiStateMixin.java), and [player setup guide](../SERVER_SETUP.md).

Normal online tile services and valid cached tiles remain the data path. A network failure or incomplete terrain is a failed/incomplete foundation run, not permission to substitute a flat generator, service override, or painted blocks.

## Step 3 — Observe a small completed footprint

Generate and retain a small footprint around the actual spawn sufficient for one useful camera view. A fixed small chunk selection is enough here; the parameterized rectangle/halo contract belongs to Stage 2. Record the selected chunk coordinates and actual completion status.

Use the official server context for world inspection and actions. Avoid blocking a server thread needed by generation. Advance the controlled game through framework tick/predicate waits while generation and network synchronization resolve. The framework pauses execution outside those waits, so a normal host-side sleep is not a progress mechanism.

Set one explicit camera/player pose, visual settings, and framebuffer size using the official helpers. Wait for the relevant chunks to download and render. Then call `takeScreenshot(...)`, decode the PNG, and verify its dimensions. `FULL` server chunks alone do not prove that the client has received and rendered them.

```mermaid
flowchart TD
    A[Official client GameTest starts] --> B[Select bundled Earth preset]
    B --> C[Verify real profile and vanilla biome runtime]
    C --> D[Complete a small spawn footprint]
    D --> E[Set camera and wait for rendered chunks]
    E --> F[Capture and validate one PNG]
    F --> G[Preserve foundation evidence and finish]
    G --> H[Stage 2 adds the scenario runner and settings]
```

Use screenshot capture only in this stage. An approved image baseline is unnecessary, and the comparison API's automatic creation of missing templates must not be mistaken for approval.

## Step 4 — Preserve evidence and finish normally

Write a minimal foundation record containing the run ID, exact runtime/dependency inventory, requested and saved seed, actual Earth profile, loaded pack identities, sampled vanilla biome IDs, completed chunk coordinates, camera pose/options, screenshot path/hash/dimensions, and completion/failure status. Keep the seed as a signed decimal string when it passes through JSON.

Retain logs and the safely saved world path, and distinguish a successful screenshot from a partial file. Finalize the record even after a failed creation, generation, render, or capture stage. Keep outputs outside directories the framework may clear.

Close owned world/server handles and allow the official test to end. Client GameTests return to the title screen between tests and close Minecraft after the suite. A live agent loop and follow-up request protocol are introduced in Stage 4, after the regional evidence pipeline works; they are not Stage 1 prerequisites. `TestWorldSave.open()` supports a same-test singleplayer handle, not arbitrary cross-process reopening of retained worlds.

## Exit gate and handoff to Stage 2

Do not start Stage 2 implementation until this gate is demonstrated:

- A documented local command runs the official client GameTest on the pinned Fabric 1.21.11 runtime.
- The unmodified bundled Earth preset is active, with no generation addons and vanilla biome resolution verified.
- A small declared footprint completes, the real client reaches its intended pose, and one decoded screenshot shows the generated terrain.
- The foundation record, logs, screenshot, and saved-world location identify the same run and actual settings.
- A failed or incomplete stage produces explicit evidence and cannot appear as a successful terrain observation.
- Fresh creation and cleanup preserve earlier outputs and player worlds; test metadata/classes are absent from production artifacts.

Pass the working task/source-set wiring, core-only runtime inventory, Earth-creation helper, readiness observations, screenshot helper usage, minimal metadata fields, and one reviewed foundation result to [Stage 2](02-world-scenarios.md). Stage 2 extends this foundation with actual player configurations and repeatable regional scenarios. [Stage 3](03-maps-and-artifacts.md) subsequently adds maps and diagnostic reports; [Stage 4](04-implementation-handoff.md) adds agent review and the focused terrain-report investigations.
