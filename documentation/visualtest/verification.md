# Minecraft verification

`verify` selects actual block measurements in fresh headless Fabric servers from
a retained preview. Every probe defaults off. It needs the supported runtime,
Java, geographic input access and an **existing accepted EULA**; no display,
GPU, Xvfb or client is required. Read the [setup](README.md) first.

```console
python scripts/visualtest/cli.py status
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -16 -16 16 16 --halo-chunks 1 --water-placement --output documentation/visualtest/evidence/verified-a
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/verified-a --probe water-placement --at -1 0
```

Substitute bounds inside your preview. The output must be new. Select at least
one installed probe; empty/unsupported selections and graphical arguments reject
before launch. Combining probes shares the primary world's initial observation.
Only aquifers adds a second sequential control world.

| Flag / probe ID | Observation |
| --- | --- |
| `--water-placement` / `water-placement` | Mapped water bands versus actual blocks at one tick |
| `--caves` / `caves` | Captured voxel geometry and bounded drainage paths |
| `--aquifers` / `aquifers` | Enabled-minus-disabled fluid states in two worlds |
| `--vegetation` / `vegetation` | Placed plant categories and ground-relative canopy |
| `--structures` / `structures` | Actual deduplicated starts and crossing boxes |
| `--fluid-ticks N` / `fluid-updates` | Two fluid snapshots across 1–1,200 ordinary elapsed ticks |

## Inputs, budgets and lifecycle

The runner verifies parent index/receipt chains, settings, seed, resource bytes,
ordered packs and numeric planes. Complete scenes and partial regional previews
are accepted when required retained inputs exist. Unsupported integrations/packs,
changed starter bytes and missing effective defaults reject before world creation.
Derived presets materialize retained defaults and preserve generation switches,
dimension, seed and structure/village settings. Original parent inputs are copied
under `inputs/parent/` with hashes; the parent is never modified.

Selections are nonempty half-open rectangles inside the parent, at most 512 blocks
per axis. `--halo-chunks` is 0–8, default two. Preflight prints scored columns,
requested chunks, expected worlds, ticks and probe budgets. Individual limits
below are stricter than the outer rectangle limit. The runner rejects oversized
requests and never silently shrinks coverage. Spawn/dependency generation can add
chunks beyond that estimate. Halo context does not enter scored denominators.

| Probe | Principal capture limits |
| --- | --- |
| Caves | Full chunk-aligned interior plus halo: 4,194,304 voxels; 128 MiB queue estimate; 320 MiB decoded / 128 MiB compressed volume |
| Aquifers | 16,384 interior columns, 4,194,304 scored voxels, build height ≤4,096; 256 MiB decoded / 64 MiB compressed per capture |
| Vegetation | 16,384 columns, 4,194,304 full-height reads; 256 MiB decoded / 64 MiB compressed; derived coordinate result ≤32 MiB |
| Timed fluids | 16,384 columns, 1,048,576 voxels per endpoint; both snapshots budgeted together |
| Water placement | 16,384 columns, 1,048,576 voxels; 512 MiB estimated snapshot, 256 MiB decoded / 64 MiB compressed |

These are capture/output bounds, not total Minecraft/Python RAM guarantees.
Cost and exact byte estimates remain in `inputs/verification-request.json`.
Input audit staging is limited to 64 MiB/4,096 files; each world's retained
producer evidence to 256 MiB/4,096 files. Budget failure preserves available
producer evidence and owned runtimes for investigation.

Selected observers snapshot on the server thread at
`server-post-tick-after-full-v1`, after ordinary tick work with required FULL
chunks and held generation tickets. Immutable observations precede encoding,
Squaremap, save and shutdown; those later phases have separate clocks. Settings,
FULL footprint, resource identity, save and normal process exit are checked.
Errors, incomplete scientific evidence and later lifecycle failures remain
nonzero even when some observations survived.

Verified retained configuration is staged before startup. Source generation
inventories freeze before later supporting model reads; each retains a separate
scope/clock. Resource comparisons report matched/different/unavailable. Fresh
geographic reads or matching values alone do not prove identical original input
bytes. Coarse/missing preview positions remain unmatched even when the server
measures every selected column.

## Water placement

One snapshot joins full-height fluid intervals, column surfaces, actual mapped-bed
support and full-resolution production model references. Original preview values
join only at their exact sampled X/Z. Model references are a later phase, not a
trace of original generation. Production has no independent generation-version
ID; its recorded null keeps overall attribution unresolved.

Eligible candidate cells occupy
`[effectiveSolidTopY + 1, mappedWaterSurfaceY + 1)`, clipped to build bounds under
the shared water policy. Counts partition observed candidates into plain water,
waterlogged water, embedded water, ice, other fluid and dry/absent cells.
`expectedWetCells = observedCandidateCells + unobservedCandidateCells`;
gaps never count as dry. `absentPlainWaterCells` includes every observed non-plain
substitute, while `absentCells` counts only dry candidates. Source/flowing states
remain separate. Waterlogging reads the actual property; plants containing water
without it count as embedded water, distinct from legacy diagnostic cover rules.

Agreement categories preserve unobserved, unknown-model-support and no-candidate
before observed substitutions/missing/flowing/open water. Physical bed support is
independent. Water below a band may be legitimate shaft, infill or cave water;
its presence alone is no defect. The top delta is highest actual **plain-water**
Y minus eligible mapped head, requiring complete full-height observation.

