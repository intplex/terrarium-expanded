# 17 · Fluid updates

**Status** Proposed. Read the [handoff index](README.md) and implement the
[verification runner](12-minecraft-verification.md) first.

## Goal

Where did water or lava change during a known interval of ordinary Minecraft
simulation? Capture two observations in the same fresh server world. This probe works
independently of cave analysis and water placement checks.

Proposed invocation for a preview containing these columns

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --fluid-ticks 100 --output documentation/visualtest/evidence/fluids-a
```

`--fluid-ticks N` counts elapsed server ticks. A scheduled fluid may update zero or many times
during that interval. The starting observation may already include flow since chunk
generation.

```mermaid
sequenceDiagram
    participant R as Verification runner
    participant S as Dedicated server
    participant A as Offline analysis
    R->>S: Retain tickets and verify ticking coverage
    S->>A: Initial snapshot at end of tick T
    loop N ordinary server ticks
        S->>S: Track per-chunk ticking eligibility
    end
    S->>A: Final snapshot at end of tick T + N
    S->>R: Release probe resources
    A->>R: Coordinate changes and coverage
```

## Implementation

1. Reject zero, negative, fractional, overflowing and over-budget values before
   launch. Document the maximum and account for the requested interval in server tick
   and launcher wall-clock deadlines. Limit capture to the selected interior with a
   recorded halo. Preflight memory for both observations.
2. Register a test-only server tick callback. Check FULL status and block-ticking
   eligibility throughout the interval, including on a playerless server. Prevent
   automatic empty-server pauses for the disposable run. Record any interrupted
   eligibility per chunk. Keep ticket lifetimes explicit as in
   [RegionReviewGameTest](../../fabric/src/gametest/java/com/github/intplex/visualtest/RegionReviewGameTest.java).
   Never sleep on the server thread, place water, inject ticks or change tick speed.
3. Capture immutable
   [WorldDiagnostics](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java)
   fluid intervals at the same tick phase twice. Include waterlogging, fluid ID,
   source state, amount, falling property where applicable, block ID, server tick and
   game time. Hold encoding and Squaremap work outside the interval. Always unregister
   callbacks and release probe tickets on completion or failure.
4. Compare intervals offline by exact voxel position. Report newly wet, newly dry,
   flow-to-source, amount changes, fluid replacements and changes outside mapped
   bands. Keep partial coverage separate. Endpoint differences cannot establish the
   exact sequence, cause, equilibrium or absence of transient flow.

## Deliverables and acceptance

Write `probes/fluid-updates/result.json` with requested and actual tick deltas,
per-chunk coverage, transition totals, two compressed snapshots, a signed wet-cell
change map and an inspectable coordinate list. Link the
[clock semantics](../visualtest/artifacts.md). Missing snapshots or an incorrect interval
fail the measurement. Lost ticking coverage leaves affected claims unresolved.

Test one tick, an unchanged source, falling water, a newly waterlogged cell, a
wet-to-dry transition, a missed callback and shutdown mid-window. Demonstrate exact
timing without connected players. Omitting the flag must add no wait or second
snapshot.
