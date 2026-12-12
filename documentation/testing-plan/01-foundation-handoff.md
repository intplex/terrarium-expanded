# Stage 1 implementation handoff

**Stage 1 exit gate passed** in reviewed run `20261211-230855-58861da0` on December 11, 2026. The official client GameTest generated a genuine vanilla-biome Earth world, captured a useful terrain image, verified its saved settings, and closed normally. The user explicitly accepted the Minecraft EULA; the test-only acceptance file is `build/visual-test-config/eula.txt`. Subsequent Stage 2 work is recorded in [its implementation handoff](02-world-scenarios-handoff.md); Stages 3–4 remain planned. The foundation validation below is the historical Stage 1 record.

## Invocation

Use Java 21 or newer and the pinned dependencies in `gradle.properties`. From the repository root, invoke the implemented official task:

```powershell
.\gradlew.bat --console=plain --no-problems-report :fabric:runClientGameTest '-PvisualTestEulaFile=build/visual-test-config/eula.txt'
```

This command requires a graphical desktop and access to the normal tile services (or valid cached data). It uses the test-only EULA file created after the user's explicit acceptance. The default source without that argument remains `fabric/run/eula.txt`. To use another **already accepted** EULA file, pass `'-PvisualTestEulaFile=C:/path/to/eula.txt'`. Quote the whole property argument in PowerShell. The test copies that acceptance state into its fresh runtime. Acceptance files under `build` must be restored after `clean`.

The fixed default seed is `7123456`. `-PvisualTestSeed=-9223372036854775808` demonstrates the signed decimal input format; the seed must fit a signed 64-bit integer. Requested, actual, and saved seed fields remain JSON strings.

If `JAVA_HOME` points to an older JDK, update it before invoking the wrapper. The implementation environment has Java 22 installed on `PATH` but an older `JAVA_HOME`. A cached dependency build can also use `--offline -g C:/Users/Emu/.gradle`; that cache location is specific to this workstation.

## Implemented foundation

- [Gradle setup](../../gradle/visual-tests.gradle) configures Loom's official `gametest` source set and `runClientGameTest` task. It disables the separate server GameTest run, preserves the outage source set, filters the official client suite to the visual test mod, and bounds the game task to fifteen minutes.
- [EarthVisualGameTest](../../fabric/src/gametest/java/com/github/intplex/visualtest/EarthVisualGameTest.java) disables the builder's consistency defaults, selects the registered `terrarium_expanded:earth` preset through `WorldCreationUiState`, and uses the official in-process dedicated server and connection handles.
- [EarthWorldEvidence](../../fabric/src/gametest/java/com/github/intplex/visualtest/EarthWorldEvidence.java) checks the real generator, noise settings, biome-source ID, decoded bundled profile, vanilla biome resolution, loaded packs and Earth resource bytes. After normal server close it independently reads `level.dat` to check the saved seed and generator/profile.
- [FoundationFiles](../../fabric/src/gametest/java/com/github/intplex/visualtest/FoundationFiles.java) confines the builder's destructive fresh-world operation to a nonexistent `earth-world` child of this run's runtime. Existing destinations, redirected paths, mismatched runtimes, and outside paths are rejected. Evidence records use an atomic replacement where supported.

Each invocation owns `build/visual-tests/<UTC timestamp>-<UUID>/runtime/`. The test retains a declared 5 × 5 FULL chunk footprint around the actual spawn, including per-chunk completion/failure flags and stored vanilla biome samples. It requests chunk futures off the server thread and advances generation through official tick/predicate waits. The declared footprint is the area checked for completion; vanilla startup structure/spawn searches, generation dependencies and player view distance can request data beyond it. The retained tile cache can therefore cover much wider coordinates.

The player uses spectator mode at the center of that footprint, 8 blocks above the world surface at that camera column, facing north with pitch 60 degrees. This keeps nearby ground inside the short render distance's fog range. Presentation settings are separate from the generation profile: noon, clear weather, first-person camera, FOV 70, gamma 0.5, render distance 2, client simulation distance 5 (its minimum), server simulation distance 2, hidden GUI and disabled view bobbing. The official framework disables chunk section fade-in; its actual value is recorded with the camera options. The official helpers resize the window, wait for client downloads and rendering, and capture a 1280 × 720 framebuffer PNG. The test decodes and hashes the PNG. No image comparison/template approval is involved.