`probes/water-placement/` retains `columns.json.gz`, `joined-columns.json.gz`,
`result.json`, agreement/top-delta maps and up to three selected transects.
Coordinate details reference `joinedColumnIndex` instead of duplicating full rows.
Measured columns, matched preview samples and comparable/changed samples have
separate denominators. One snapshot cannot establish drainage history or flow.

## Cave geometry

Capture retains full-height block/state/fluid/collision runs over the declared
chunk footprint and production bed/head references. Searches traverse face-adjacent
air/plain water with empty collision; waterlogged blocks, other fluids and
ambiguous collision shapes do not become passable water.

A source starts above an observed mapped bed with a known head, continuous plain
source-water support and collision-free air above the surface. Paths carry an
admissible water head, respect local ceilings and lower it at lower mapped water
surfaces. A reported route crosses an observed mapped bed opening and reaches a
cavity below it. Every emitted route replays against retained voxels; coordinates,
head limits and chunk-plane crossings remain evidence.

Outcomes distinguish empty candidates, routes observed, no route within bounds
and incomplete search. Missing neighbors, volume edges, ambiguity and exhausted
budgets remain explicit. A bounded negative result cannot certify containment;
geometry cannot establish actual flow or loss over time. `probes/caves/` retains
result/paths, a representative cross-section and hashed original volume evidence.

## Paired aquifers

The primary keeps the preview profile; the control inverts only
`generation.aquifers`. Lava flag, caves, inland water, structures, seed, bounds,
halo and request order stay fixed. Other probes run only on the primary.
Effective modes are `off`, `water_only`, `water_and_lava`; disabling aquifers
keeps the configured lava flag and does not imply dry cavities.

All signed differences are **enabled minus disabled**, regardless of primary
direction. Each world snapshots full-height half-open fluid intervals at the
same phase. Comparison intersects observed coverage and reports exact changed
spans with water/lava/source/flowing/waterlogged properties above/at/below mapped
bed. Properties may overlap. Missing columns/intervals are excluded, not dry.
Source, preset, ordered pack, resource/runtime and FULL-footprint comparisons must
support control; missing identity prevents attribution. Only a verified development
common-container pack ID receives bounded canonicalization.

`attempts/primary/`, `attempts/control/` and `inputs/aquifer-patch.json` retain
both original worlds and the intended edit; `probes/aquifers/` holds transitions
and signed maps. Chunk clocks do not certify identical fluid age or generation
history, and snapshots cannot identify the pass that placed surviving water.

## Vegetation and structures

Vegetation scans each scored column once from build ceiling down, joining accepted
ground, visible cover and biome/sample Y. Categories retain all matching leaf,
woody, flower, sapling and explicit plant memberships with counts/highest IDs;
map precedence never erases overlaps. Only plants strictly above known ground
enter totals. Canopy height is highest leaf minus accepted ground. Bare known
ground enters the leaf-cover denominator; unknown ground does not. Zero eligible
columns gives a null ratio. These metrics do not identify individual trees or
placement origin. `probes/vegetation/` retains original rows, cover/canopy maps
and legends.

Structures read valid existing starts from FULL interior/halo chunks without extra
loads. Deduplicate by registry ID and start chunk; conflicting duplicates fail.
Census counts start chunk **origins inside half-open scored bounds**. Independently,
inclusive boxes crossing the scored rectangle remain visible. Halo origins are
same-type neighbor candidates even when their boxes do not cross; missing outside
starts can shorten distances, so retain edge censoring. One start is no density
distribution. `verify --structures` observes retained generation settings; unlike
`run --structures on|off|scenario`, it does not enable structures. A complete empty
census has no sparse point records. `probes/structures/` retains starts,
configuration, counts, neighbor evidence and overlay.

## Timed fluids

Snapshots at end ticks T and T+N use ordinary server simulation, zero connected
players, no placed fluids, injected updates or tick-speed changes. Automatic
empty-server pausing is disabled. Tickets retain FULL/block-ticking eligibility
through every callback; radius-one ticking tickets can add a one-chunk FULL ring
beyond the recorded halo. Endpoints and every intervening callback are audited.
Missed snapshots or wrong deltas fail; interrupted chunks leave transitions
unresolved. Tickets/callbacks release on completion or failure.

Exact X/Y/Z comparisons retain wetting/drying, source/flow changes, amount,
falling, fluid replacement, waterlogging and changes outside supported mapped
bands. Categories may overlap. The map is final minus initial wet cells per
column; zero net change can conceal equal wetting/drying or replacements.
`probes/fluid-updates/` retains both immutable snapshots, coverage, transitions
and signed maps. Elapsed ticks do not count individual fluid updates, and
endpoints cannot reveal transient history, cause or equilibrium.

## Retain and interpret

Open `report.html`, then `verification.json` for cost, parent hashes, world/probe
outcomes and linked evidence. `status.json` journals partial/terminal progress.
`probes/<id>/result.json` exists only for selected probes; unrequested outcomes
remain `not-requested`. Original producer receipts/config/logs appear under
`worlds/<run-id>/`. Compact publication omits saved world regions, parent numeric
planes and mutable source-cache bytes; runtime paths under build may disappear.
Retain the independent verification bundle in ignored `evidence/`, and export
closed runtimes separately when full saves are needed.

Read [validation scope](architecture.md#validation-scope) before promoting fixture
coverage or a bounded Windows pilot to runtime acceptance. Linux generated-world
acceptance remains pending. All offline `inspect --probe` operations read existing
evidence and never launch missing measurements.
