# 18 · Actual surface water placement

**Status** — Proposed. Requires the [verification runner](12-minecraft-verification.md). Read the [handoff index](README.md) and [artifact policies](../visualtest/artifacts.md).

## Outcome

At a recorded server tick, measure where the mapped water band was actually wet, missing, displaced or covered by ice. Explain a mismatch in terms of observable blocks and mapped values. A single snapshot cannot establish the cause, original placement instant or long-term equilibrium.

Proposed invocation

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --water-placement --output documentation/visualtest/evidence/placed-water-a
```

## Implementation

1. Register `water-placement`. At the primary observation use [WorldDiagnostics](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java) column scans and interval conventions on ticketed FULL chunks. Capture surface class, ground, water top, contiguous bottom, observed floor, ice, fluid ID, source state, amount, waterlogging and gaps. Include the actual block at the mapped bed and its supporting face where known. Preserve build limits, tick and game time.
2. Get full-resolution model references from [TerrainInvestigationEvidence](../../fabric/src/gametest/java/com/github/intplex/visualtest/TerrainInvestigationEvidence.java), with their own phase recorded. Keep the original preview distinct and join it only where sampled. Check profile, generation version, source identity and reference policy. If a reference changed between phases, retain observations but flag attribution as unresolved.
3. Build eligible candidate intervals with the shared production policy and clip to the dimension. For a normal band use `[effectiveSolidTopY + 1, mappedWaterSurfaceY + 1)`. Count expected wet cells, observed plain water within the band, absent cells and water beyond the band. Distinguish no candidate, unknown support, open water, flowing water, waterlogging and ice. Do not classify a known legitimate submerged shaft, isolated bed infill or cave water as a defect solely because it extends below the band.
4. Write `probes/water-placement/result.json`, lossless joined rows, a categorical agreement image and a signed actual-minus-mapped water-top map for applicable pairs. Show denominators, top discrepancies and example transects. Report separately measured block columns and matched preview samples. Link follow-ups for [caves](13-cave-drainage.md) or [fluid updates](17-fluid-updates.md) without invoking them.

## Acceptance

Test a closed lake bed, an open dry breach, a wet shaft, another fluid, ice cover, a one-cell restored bed, a dry ocean classification and a waterlogged plant. Hand-check an eligible band from Y=60 through 62 above bed 59 with one air gap. Expect three candidates and two plain wet cells. A missing observation is excluded explicitly. Run a bounded inland-water scenario and reconcile a selected column with the original interval data. Verify the flag alone adds no control world or timed second observation.
