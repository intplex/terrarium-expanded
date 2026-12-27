# Minecraft verification

The `verify` runner provides the opt-in lifecycle for measurements in a fresh
dedicated server, starting from a retained preview. It validates inputs, bounds
and budgets; selects observers; and retains their evidence alongside the map,
save and shutdown outcomes. It uses the supported Fabric **Minecraft 1.21.11**
backend without a display, GPU or graphical client.

The runner includes [cave drainage geometry](cave-drainage.md) through `--caves`
and [paired aquifer observations](aquifer-behavior.md) through `--aquifers`,
plus [placed vegetation](vegetation.md) through `--vegetation` and
[actual structure starts](structures.md) through `--structures`, and
[timed fluid observations](fluid-updates.md) through `--fluid-ticks N`, and
[water placement observations](water-placement.md) through `--water-placement`.
The private synthetic observers exercise the real server lifecycle;
they do not measure terrain or prove preview accuracy. See
[implementation verification](../visualtest-expansion/12-minecraft-verification.md#implementation-verification--2026-12-20)
for measured acceptance and remaining environments.

## Public command boundary

Discover installed behavior before selecting a measurement:

```console
python scripts/visualtest/cli.py verify --help
python scripts/visualtest/cli.py status
```

`verify` requires a retained preview, a new output directory, explicit half-open
`--block-bounds X0 Z0 X1 Z1`, and at least one implemented measurement flag.
Every flag defaults off. An empty or unsupported selection rejects before
launching Gradle or Minecraft:

| Flag | Probe ID | Measurement |
| --- | --- | --- |
| `--water-placement` | `water-placement` | Installed: [actual surface water placement](water-placement.md) |
| `--caves` | `caves` | Installed: [bounded cave geometry](cave-drainage.md) |
| `--aquifers` | `aquifers` | Installed: [paired aquifer control](aquifer-behavior.md) |
| `--vegetation` | `vegetation` | Installed: [placed vegetation](vegetation.md) |
| `--structures` | `structures` | Installed: [actual structure starts](structures.md) |
| `--fluid-ticks N` | `fluid-updates` | Installed: [timed fluid observations](fluid-updates.md), 1–1,200 elapsed ticks |

Unknown probes, screenshots, live review and client backend arguments are
rejected. A missing observation never activates a producer. `preview`,
`render`, `compare` and `inspect` retain their offline world-creation boundary;
the planned parity operation must also remain offline. Existing `run` and
`survey` continue their own generation and diagnostic behavior. Their
`--structures on|off|scenario` option is unchanged; the verify-scoped
`--structures` requests observation under the retained setting, including the
village policy. Disabled generation is distinct from enabled generation with
zero observed starts.

## Inputs, bounds and cost

Selections must be nonempty, inside the parent footprint, and at most **512
blocks per axis**. `--halo-chunks` declares the extra generation halo, with a
default of 2 and a supported range of 0–8. Chunk arithmetic uses floor division
at negative coordinates. Probe registrations can impose smaller column or tick
budgets. Cave capture also preflights the full build-height voxel volume,
queue allowance and output size including halo; see [limits](cave-drainage.md#bounded-capture).
Vegetation scans only scored columns, with limits of 16,384 columns and
4,194,304 full-height block reads. Its [guide](vegetation.md) describes retained
row and output budgets. The halo supplies completed neighbours without entering
vegetation denominators.
Structures read existing starts from every required FULL chunk in the scored
region and declared halo, without scanning block columns or adding chunk loads.
Their [guide](structures.md) explains the independent census/box tests and
edge-censored same-type neighbor distances.
The runner creates one primary world, plus one sequential fresh control only
when `--aquifers` is selected. The control inverts only `generation.aquifers`
and runs only the aquifer observer; all other selected probes observe the
primary. Fluid capture preflights two full-height snapshots and retains exact
end-tick clocks plus per-chunk ticking coverage; see [limits](fluid-updates.md).
Water placement captures one full-height observation in the primary, with its
own [bounds and output budgets](water-placement.md). It adds no control world,
interval wait or second snapshot.

The runner prints scored columns, requested chunks including halo, expected
world count and tick budget before execution. Minecraft may also generate spawn
and dependency chunks. Those additional chunks are outside the scored selection.
Coarse previews retain only their actual sample positions; absent tiles and
invalid or unsampled columns remain unmatched even when Minecraft generates
every selected column.

The parent may be a complete single preview or a complete/partial regional
preview with retained effective settings. The runner verifies the published
index, immutable receipts, linked input hashes and numeric planes. It requires
the original seed as a signed decimal string, the supported Earth generator,
vanilla integration, complete effective settings, dimension/noise resource
bytes and an auditable ordered pack inventory. Missing required inputs, changed
starter pack bytes and unsupported additional packs fail before world creation.
Older bundles with omitted effective defaults remain unavailable for this
operation; the runner does not invent those values.

The derived scenario materializes retained effective defaults in its own preset
file. It preserves the seed, dimension selection, generation toggles and
structure setting; explicitly resolves vanilla integration; and records changes
to bounds, captures, setup expectations and the runner's setup pack. Original
input bytes are copied under `inputs/parent/` with hashes so the derivation can
be audited after the source parent is moved or removed. The parent and existing
worlds are never modified.

The lightweight map-mode scenario deliberately has an empty optional
`expectations` array. The server still performs its unconditional active Earth
profile and requested-FULL assertions; the runner verifies those receipts and
the observation footprint. The cave flag enables its own full-resolution volume;
unrequested diagnostic scans stay disabled.

Verified retained runtime configuration is installed into the new owned
runtime before startup. Later cache copies and recorded decoder hashes cannot
reconstruct all generation inputs. The dedicated backend retains its own source
cache policy, so fresh source reads and runtime/code identities are recorded
separately and do not establish identical geographic input bytes. See
[source quality](source-quality.md) for the conservative scope of those records.
The paired aquifer probe separately compares consumed source-byte identities;
missing or mismatched identities prevent a controlled conclusion even if both
world lifecycles complete. An existing accepted EULA is required; neither the CLI nor the acceptance helper
accepts it automatically.

## Observation and publication

Only selected observers are installed. After the requested chunks are FULL,
the coordinator arms one initial snapshot at the common
`server-post-tick-after-full-v1` phase, using the server's `SERVER_POST` end-of-tick
event while generation tickets remain held. Reads run on the server thread and
their returned evidence is copied before later serialization. Cave volume
capture also retains mapped heads, beds and classifications at this clock.
Aquifer capture takes full-height fluid intervals and modeled bed references
in both worlds at the same phase, with available chunk timing and explicit
timing uncertainty. Vegetation joins the measured ground, visible height and
generated surface biome to plant categories during one top-down column scan.
Structures copy valid deduplicated starts and inclusive bounding boxes from the
same completed footprint, retaining the actual generation switches.
Water placement records actual column surfaces, full-height fluid intervals,
ice and bed support alongside full-resolution production references. Original
preview values join only at retained sample coordinates; changed or unavailable
input attribution remains explicit.
Timed fluids capture at T and T+N in the same phase, with FULL and block-ticking
coverage checked on every intervening tick. Their encoding and maps wait until
the interval has ended. Lost eligibility leaves affected claims unresolved.
Synthetic
acceptance can combine two observers in this one primary world.

Rendering, saving and shutdown follow the existing dedicated-server protocol.
Their receipts and times remain distinct from the initial observation tick and
game time. Active and saved Earth settings, requested FULL coverage, resource
identity and normal shutdown are checked. Observer errors, missing FULL chunks,
incomplete evidence, failed maps and later shutdown failures keep a nonzero
outcome. An observation already retained before a shutdown failure remains
visible without making the world lifecycle successful.

Active dimension/noise resource bytes are retained and compared with their
preview hashes as `matched`, `different` or `unavailable`. A completed lifecycle
does not establish identical registry resources or source inputs; read those
comparisons before making a cross-stage terrain claim.

The output contains:

```text
verification.json                   parent/input hashes, cost and component outcomes
status.json                         partial journal, then terminal attempt outcome
report.html                         local outcome report and retained evidence links
inputs/                             derived scenario, preset, request and audit inputs
inputs/parent/                      original parent configuration and receipts
probes/<requested-id>/result.json    requested probe outcome only
worlds/<run-id>/                     original producer receipts, maps, config and logs
```

A paired aquifer experiment retains its primary and control publications under
`attempts/primary/` and `attempts/control/`, each with the layout above.
The experiment root links those original records from `verification.json` and
publishes the shared `probes/aquifers/` comparison plus
`inputs/aquifer-patch.json`. Other requested probe results refer to the primary
attempt only.

`verification.json` lists each unrequested scientific probe as `not-requested`.
Requested outcomes retain schema and IDs, bounds, phase, clock, counts, findings
and evidence hashes. Synthetic probes have no scientific column observations;
their result counts explicitly exclude the selected columns. An empty or
missing observation is not evidence of dry terrain, absent structures or a
sealed cave.

Saved worlds, numeric parent planes and mutable source cache bytes are omitted
from this compact publication. Original runtime paths point into disposable
`build/visual-tests/` directories; a build clean can remove them. Keep requested
evidence under `documentation/visualtest/evidence/` and use a fresh output ID.
Failed producer runs are preserved. Inspect a retained verification with
`inspect BUNDLE`; query scientific probe records only after their measurement
producer is implemented and those observations exist.

Input audit staging is limited to 64 MiB and 4,096 files. Each world's retained
producer evidence is limited to 256 MiB and 4,096 files. Exceeding a retention
budget fails verification. If a world was launched, its original owned runtime
remains available for investigation.

## Maintenance acceptance

The Python input, CLI and lifecycle checks use synthetic receipts and create no
Minecraft world:

```console
python -m unittest discover -s scripts/visualtest/tests -p "test_verification*.py" -v
```

[Input tests](../../scripts/visualtest/tests/test_verification_inputs.py) cover
real verified preview trees, missing settings and packs, altered bytes,
dimension/noise consistency, sparse samples and partial regional coverage.
[Lifecycle tests](../../scripts/visualtest/tests/test_verification.py) cover
no-launch paths, combined observers, incomplete evidence and failed shutdown.
[Java observer tests](../../fabric/src/test/java/com/github/intplex/visualtest/VerificationSessionTest.java)
check dispatch, shared immutable snapshots, errors and omitted observers.

The private
[check_verification_server.py](../../scripts/visualtest/tests/check_verification_server.py)
helper is an explicit **real Minecraft launch**. Its `--help` documents required
preview, bounds, fresh output and existing accepted EULA arguments. Its default
`synthetic-one,synthetic-two` selection checks both observers against one primary
server; `--probes synthetic-exception` exercises a failed observer. Use a small
bounded pilot and retain its original receipts before expanding acceptance.
This helper exercises lifecycle observers. Use public `verify --caves` for
the installed geometric measurement.

The [verification workflow](../../.github/workflows/visualtest-verification.yml)
configures Python fixtures on Ubuntu and Windows, and Java observer/compatibility
checks on Ubuntu. It does not accept the EULA, download geographic input data or
start a generated-world acceptance case. Workflow configuration is not measured
Linux runtime acceptance; pending environments remain explicit in the plan's
verification status.
