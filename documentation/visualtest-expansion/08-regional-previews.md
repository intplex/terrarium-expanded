# 08 · Resumable regional previews

**Status** — Proposed. Requires [03](03-java-preview.md). Read the [handoff index](README.md), [contract](contract.md) and [regional survey guide](../visualtest/surveys.md).

## Outcome

Run a large geographic preview in bounded batches. Reuse one JVM and shared production caches per batch. Show the projected workload and gaps before spending hours on a region. Large output dimensions and large generation footprints are separate concerns.

## Proposed workflow

```console
python scripts/visualtest/cli.py preview --preset canadian-arctic --zoom 8 --blocks-per-pixel 8 --layers topography,water,biomes --plan-only --output documentation/visualtest/evidence/arctic-preview
python scripts/visualtest/cli.py preview --resume documentation/visualtest/evidence/arctic-preview --max-tiles 1
```

The first command only plans. Measure the pilot before choosing another budget. The same interface accepts `--bounds WEST SOUTH EAST NORTH` or `--block-bounds X0 Z0 X1 Z1`. The geographic preset specifies an area. The Earth scenario specifies generation settings.

```mermaid
flowchart TD
    P[Immutable plan] --> L[Lock and verify existing receipts]
    L --> B[Select up to N pending tiles]
    B --> J[One JVM per profile and batch]
    J --> T[Process and verify one tile]
    T -->|Verified| I[Publish index and coverage]
    T -->|Failed| F[Preserve attempt and return failure]
    I -->|More in budget| T
    I -->|Batch complete| R[Release lock and report gaps]
    R -->|Resume| L
```

## Implementation

1. Reuse projection, preset extents, immutable hashing and template validation from [survey planning](../../scripts/visualtest/lib/survey_plan.py). Keep a separate preview plan kind. Choose exactly one area selector or inherit the scenario region. Default to the survey's vanilla server-earth template for area-only requests. Inherit zoom from the scenario unless explicitly selected. Restrict zoom edits to editable templates. Record any override. Preserve one effective preset across all tiles, including spawn. Never manufacture a world per tile.
2. Plan a single global grid. Use 512-block tile edges by default, multiples of 16 within the [survey limits](../visualtest/surveys.md). Assign each retained sample to exactly one owner. Clip boundary tiles. Do not create tasks with zero selected samples. Preserve per-tile global row and column ranges. Keep coverage gaps explicit. Use the existing 4,096-tile planning and 16,777,216-pixel overview limits initially. Explain how to change resolution or split a job when exceeded.
3. Show projected columns, retained sample count, touched 16×16 snapshots, tile count, memory estimate and encoded-size estimate with assumptions. Planning must not download geographic tiles. An oversized request without an explicit batch budget must not launch the entire region. Default to at most one tile on execution. Check strictly positive `--max-tiles` and bounded `--workers`.
4. Group adjacent work for cache locality. Reuse the JVM, limit in-flight snapshots and write planes incrementally. Respect production I/O limits and timeouts. Snapshot construction still reads a neighbourhood even at coarse spacing. Do not skip production refinement to accelerate a map. Stitch verified numeric grids with a one-sample border for shaded relief. Never count border reads twice.
5. Follow [survey execution](../../scripts/visualtest/lib/survey_run.py) for exclusive ownership and attempt retention. Resume only matching settings, production code, sampling semantics, resources and compatible source identity. Reject mixed input versions when detected. Skip verified receipts. Preserve failed or interrupted attempts, retry under fresh IDs with explicit retry options, and reject concurrent writers. Keep earlier complete tiles after an interrupted JVM. Publish partial overviews with visible holes and machine-readable coverage.

## Acceptance

- Compare a single scene against the same scene split into four tiles. Test negative coordinates, unaligned edges, spacing larger than a tile, varying worker counts, reversed order and resumed execution. Compare decoded grids and completed image seams.
- Simulate termination between payload and receipt publication, a stale owner, concurrent resume, a corrupt plane and a changed profile. No completed tile may be silently overwritten.
- Plan the Arctic example. Reconcile the requested and aligned bounds with the existing survey's documented 1,846 × 1,882 overview, explaining any edge differences. Execute one pilot. Record startup and steady work separately, elapsed time, peak heap, cache hits, downloaded bytes, snapshot counts and retained size. Compare cold and warm caches and a matched small Squaremap case if available. Do not extrapolate speed solely from pixel count.
