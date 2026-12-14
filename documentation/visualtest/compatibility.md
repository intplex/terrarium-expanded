# Compatibility and enablement

The visual testing backend is validated for the exact dependency profile below. This check describes code/API compatibility; a supported checkout still needs Java 21+, a working graphical desktop, accepted EULA, dependencies and geographic data to launch Minecraft.

| Property | Validated value |
| --- | --- |
| `minecraft_version` | `1.21.11` |
| `fabric_loader_version` | `0.18.5` |
| `fabric_api_version` | `0.141.3+1.21.11` |
| `architectury_api_version` | `19.0.1` |

Squaremap `1.3.12` for Minecraft `1.21.11` is pinned and hash checked inside the enabled test runtime. The production mod JAR does not include it or the visual GameTest classes.

## Check the current checkout

```powershell
python scripts/visualtest/cli.py status
```

This does not launch Minecraft. It prints JSON and writes `fabric/build/reports/visualtest/support.json`:

| Field | Meaning |
| --- | --- |
| `supported` | All configured dependency versions match the validated profile |
| `enabled` | The backend will be configured for this build |
| `requested` | The selected `visualTests` policy |
| `actualVersions`, `validatedVersions` | Inputs to the compatibility decision |
| `reason` | Why the backend is enabled, disabled or unsupported |
| `gametestSourceSetPresent` | Whether the GameTest source set was configured |

Gradle still configures the surrounding project and can require ordinary project dependencies. This status task does not certify an unrelated production-version migration.

The Fabric Gradle project also exposes `visualTestsSupported`, `visualTestsEnabled` and the complete `visualTestSupport` map for build logic. Read the JSON from the current successful status command; a file left by an older checkout is not a fresh compatibility result.

## Select the policy

Set `visualTests` in [gradle.properties](../../gradle.properties), or override it for a `run` or backend `status` command with `--visual-tests`.

| Value | Supported profile | Any other profile, including Minecraft 1.21.1 |
| --- | --- | --- |
| `auto` (default) | Enable the visual backend | Disable it before evaluating version-specific APIs/dependencies |
| `false` | Disable it | Disable it |
| `true` | Enable it | Fail configuration with an actionable version mismatch |

`true` requires support; it is not a force-compatibility override. Other values are rejected. The compatibility policy lives in [visual-test-support.groovy](../../scripts/visualtest/gradle/visual-test-support.groovy), and the early configuration guard is in [visual-tests.gradle](../../scripts/visualtest/gradle/visual-tests.gradle).

```powershell
python scripts/visualtest/cli.py status --visual-tests false
python scripts/visualtest/cli.py status --visual-tests true
```

The [CLI](../../scripts/visualtest/cli.py) respects Gradle's configured property when `--visual-tests` is omitted. Its `--java-home`, `--gradle-user-home` and `--offline` options select the local build environment; see `python scripts/visualtest/cli.py status --help`. To disable the backend for an ordinary production build, use Gradle's property directly: `gradlew.bat :fabric:build -PvisualTests=false`.

Disabled builds do not configure the client GameTest source set, squaremap dependency or visual test compilation classpaths. Tests in `com/github/intplex/visualtest` are excluded from compilation and execution, including stale compiled test classes. Unrelated unit tests and production tasks remain available. A disabled visual test suite has not passed validation.

An explicit visual task request, including `regionReview`, `runClientGameTest` or visual source-set tasks, fails clearly when disabled. It does not silently skip into a successful visual run; aliases, transitive requests and dry runs are guarded too.

## Using the tools on a Minecraft 1.21.1 branch

Keep `visualTests=auto` or `false` when integrating these tools into the 1.21.1 branch. The early guard keeps this backend dormant because 1.21.1 does not match its validated APIs. Read-only Python investigations and retained evidence remain usable when their input schemas match.

Keep shared CLI, analysis, evidence protocols and their maintenance checks on both branches. The version-specific Java backend stays behind the compatibility guard: ordinary 1.21.1 builds do not compile it, run its Java tests or resolve its Squaremap/client-GameTest dependencies. Explicit visual tasks fail clearly instead of becoming skipped passes. Keep portable script checks and the version-policy checks in validation for changes to either branch.

Use `mc-1.21.11` for generated-world validation of the supported backend. That result does not certify `main`'s 1.21.1 terrain. Supporting actual worlds on 1.21.1 requires a separately implemented and validated backend against its APIs; share protocols and analysis rather than silently using a different game version. Keep version-specific implementations isolated as additional backends are introduced.

This isolates testing infrastructure. It does **not** backport the production mod, change loader dependencies, or convert the 1.21.11 datapack format `94.1` to 1.21.1 format `48`. Those branch differences still need normal merge/backport work. Changing only `minecraft_version` on this checkout is not a complete 1.21.1 build recipe.

To support another version, implement and validate a backend against that version's actual APIs and mapping tool, update the runtime checks and compatibility profile together, then exercise world generation, maps, screenshots and normal shutdown on that profile. Merely broadening the version flag is insufficient.

## Check changes without launching Minecraft

```powershell
python scripts/visualtest/cli.py check
python scripts/visualtest/cli.py check --group python
python scripts/visualtest/cli.py check --group powershell
python scripts/visualtest/cli.py check --group gradle
```

With no group selected, `check` runs all script checks. The Python group covers CLI routing and retained-world analysis; PowerShell covers control/export protocols; Gradle covers compatibility, publication and finalization. Gradle script checks explicitly disable the visual backend and never create a Minecraft world. Java 21+ is needed for the Gradle group, and PowerShell 7 for the PowerShell group.

The compatibility check is also part of ordinary Gradle `check`. On the supported enabled profile, `:fabric:test` checks the Java-side visual helpers. Script checks validate configuration and file protocols; they do not substitute for an actual generated-world run when changing terrain, camera or renderer behavior. The [script map](../../scripts/visualtest/README.md) identifies implementation and test files for maintainers.
