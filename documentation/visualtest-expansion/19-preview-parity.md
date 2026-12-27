# 19 · Preview parity against Minecraft diagnostics

**Status** — Implemented. See the [operator guide](../visualtest/preview-parity.md) for the shipped command, exact coordinate joins, source-identity requirements and independent placement outcomes. Requires [03](03-java-preview.md), plus [07](07-source-quality.md) for strict source identity. Read the [handoff index](README.md), [contract](contract.md) and [artifact guide](../visualtest/artifacts.md). Existing client-generated diagnostics remain readable; missing historical identity cannot establish strict parity. Plan 01 is optional. Runtime and automated acceptance are recorded separately below.

## Outcome

Make the promise of shared production code testable. Check whether a standalone worker, given matching inputs, returns the same model fields as production sampling inside a real diagnostic run. Separately describe how those values differ from generated blocks. Never use visual similarity as the pass criterion.

## Workflow

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --output documentation/visualtest/evidence/gibraltar-model
python scripts/visualtest/cli.py parity documentation/visualtest/evidence/gibraltar-model --run build/visual-tests/RUN_ID --output documentation/visualtest/evidence/gibraltar-parity
```

Substitute a specific closed `run gibraltar-z10-vanilla` diagnostic directory for `RUN_ID`. The parity command reads existing evidence offline. Reject compact map bundles with a clear explanation of the missing inputs. Never start a replacement world automatically.

```mermaid
flowchart LR
    P[Standalone numeric fields] --> A[Exact model parity]
    R[Diagnostic source samples] --> A
    R --> B[Descriptive placement differences]
    C[Observed block columns] --> B
    A --> D[Independent outcomes]
    B --> D
