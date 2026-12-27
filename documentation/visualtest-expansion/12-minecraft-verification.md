# 12 · Opt-in Minecraft verification runner

**Status** — Runner foundation implemented. The [operator guide](../visualtest/minecraft-verification.md) describes retained-input validation, the dedicated-server observer lifecycle and evidence publication. Plans 13 and 14 add [cave geometry](../visualtest/cave-drainage.md) and [paired aquifer observations](../visualtest/aquifer-behavior.md); plans 15–18 add [vegetation](../visualtest/vegetation.md), [structures](../visualtest/structures.md), [timed fluids](../visualtest/fluid-updates.md) and [water placement](../visualtest/water-placement.md). Unsupported requests fail before launch. Synthetic observers exercise lifecycle plumbing only. Requires [headless Squaremap](01-headless-squaremap.md) and [Java preview](03-java-preview.md). Read the [handoff index](README.md) and [contract](contract.md).

## Outcome

Let a reviewer pick a small rectangle from a preview and request specific measurements in real Minecraft. Keep the cost visible. `preview`, `render`, `compare`, `inspect` and `parity` must never start a world, even when data is missing. Existing `run` and `survey` retain their own generation and diagnostic behaviour.

## Scientific interface supplied by plans 13–18

The following example selects installed water-placement and timed-fluid
measurements. Use `verify --help` for installed behavior and the private
acceptance helper described in the operator guide for synthetic lifecycle
verification.

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -16 -16 16 16 --water-placement --fluid-ticks 100 --output documentation/visualtest/evidence/check-a
```

Require explicit bounds and at least one implemented flag. All flags default off. Keep them scoped to `verify`. Reject an empty selection, unknown probes, screenshots and live review before launch. Each option requests a measurement. Minecraft still executes the generation stages required by the preset.

| Flag | Probe ID | Additional work |
| --- | --- | --- |
| [`--water-placement`](18-water-placement.md) | `water-placement` | Compare candidate bands to actual water and beds |
| [`--caves`](13-cave-drainage.md) | `caves` | Capture bounded voxel evidence and search paths |
| [`--aquifers`](14-aquifer-behavior.md) | `aquifers` | Generate one additional paired control |
| [`--vegetation`](15-vegetation.md) | `vegetation` | Measure placed vegetation and canopy |
| [`--structures`](16-structures.md) | `structures` | Measure starts under the existing structure setting |
| [`--fluid-ticks N`](17-fluid-updates.md) | `fluid-updates` | Track N positive server ticks and take a second snapshot |

## Implementation

1. Validate the parent index and original inputs. Require the half-open selection within the parent footprint. Apply [RegionBounds](../../scripts/visualtest/java/com/github/intplex/visualtest/RegionBounds.java) limits of 512 blocks per axis and a declared halo. Let probes impose smaller, documented memory or tick limits. Print scored columns, requested chunks including halo, expected world count and tick budget. Explain additional spawn and dependency generation. Missing preview samples stay unmatched.
2. Derive a diagnostic scenario from the retained effective preset, seed, dimension, structure setting and ordered packs. Keep an auditable change list for bounds, captures and setup expectations. Verify all linked input bytes. Reject missing required settings or packs. Leave player saves and the parent untouched. Require existing EULA acceptance. Prevent silent fallback to the graphical backend.
3. Run [01](01-headless-squaremap.md) once for the primary, using a fresh owned server. Verify the active Earth profile, requested FULL footprint and tickets. Register only requested observers. Share compatible server-thread reads and take immutable copies. Avoid enabling unrelated scans by default. Capture the common initial observation at a documented end-of-tick phase. Run timed observations before starting expensive rendering or serialization. Execute an aquifer control separately with the same initial phase.
4. Finish the existing map, save and shutdown protocol. Always release resources on errors. Keep per-world run IDs and the original `results.json` and `launch-status.json`. Verify active and persisted settings. Record source and runtime differences, and separate observation times for source replay, blocks, maps and save. Pin the evidence needed for subsequent offline inspection under the requested output. Clearly identify omitted data and links to disposable build files.
5. Publish `verification.json`, `report.html` and `probes/<id>/result.json` only for requested probes. Include IDs, schema, input hashes, bounds, policy, measurement phase, tick/game time, valid and excluded counts, findings, artifact paths and hashes. List unrequested probes as `not-requested` in the index. Preserve failed and partial outcomes, including a later shutdown failure. Never reinterpret a missing observation as a negative result.

```mermaid
sequenceDiagram
    participant P as Preview
    participant V as Runner
    participant S as Server
    participant E as Evidence
    V->>P: Check settings and select bounds
    V->>S: Start a fresh world
    S->>E: Verify FULL and observe
    opt Timed fluids requested
        S->>E: Observe at tick T + N
    end
    S->>E: Map, save and close primary
    opt Aquifer control requested
        V->>S: Start paired control
        S->>E: Observe, save and close
    end
    V->>E: Check receipts and publish outcomes
