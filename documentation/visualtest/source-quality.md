# Source quality and recovery evidence

Every new Java preview retains the inputs actually demanded by its production
samplers. Select `--layers quality` for a coverage map and `--source-provenance`
when individual recovery decisions need examination. Neither starts Minecraft
or creates a world.

```console
python scripts/visualtest/cli.py preview --scenario gibraltar-z10-vanilla --layers quality --source-provenance --output documentation/visualtest/evidence/quality-a
python scripts/visualtest/cli.py render documentation/visualtest/evidence/quality-a --layers quality --output documentation/visualtest/evidence/quality-render-a
```

Open `report.html`, then `images/quality.html`. Coverage distinguishes **valid**,
**degraded**, **unavailable**, **outside coverage** and **pending**. Degraded
samples have valid model heights, but enabled water inputs may be unavailable,
contain an unknown pixel, or leave snapshot halo/lake support incomplete.
Disabled inland water remains explicit and requires no water inputs. Observed
outside coverage uses `columnValid: 2`; older bundles with only code zero keep
their unavailable interpretation. Pending applies to absent adjoining tiles in
the shared renderer; public production still handles one bounded tile.

The separate recovery overlay classifies only successful replay observations.
It distinguishes configured recovery that preserved an input, OSM shallow
channels, changed elevations with an applied recovery, and other examined
decisions. Configuration and batch identity alone never classify a sample.
Unexamined, failed and insufficiently supported decisions remain transparent.
Coverage and recovery have separate legends and counts. Click a sample for its
coordinates, original support flags, replay values and exact record link. The
dataset list links each inventory entry. Offline renders retain portable decoded
record copies with original paths and hashes identifying their source receipts.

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
execution must reuse those indexes. Regional execution/resume remains plan 08.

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