The runtime inventory accepts Terrarium, Architectury, Fabric API and its bundled modules, the loader and its MixinExtras dependency, Minecraft/Java, and the visual test mod. Bundled module IDs and versions are read from Fabric API's embedded JAR metadata so Loom's separately exposed development modules are recognized without a permissive name-prefix rule. Loom's generated common-code container is accepted only in development with its generated metadata marker and an origin exactly matching the loaded Terrarium common class. The inventory records every loaded mod before rejecting unexpected mods or module versions, and asserts the exact pinned Minecraft, loader, Fabric API, client GameTest module and Architectury versions. Test classes and metadata belong exclusively to the `gametest` source set.

The server binds only to loopback. The test selects and records an explicit available port before creation: the official connection helper reads the configured port, so configuring `0` would try to connect to port zero. A competing bind fails the run. The same official `createServer(...)` and `connect()` APIs perform world creation and connection.

## Evidence and failure interpretation

All evidence is local and associated with the same run ID:

| Path below the run directory | Meaning |
| --- | --- |
| `launch.json` | Requested seed, configured dependency versions, EULA source and owned runtime identity. |
| `launch-status.json` | Task failure, foundation status and overall success/failure, including launch preflight failures. |
| `foundation.json` | Checkpointed actual world/profile, loaded mods/packs, seed strings, footprint, camera/options, screenshot hash/dimensions, saved-world verification and completion/failure details. Present once the client test starts. |
| `screenshots/earth-foundation.png` | Official Minecraft framebuffer capture. Its record distinguishes capture started, written but unverified, and decoded. |
| `logs/`, `crash-reports/` | Copies retained by the task finalizer, even after failed Java execution. Original runtime logs are also kept. |
| `runtime/earth-world/` | Retained world; `level.dat` is verified after normal close. A failed run can retain a partial world. |
| `runtime/` | Run-owned configuration, tile cache, original logs and other Minecraft outputs. |

A valid automated result requires both `launch-status.json` success and `foundation.json` status `complete`. The latter is written only after FULL chunk checks, client pose and render waits, PNG decoding, normal server close, saved seed/profile verification, and finding the actual `[TX-WORLDGEN] Active Earth generator:` log summary. A preflight failure has foundation status `not_started`; it provides no terrain observation. A capture may exist in a failed run and must not be treated as a passed gate. The Stage 1 exit gate additionally requires visual inspection: a technically valid image can still be a poor terrain view.

If Minecraft exits with a record still marked `running`, the finalizer marks it failed while preserving the last stage and observations, and records the termination reason without claiming the world saved. A zero process exit without a completed foundation record also fails the Gradle task.

Runs never reopen or delete another save and never clear earlier run directories. Normal Gradle `clean` removes files under `build`, so archive evidence elsewhere before requesting a clean.

## Validation and accepted exit gate

Validation on December 11, 2026 used Java 22 and the workstation's cached Gradle dependencies:

- Official Loom task/source-set configuration resolved successfully; `compileGametestJava`, `gametestClasses` and `:fabric:remapJar` passed. The combined classpath includes real Terrarium and Architectury classes without manual test-JAR injection.
- `:fabric:test`: 10 checks, 0 failures/errors, 2 skipped because Windows did not grant symlink creation privileges. The focused safety checks are in [FoundationFilesTest](../../fabric/src/test/java/com/github/intplex/visualtest/FoundationFilesTest.java).
- `:common:test`: the existing 354-check suite remained up to date, with 0 failures/errors.
- Both the remapped production Fabric JAR and the development shadow JAR were inspected: no visual-test or outage-test classes leaked, and production metadata retained only its normal entrypoints.
- Before the user's explicit acceptance, invoking `:fabric:runClientGameTest` with the developer EULA state failed during preflight, retained explicit launch-failure evidence, and created no runtime or world. The rejection record is [run 20261211-214837-0797af53](../../build/visual-tests/20261211-214837-0797af53/launch-status.json), including the EULA failure cause.

