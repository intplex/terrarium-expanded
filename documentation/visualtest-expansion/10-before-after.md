# 10 · Before-and-after comparisons

**Status** — Proposed. Requires [03](03-java-preview.md) and [07](07-source-quality.md) for controlled input comparisons. Read the [handoff index](README.md) and [contract](contract.md).

## Outcome

Given two saved previews, locate exactly where an edit changed terrain, coastline, water and biome selection. Explain the direction, magnitude, extent and limitations of each change. Regenerating a world or fetching a newer tile during comparison would invalidate the experiment. Read both bundles offline.

## Proposed workflow

Generate two independent outputs from the same request and frozen inputs, one with each code revision. Record both builds. Do not switch branches, edit settings or regenerate either parent from the comparison command.

```console
python scripts/visualtest/cli.py compare documentation/visualtest/evidence/preview-a documentation/visualtest/evidence/preview-b --allow-change code --output documentation/visualtest/evidence/delta-ab
```

```mermaid
flowchart TD
    A[Before index and tile hashes] --> G{Compatible grids and units?}
    B[After index and tile hashes] --> G
    G -->|No| R[Explain incompatibility]
    G -->|Yes| I[Compare settings, code and source identity]
    I --> M[Join valid samples by coordinate]
    M --> D[Signed deltas and category transitions]
    M --> U[Missing and degraded coverage]
    D --> F[Rank and map connected changes]
    U --> F
```

## Implementation

1. Verify both bundles, resolve dictionary IDs, and report differences in projection, zoom, extents, origin, spacing, sampling semantics, units and field policies. Reject spatially incompatible grids. Different tile partitions on one grid are fine. Compare optional fields only where both exist. Never resize images to make a pair match.
2. Add a preview-specific identity check, borrowing [byte and pack comparison](../../scripts/visualtest/lib/bundle_identity.py). Preserve the existing `analyze --compare-run` controls. Default to equal inputs. Accept repeatable `--allow-change code` or an exact settings path such as `--allow-change preset.terrain_fixes` relative to the resolved biome source. Report both values and every unexpected difference. Check effective settings, seed, pack contents beyond allowed edits, data resources and actual geographic bytes, including OSM regions. Changed code does not implicitly allow changed inputs. Record presentation differences separately.
3. Give the comparison an explicit classification. `controlled` requires matching evidence except declared changes. `descriptive` permits aligned numeric differences with unknown or differing inputs and explains why attribution is unresolved. `incompatible` reports the blocking fields without producing aligned deltas. Provide `--require-controlled` for automation. Different input read sets require frozen-source evidence covering the union before claiming control.
4. Stream row spans in global order. Compare `after - before` for both terrain Y and effective bed Y. Calculate head deltas only where both samples have applicable water. Count new and lost water separately. Produce directional ocean-mask flips, transitions among water kinds, biome ID pairs, unchanged counts and missing/degraded support. Exclude unmatched samples from numeric denominators. Cross-check totals. A recovered missing sample is a coverage change.
5. Write `comparison.json`, lossless delta planes and transition tables, signed PNGs with a symmetric diverging scale around zero, categorical change overlays and a local report. Include input hashes, valid pair counts, change fractions, signed mean, mean absolute change, absolute percentiles, extrema and coordinates. Use four-connected changed samples per field to group regions across tile boundaries. Give each region a stable ID, bounding box, size, peak and representative coordinate. Rank deterministically with a documented tie-break. Expose these to [09](09-map-viewer.md) and [11](11-agent-analysis.md).

For automation, exit 0 after a successful controlled or explicitly labelled descriptive comparison, 1 for invalid input or execution failure, and 2 for incompatible grids or an unmet `--require-controlled` request. Preserve a machine-readable explanation for each mismatch. A successful comparison can contain many terrain changes. [Explicit checks](11-agent-analysis.md) decide whether those changes violate a stated expectation.

## Acceptance

Use a hand-computable fixture with four paired heights changing by −2, 0, +1 and +5 and a fifth sample missing on one side. Expect three changes among four pairs, signed mean +1, mean absolute change 2 and one excluded. Add a dry-to-wet change, a lost ocean sample, a biome dictionary reorder and a region spanning a seam. Reversing inputs reverses signs and transition directions. Changing only the palette yields zero numeric changes.

Test a missing layer, changed source bytes, unverified inputs, zoom mismatch, accidental seed change and an explicit terrain-fix edit. A strict run must reject uncontrolled comparisons. Retain both parents unmodified, including on failure. Validate one known local change with the reviewer by linking the largest component to its original numeric rows.