```

## Acceptance

Check no-launch paths for every offline command, no flag, bad bounds, unsupported profile, oversized budget and missing EULA. Exercise each implemented flag alone, then combine two without extra primary worlds. Confirm exactly two worlds only when aquifer comparison is selected. Inject missing FULL chunks, observer exceptions, incomplete evidence and failed shutdown. Verify a nonzero result, retained failures and no leaked server. Re-run the existing map-only and diagnostic checks. Verify legacy `--structures on|off|scenario` semantics remain unchanged.

## Implementation verification — 2026-12-20

The runner foundation is installed with no enabled scientific probes. The
public `verify` command requires explicit bounds and an implemented measurement;
empty requests, the six pending measurements, screenshots, live review and
unknown flags reject before launch. Existing `run`/`survey` structure-generation
settings and their diagnostic paths remain unchanged.

Automated acceptance is established by
[retained-input tests](../../scripts/visualtest/tests/test_verification_inputs.py),
[Python CLI/lifecycle tests](../../scripts/visualtest/tests/test_verification.py),
[Java observer tests](../../fabric/src/test/java/com/github/intplex/visualtest/VerificationSessionTest.java)
and the existing
[headless lifecycle tests](../../fabric/src/test/java/com/github/intplex/visualtest/HeadlessVisualTestTest.java).
These cover bounded selections, pack/settings/hash integrity, unmatched preview
samples, combined synthetic observers, missing FULL coverage, observer failures,
incomplete evidence and later shutdown failure. A complete synthetic result
establishes lifecycle behavior and supplies no scientific terrain conclusion.

The opt-in
[real-server acceptance helper](../../scripts/visualtest/tests/check_verification_server.py)
completed a Windows generated-world pilot with two requested synthetic observers
in one dedicated server. The retained result is
[`pilot-005/verification.json`](../visualtest/evidence/verification-12-20261220/pilot-005/verification.json),
with run ID `verify-43860a9e02a94fe5be29fc83acb6e50e-primary`.
The recorded command used an existing accepted `eula.txt`; it did not accept
the EULA. The sandbox required a writable JVM temporary directory. The
successful launch used online dependency resolution, without `--offline`:

```powershell
$env:JAVA_TOOL_OPTIONS = '-Djava.io.tmpdir=C:/SSD-dev/github-repos/terrarium-expanded/build/java-tmp'
python scripts/visualtest/tests/check_verification_server.py --preview documentation/visualtest/evidence/regional-preview-20261219/small-single-verified --block-bounds -3904 -28248 -3888 -28232 --halo-chunks 2 --probes synthetic-one,synthetic-two --eula eula.txt --output documentation/visualtest/evidence/verification-12-20261220/pilot-005
```

Use a fresh output directory to repeat the pilot. Its measured results are:

| Measurement | Result |
| --- | --- |
| Scored half-open bounds | `[-3904,-28248,-3888,-28232)`; 256 columns |
| Generated requested footprint | 30/30 FULL chunks, including halo 2 |
| Initial observation | Both observers at server tick 118, game time 118 |
| Squaremap | Started tick 118; render ended 123; barrier 125; completion 126 |
| Save and stop | Save tick 127; stop tick 127 |
| Runtime and retained evidence | 124.687 seconds; 49 files, 3,155,856 bytes |
| Preview coverage | 4 exact retained points matched; 252 columns unmatched |
| Dimension/noise registry resources | Both retained byte hashes matched the preview |
| Final outcomes | Verification `complete`; original results `passed`; launcher `success` |

Existing biome fallback warnings remain in the logs. The synthetic observations
establish common-phase dispatch, FULL coverage and the map/save/shutdown
lifecycle; they supply no scientific terrain conclusion.

The separate `observer-failure-001` acceptance used the same bounds and one
fresh primary (`verify-8e0f317161634f889fba0f79a9821226-primary`) with
`--probes synthetic-one,synthetic-exception`. It returned exit 1 after 143.390
seconds. All 30 requested chunks were FULL at tick/game time 154. The first
probe remained `complete`, the injected exception remained `failed`, and the
original failed producer/launcher receipts were retained under
`documentation/visualtest/evidence/verification-12-20261220/observer-failure-001/`.
Failure-retention save completed at tick 155, tickets were released and the
server stopped at tick 157. No map or verified saved-settings receipt was
invented. Both real-server processes exited; remaining Java processes belonged
to Gradle and subsequent unit checks.

Earlier attempts remain preserved: pilot 001 exposed Windows long-path staging
(fixed); pilot 002 could not resolve Squaremap offline and created no world;
pilot 003 encountered temporary-directory access denial and was interrupted
before world creation; pilot 004 exposed incompatible explicit expectations in
lightweight map mode (fixed). The derived map-mode scenario now keeps its
optional `expectations` array empty while unconditional active-profile and
requested-FULL assertions still run.

The full Python suite passed **577 checks in 160.796 seconds**. The final focused
run passed **43 verification checks in 14.983 seconds**. The complete Fabric
Java suite finished in **46 seconds**, with **177 passed and 4 skipped** across
27 suites; the earlier focused invocation passed all 14 selected lifecycle and
regression checks. The four existing symlink fixtures skipped because link
creation is unavailable in this Windows environment. Gradle maintenance checks passed.
All **59 PowerShell maintenance checks** passed (18 command, 24 export and 17
status checks).

The [CI workflow](../../.github/workflows/visualtest-verification.yml) configures
Ubuntu/Windows Python fixture checks and Ubuntu Java/compatibility checks.
That workflow has not been executed here; generated-world Linux acceptance
remains pending. Scientific water placement and timed observations were pending
at this foundation verification; [plan 18](18-water-placement.md) and
[plan 17](17-fluid-updates.md) now provide their own implementation and
verification status. The second aquifer-control world is now
implemented separately by [plan 14](14-aquifer-behavior.md); read its own
verification status for measured acceptance.