The safety checks cover existing/outside/redirected destinations, player-save preservation, failed record finalization, seed string precision, and artifact hashes. Finalizer integration checks passed for completed, failed, missing and malformed records, and for a failed game task paired with a completed record. Additional interruption checks verified atomic running-to-failed finalization with the original stage and seed preserved. A zero process exit with a missing or incomplete record correctly fails the task. These checks use clearly synthetic records under `build/visual-finalizer-checks`; those records are not terrain evidence.

The accepted live run completed with `BUILD SUCCESSFUL` in 2 minutes 2 seconds. The exact workstation invocation was:

```powershell
& 'C:/SSD-dev/java-jdk/jdk-22.0.1/bin/java.exe' -classpath gradle/wrapper/gradle-wrapper.jar org.gradle.wrapper.GradleWrapperMain --offline --console=plain --no-problems-report --no-daemon --no-parallel --max-workers=2 -g C:/Users/Emu/.gradle :fabric:runClientGameTest '-PvisualTestEulaFile=build/visual-test-config/eula.txt'
```

| Accepted observation | Evidence |
| --- | --- |
| Run | `20261211-230855-58861da0`; [launch status](../../build/visual-tests/20261211-230855-58861da0/launch-status.json) is `success`, [foundation record](../../build/visual-tests/20261211-230855-58861da0/foundation.json) is `complete`. |
| Runtime | Minecraft `1.21.11`, Fabric Loader `0.18.5`, Fabric API `0.141.3+1.21.11`, client GameTest API `4.3.5+bfe9fcf43e`, Architectury `19.0.1`, Java `22.0.1`; core-only runtime inventory verified. |
| World | Unmodified bundled `terrarium_expanded:earth`; actual IDs `minecraft:noise`, `terrarium_expanded:earth_overworld`, `terrarium_expanded:ecoregion_tiles`; AUTO biome selection resolved to vanilla. |
| Seed | Requested, live and independently read saved seed all equal decimal string `7123456`. |
| Footprint | 25 of 25 declared chunks FULL, no generation-failed flags; chunk X `375..379`, Z `-8..-4`; sampled biomes `minecraft:savanna` and `minecraft:river`. |
| Pose | Player `(6040.5, 96.0, -87.5)`, eye Y `97.62`, yaw `-180`, pitch `60`, spectator mode, 1280 × 720 framebuffer. |
| Capture | [Minecraft PNG](../../build/visual-tests/20261211-230855-58861da0/screenshots/earth-foundation.png); decoded 1280 × 720; SHA-256 `1516cf5dddd465fc84841a0af33b800af1203f4213883db943987697e630c4b7`. |
| Save and logs | [Saved world](../../build/visual-tests/20261211-230855-58861da0/runtime/earth-world/) and [retained log](../../build/visual-tests/20261211-230855-58861da0/logs/latest.log); normal server close, all dimensions saved, saved seed/profile verified, actual `[TX-WORLDGEN]` summary retained. |

Visual review on December 11 confirmed that the PNG clearly shows generated grass/dirt terrain, an acacia tree, river water and sand banks. It is an actual Minecraft view with no UI or loading overlay. This is a useful foundation observation, not an approved regression image baseline. An independent reader also checked compressed `level.dat`, Anvil chunk statuses/biome palettes, the preset bytes, and the PNG hash against the record.

Earlier live runs are retained. Run `20261211-225441-578e61f7` failed the initial generated-common-container check, and `20261211-225744-498d4dda` retained a valid saved Earth footprint but failed connection to configured port zero. Run `20261211-230240-2317287e` passed the automated checks but its high camera put the ground beyond the short fog range, so it did not pass the visual exit gate. The final camera and explicit loopback-port selection above resolve those findings.

The foundation is ready for Stage 2 to extend. Its source-set wiring, creation/inspection helpers, readiness waits, screenshot helpers and evidence fields are the handoff; preserve the accepted run and all earlier evidence. No regional runner or later-stage protocol was added.

Maps, diagnostic layers, parameterized scenarios, and live agent follow-up remain in their numbered later stages.