```

## Implementation

1. Validate successful producer and launcher outcomes, run identity, recorded policy versions, settings, active dimension, seed, code and relevant resource bytes. Check effective pack contents, sampling coordinates and the source inventory for all required dependencies. Compare shared production code independently of intentional tool and loader differences. Record provenance scope. Require a common frozen fixture or verifiable matching input bytes for a strict pass.
2. Stream `data/source-samples.json.gz` written by [TerrainInvestigationEvidence](../../fabric/src/gametest/java/com/github/intplex/visualtest/TerrainInvestigationEvidence.java). Match preview rows by exact X/Z within the scored overlap. Reject duplicate coordinates. Record unsupported historical policies without reinterpreting them. At matched valid positions require exact equality for `terrainY`, `effectiveSolidTopY`, `oceanMask`, `waterBodyKind`, `inlandWaterInterior`, `inlandWaterY` and `mappedWaterSurfaceY`, including applicability. Check every retained point within the declared test footprint.
3. Stream `data/columns.json.gz` from [WorldDiagnostics](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java) separately. Report signed ground differences, visible cover, water top differences and optional biome IDs at the recorded sample Y. Expose unknowns. These are placement observations and do not affect model equality. Reference data is a production replay and cannot prove every original generation-time decision.
4. Write `parity.json`, a concise report, mismatch locations with both values and per-field counts. Include matched, missing, degraded and excluded support plus source-identity reasons. Use 0 for complete exact parity on controlled nonempty support, 1 for invalid input or execution failure, 2 for incomparability or incomplete support, 3 for verified mismatches. Keep discrepancies visible even when comparison is inconclusive.

## Acceptance

Use frozen fixtures spanning a coastline correction, an inland lake, isolated-column refinement, negative chunk boundaries and changed sea level. Check the entire grid at spacing 1 and the selected subset at 8. Alter one bed value, drop a row, change a source hash and change only final tree cover. Expect a mismatch, an incomplete result, an uncontrolled result and unchanged model parity respectively. Confirm empty comparisons cannot pass. Run one bounded real diagnostic pair before calling integration complete. Retain exact commands and unmatched reasons.

## Implementation verification · 2026-12-26

The offline producer, strict identity checks, inspection integration and Java
recording are installed. The [operator guide](../visualtest/preview-parity.md)
describes the command and bounded products. Tests use frozen, hand-authored
production-shaped output fixtures; they establish comparison behavior, not the
geographic correctness of those fixture numbers.

`python scripts/visualtest/cli.py check --group python` passed **793 tests** in
353.220 seconds. `check --group gradle --java-home
C:/SSD-dev/java-jdk/jdk-22.0.1` passed in 25 seconds. The targeted parity module
passed all **43 tests** in 57.355 seconds, including 48 invalid clock cases and
30 invalid diagnostic dimension cases. Logs are retained with the local evidence.

Final Java validation passed four tests, the preview isolation check and both
producer compilation tasks in 45 seconds. With Java 22 selected, the Gradle
task/options list was:

```console
gradlew :common:test --tests com.github.intplex.visualtest.SharedProductionIdentityTest --tests com.github.intplex.visualtest.DiagnosticSourceInventoryTest :common:javaPreviewConfigurationTest :fabric:compileGametestJava :fabric:compileServerVisualTestJava --offline --no-problems-report
```

- [Parity acceptance](../../scripts/visualtest/tests/test_preview_parity.py)
  covers the entire 297-point fixture at spacing 1 and its ten-point subset at
  spacing 8, sea level 71, negative chunk boundaries, coastline correction,
  lake/river applicability and isolated-column references. Changed bed, missing
  row, changed source hash and final-cover-only mutations return 3, 2, 2 and 0
  respectively. Empty comparisons cannot pass. Additional cases cover partial
  regional/resume support, clipped overlap without reanchoring, duplicate rows,
  degraded inputs, unsupported historical policies, clocks, corrupt gzip/JSON,
  real diagnostic width/depth metadata and immutable parent paths.
- [Identity regressions](../../scripts/visualtest/tests/test_parity_identity.py)
  reject incomplete dependency inventories, unknown runtime modifiers, unaccounted
  generated packs, malformed identities, changed active pack contents and mixed
  consumed byte versions. Runtime exceptions are bounded by the versioned
  [runtime policy](../../scripts/visualtest/lib/parity-runtime-v1.json), whose
  digest is retained in each comparison.
- [Inspection integration](../../scripts/visualtest/tests/test_inspect_parity_stream.py)
  checks actual produced records, legacy embedded records, contained hashes,
  stream/count/length limits, explicit unknown clocks, applicability and preserved
  model/placement/support outcomes.
- [Production identity](../../common/src/test/java/com/github/intplex/visualtest/SharedProductionIdentityTest.java)
  and [observer cleanup](../../common/src/test/java/com/github/intplex/visualtest/DiagnosticSourceInventoryTest.java)
  test code identity independently of tool classes and ensure failed archival
  releases the diagnostic observer. Both client and headless Java producers compile.

One bounded Windows real pair completed. Evidence is retained under
`documentation/visualtest/evidence/preview-parity-20261226/`; its `README.md`
records exact commands and failed attempts. Seed `7123456`, Earth zoom 10, sea
level 63, vanilla integration and structures enabled were retained. Scored bounds
were `[-3920,-28256,-3904,-28240)` at spacing 1, with a one-chunk halo and nine
FULL chunks. No screenshots were requested. The standalone preview completed
in 51.359 seconds; the server command took 6 minutes 19 seconds including
bootstrap, generation, map rendering and shutdown. Producer and launcher both
succeeded for run `20261227-025040-37ce76e1`.

All **256/256** points match all seven model fields exactly: **1,792** exact
comparisons, no missing/degraded points and no discrepancies. Independent
retained reconciliation confirms these counts. Observed ground minus mapped bed
is zero at all 256 points; actual water top minus mapped head is zero at all
255 applicable pairs, with one inapplicable pair. Blocks were observed at
tick/game time 258 and production references at tick/game time 276.

The retained comparison `parity-retained/parity.json` correctly returns **2,
incomparable**. The reference-sampling inventory records only one recovery-rules
key; cached terrain/water/configuration dependencies do not supply strict input
proof in that phase. Its read set differs from the preview's. Loaded common
class bytes also differ after Architectury processing and remain visible in the
identity outcome. Thus numeric integration has run against real producers, but
**a controlled real strict pass remains pending**. Linux execution also remains
pending; Windows and synthetic acceptance do not certify it.

A subsequent bounded offline investigation of those same class artifacts found
that Architectury rebuilds constant-pool layout and verifier frames. All **240/240**
common classes match after the versioned `common-loaded-class-canonical-v2`
normalization: pinned ASM 9.9 rebuilds the constant pool and omits only verifier
frames, while preserving executable instructions, annotations, signatures and
debug metadata. New producers retain both the canonical identity and raw v1
digest. Original v1 receipts remain unchanged and are never upgraded by a reader.
The retained investigation records per-class comparisons; it creates no world
and does not fill the missing source-dependency proof in the real pilot.

The initial Windows launch failed before Minecraft startup on an inaccessible
JAR in the default temporary directory. A fresh retry used a workspace-owned
Java temporary directory and succeeded. The first offline attempt exposed the
producer's additional width/depth bounds members; the reader and fixture now
validate those members without rewriting the evidence. Both failed attempts
remain retained. The selected diagnostic retention inventories 51 files totaling
2,756,824 bytes and explicitly omits world regions, source caches and runtime
binaries; the successful offline comparison was repeated against that retention.
