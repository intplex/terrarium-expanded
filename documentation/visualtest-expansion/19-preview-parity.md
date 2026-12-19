# 19 · Preview parity against Minecraft diagnostics

**Status** — Proposed. Requires [03](03-java-preview.md), plus [07](07-source-quality.md) for strict source identity. Read the [handoff index](README.md), [contract](contract.md) and [artifact guide](../visualtest/artifacts.md). Existing client-generated diagnostics are valid inputs. Plan 01 is optional.

## Outcome

Make the promise of shared production code testable. Check whether a standalone worker, given matching inputs, returns the same model fields as production sampling inside a real diagnostic run. Separately describe how those values differ from generated blocks. Never use visual similarity as the pass criterion.

## Proposed workflow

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
