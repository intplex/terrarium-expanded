# 12 · Opt-in Minecraft verification runner

**Status** — Proposed. Requires [headless Squaremap](01-headless-squaremap.md) and [Java preview](03-java-preview.md). Read the [handoff index](README.md) and [contract](contract.md). Use a synthetic probe for lifecycle tests, then [18](18-water-placement.md) for the first integrated run.

## Outcome

Let a reviewer pick a small rectangle from a preview and request specific measurements in real Minecraft. Keep the cost visible. `preview`, `render`, `compare`, `inspect` and `parity` must never start a world, even when data is missing. Existing `run` and `survey` retain their own generation and diagnostic behaviour.

## Proposed interface

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --water-placement --fluid-ticks 100 --output documentation/visualtest/evidence/check-a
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

1. Validate the parent index and original inputs. Require the half-open selection within the parent footprint. Apply [RegionBounds](../../fabric/src/gametest/java/com/github/intplex/visualtest/RegionBounds.java) limits of 512 blocks per axis and a declared halo. Let probes impose smaller, documented memory or tick limits. Print scored columns, requested chunks including halo, expected world count and tick budget. Explain additional spawn and dependency generation. Missing preview samples stay unmatched.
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
