# Source quality and recovery evidence

Every new Java preview retains the inputs actually demanded by its production
samplers. Select `--layers quality` for a coverage map and `--source-provenance`
when individual recovery decisions need examination. Neither starts Minecraft
or creates a world.

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --layers quality --source-provenance --output documentation/visualtest/evidence/quality-a
python scripts/visualtest/cli.py render documentation/visualtest/evidence/quality-a --layers quality --map-details html --output documentation/visualtest/evidence/quality-render-a
```

Open `report.html` for the selected coverage PNG, legend, counts and the
[common map viewer](map-viewer.md). Its coordinate panel uses bounded local data
chunks and links the retained batch-scope source evidence. New previews
and offline renders default to `--map-details none`: `images/quality.json` is a
compact summary of bounds, grid, legends and coverage. It omits repeated sample
arrays, dataset records and standalone inspector pages. The original numeric planes and
consumed-input inventories remain in the verified preview bundle.

Use `--map-details html` for `images/quality.html` and `quality-records.html`,
with the decoded sample and record data embedded for offline inspection; its JSON
sidecar remains compact. `--map-details json` instead writes the full decoded map
JSON without inspector pages, while `all` writes both detailed copies. See the
[map detail settings](java-preview.md#choose-map-detail-output). `--layers none`
disables all map outputs while retaining base planes and consumed-input evidence.
`--source-provenance` independently controls whether the producer performs the
additional recovery replay.

Coverage distinguishes **valid**,
**degraded**, **unavailable**, **outside coverage** and **pending**. Degraded
samples have valid model heights, but enabled water inputs may be unavailable,
contain an unknown pixel, or leave snapshot halo/lake support incomplete.
Disabled inland water remains explicit and requires no water inputs. Observed
outside coverage uses `columnValid: 2`; older bundles with only code zero keep
their unavailable interpretation. Pending applies to absent adjoining tiles in
[regional previews](regional-previews.md) as well as offline regional renders.

The separate recovery overlay classifies only successful replay observations.
It distinguishes configured recovery that preserved an input, OSM shallow
channels, changed elevations with an applied recovery, and other examined
decisions. Configuration and batch identity alone never classify a sample.
Unexamined, failed and insufficiently supported decisions remain transparent.
Coverage and recovery have separate legends and counts. Selecting the quality
layer generates `quality-recovery.png` when classified replay decisions are
available, independently of coordinate inspector generation. With `html` or
`all` details, click a sample for its coordinates, original support flags, replay
values and exact record link. The inspector's dataset list links each inventory
entry. Those requested inspector pages retain portable decoded record copies
with original paths and hashes identifying their source receipts. Compact output
does not duplicate those records; they remain in the verified parent evidence.

## Consumed input identity

`inputs/source-quality.json` references separate phases:

| Record | Meaning |
| --- | --- |
| `generation-source-inventory.json` | Demanded inputs for original numeric and requested biome sampling |
| `replay-source-inventory.json` | Optional additional reads and cache hits during replay |
| `source-provenance.json` | Optional outcome for every selected replay coordinate |

Inventories cover terrain, supplemental depth tiles, coastline mask regions,
surface water, ecoregions, temperature, mapping CSVs and recovery/configuration
resources when consumed. Keys contain dataset, normalized provider, source zoom
and tile/resource address. Resource zoom is `-1`. Provider identities remove
credentials, queries and fragments; exact scenario/preset archives still retain
the original supplied settings. Each key keeps decoder-input SHA-256 values,
byte lengths, origins and outcomes. Disk and memory hits retain the identity of
their decoded values. Rejected decoder bytes, missing tiles and changed bytes
under one key remain visible.

Scope is **conservative batch**, including shared snapshots, halo samples and
lake lookups. It cannot attribute inputs to individual retained samples.
`stableBatchIdentity` requires exactly one version and only successful identified
outcomes for every key; empty inventories are not stable. Matching stable
inventories describe only the observed batch. Code hashes remain separate in
the frozen plan. Hashes verify a later copy; they cannot reconstruct source
bytes. Keep optional frozen input fixtures under the ignored evidence area.

`input-inventory.json.retainedRuntimeInputs` separately inventories files retained
after all sampling, including replay. It must not replace generation consumption
evidence. Required elevation failure leaves the worker failed without a complete
tile or published preview index; partial input evidence remains inspectable.

## Bounded replay

The immutable request and plan retain `provenanceSampling`: parent grid, strides,
sample indexes and exact X/Z coordinates. Policy `retained-grid-stride-v1` uses
`ceil(width/64)` and `ceil(height/64)` strides on the original retained grid,
selecting at most **4,096** points across the plan. Selection occurs once; divided
execution must reuse those indexes. Regional maps and resume are available, but
regional `--source-provenance` is explicitly unsupported; use a bounded
single-scene preview for replay so the sampling cap is not reset at tile edges.

Each point retains a production `TerrainSampleProvenance` or its error. The phase
is **`preview-replay`**, with its own clock and input inventory. Raw/effective
metres, sampled Y, source pixels/hashes, seam adjustment, recovery reasons and
observed water-pixel uncertainty remain distinct from refined numeric planes.
The sampler precedes snapshot refinement in the algorithm, even when replay
executes later. It cannot certify original generation decisions. Failed replay
supplies no successful decision; its component is partial or failed while the
original base sampling outcome remains separate.

Without `--source-provenance`, the worker performs no replay reads. Gameplay
installs no observer and allocates no provenance traces. The collector, replay
worker and fixtures stay outside distributed mod JARs. Generated-world replay
keeps its original `post-generation-production-replay` phase.

The Python reader verifies receipt chains, input versions, phase, counts, frozen
grid and replay values before exposing quality to renderers. Historical bundles
remain readable: quality uses retained base planes and labels absent input
identity and decision records unobserved.
