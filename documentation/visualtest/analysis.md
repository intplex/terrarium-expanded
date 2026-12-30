# Offline analysis

`inspect`, `compare` and `parity` read retained evidence with Python alone. They
start no Java or Minecraft process, download no geographic data and never fill
missing evidence by dispatching a producer. Derived output directories must be
new and separate from their parents. Preserve parent IDs, hashes and outcomes.

## Query retained samples

```console
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --at -1 0
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --transect -24 0 23 0 --fields terrainY,effectiveSolidTopY,mappedWaterSurfaceY
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/preview-a --block-bounds -24 -16 24 16 --limit 100
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/verified-a --probe water-placement --at -1 0
```

Inputs may contain `preview.json` (single/regional), `comparison.json`,
`verification.json` or `parity.json`. Receipts, policies and selected numeric
payloads are verified. The [response schema](schemas/inspection-v1.schema.json)
defines version 1. Stdout contains **one JSON object**, including invalid queries;
operational messages use stderr at both logging levels.

No selection returns summary, available fields/ranks, coverage and parent outcomes
without sample records. Point, transect and rectangle selections are mutually
exclusive. Rectangles use half-open bounds clipped to the parent. A point between
samples returns its containing cell, actual sampled X/Z and `exact: false`; it
never promotes a nearby value to an exact observation. Empty/outside selections
remain explicit. Transects visit intersected cells once in line order, excluding
cells touched only at intermediate corners. Rectangles follow Z-major/X-minor
order. Pending tiles remain missing records.

`--fields` accepts unique comma-separated known names. An absent optional field
returns null with a reason. Validity separates valid, unobserved, inapplicable
and unavailable. Read the field's units: previews carry absolute block Y;
comparisons carry `after-before` deltas and directional category transitions.
Valid model values can still have degraded source support. Seeds remain decimal
strings and integer consumers must preserve values beyond 2^53.

`--limit` is 1–1,000 (default 100). Rectangle paging reads only returned positions;
rank scans and transects have a 262,144-cell traversal budget. Full-window readers
have a 128 MiB aggregate cache budget. Continuation tokens pin the parent index,
selection, fields, page size and probe. Repeat the same query with
`--continuation TOKEN`; changed arguments or resumed parent indexes require a
new query. `--output DIR` retains `query.json`, `finding.json`, `finding.md` and
a coordinate SVG; that SVG is a diagram, not a Minecraft screenshot.

| Input | `--rank` | Selection |
| --- | --- | --- |
| Preview | `height-step` | Neighbor effective-bed changes of at least four block Y |
| Preview | `water-plateau` | Connected equal applicable mapped heads |
| Preview | `ocean-boundary` | Opposite observed ocean classifications |
| Comparison | `bed-shift` | Nonzero effective-bed deltas |
| Comparison | `ocean-flip` | Directional ocean changes |
| Comparison | `water-gain`, `water-loss` | Eligible dry-to-wet / wet-to-dry transitions |
| Comparison | `biome-transition` | Changed decoded surface biome IDs |

Ranks accept a restricting rectangle. Four-neighbor components cross tile seams
but split at missing/inapplicable support. Scores order descending, then
representative Z/X and stable ID. Leads retain eligible pair/sample denominators
and bounded suggested follow-ups. Coarse leads request finer sampling first.
Suggestions never launch Minecraft or prove a cliff, drainage or geographic error.

`--probe ID` selects only an existing retained observation. Scientific rows keep
their world ID, phase, tick/game time, outcome and evidence links; missing clocks
remain null. A missing point in an otherwise complete sparse structure census
does not establish unavailable census data. Read producer coverage and status.

## Compare before and after

```console
python scripts/visualtest/cli.py compare documentation/visualtest/evidence/preview-a documentation/visualtest/evidence/preview-b --allow-change code --output documentation/visualtest/evidence/delta-ab
python scripts/visualtest/cli.py compare documentation/visualtest/evidence/preview-a documentation/visualtest/evidence/preview-b --allow-change preset.terrain_fixes --require-controlled --output documentation/visualtest/evidence/delta-fixes
```

Complete single scenes and complete/partial regional bundles are supported.
Projection, zoom, bounds, origin, spacing, sample rule, units and sampling policies
must match. Tile partitions may differ. Images are never resized to manufacture
alignment. Optional fields compare only where both parents retain them.

Inputs default to equality. Repeat `--allow-change` for each exact intended edit:
`code` or an existing `preset.*` setting relative to the resolved Earth biome
source. Broad prefixes and unknown paths reject. Allowing code does not permit
changed seed, runtime, packs, resources or source bytes. Presentation differences
are reported separately.

| Result | Meaning | Exit |
| --- | --- | --- |
| `controlled` | Recorded inputs match except declared changes | 0 |
| `descriptive` | Aligned values, unresolved attribution | 0, or 2 with `--require-controlled` |
| `incompatible` | Grid/policy mismatch blocks aligned values | 2 |
| Invalid/corrupt input or execution failure | Unusable result | 1 |

Control needs production code, runtime, effective settings, ordered pack/resource
identities and generation consumed-input inventories. Provider URLs or a later
cache/replay are insufficient. Different read sets remain descriptive because
current inventories do not prove frozen bytes over their union. Matching stable
inventories establishes conservative batch equality only; compiled artifacts and
transitive dependency bytes are not attested. Historical attempts without pinned
startup configuration remain descriptive.

Numeric deltas are **after minus before**. Head deltas require applicable water
in both parents; wet/dry transitions have separate denominators. Coverage and
source-support transitions remain distinct from numeric changes. Summaries keep
valid, changed, unchanged and excluded counts, signed/absolute means, nearest-rank
absolute percentiles and coordinate extrema. Coarse counts measure samples.

`comparison.json` pins parents and attribution; `planes.json` links lossless
deltas/transitions/validity; CSVs retain directional counts; `regions.json`
retains four-connected changed regions and exact global row spans. Region IDs
survive parent reversal while signs/directions reverse. Maps use symmetric signed
scales and preserve gaps. The report links parent evidence and selected review
locations; a successful comparison does not approve a terrain baseline.

## Check exact model parity

```console
python scripts/visualtest/cli.py parity documentation/visualtest/evidence/preview-a --run build/visual-tests/CLOSED_RUN_ID --output documentation/visualtest/evidence/parity-a
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/parity-a --at -1 0
```

The diagnostic run must be closed and successful, with manifest,
`data/source-samples.json.gz` and `data/columns.json.gz`. Client and server
diagnostics are accepted; compact map-only exports omit the required numbers.
The scored overlap is at most 512 blocks per axis. Every retained preview point
inside it is required and joins exact integer X/Z, with no interpolation or
nearest sampling. Duplicate reference coordinates reject.

Parity requires exact equality, including applicability, for `terrainY`,
`effectiveSolidTopY`, `oceanMask`, `waterBodyKind`, `inlandWaterInterior`,
`inlandWaterY` and `mappedWaterSurfaceY`. Empty/missing/degraded support cannot
pass. Strict identity also needs matching seed, dimension, effective settings,
policies, resources, packs and shared production code, plus common frozen inputs
or matching verifiable consumed bytes. References are a **post-generation replay**,
so even controlled equality cannot prove every original placement decision.

New producers keep `common-loaded-class-canonical-v2` and raw v1 class digests.
Pinned ASM rebuilds constant-pool layout and omits verifier `StackMapTable` only;
executable instructions, signatures, annotations, debug metadata and stack/local
limits remain. Canonical bytes are hashed, never executed. Compare like policies;
readers never upgrade historical hashes.

Placement stays independent: measured ground minus bed, visible cover, actual
water top minus mapped head and optional biome at recorded Y describe blocks at
their observation epoch. Trees, structures, carving/freezing and ticks can change
them without changing model parity. `parity.json` retains both outcomes and
identity reasons; lossless JSONL observations support exact offline queries.
Streams are bounded to 262,144 records, 512 MiB decoded and 1 MiB per row;
diagnostic inputs stream with a 2 GiB total and 4 MiB per-record/metadata cap.

Parity exits **0** only for controlled, nonempty, complete exact equality; **1**
for invalid/execution failures; **2** for incomparable/uncontrolled/incomplete
support; **3** for verified model mismatches. Keep discrepancies even when
inconclusive. A real controlled strict pass remains pending; see
[validation scope](architecture.md#validation-scope).

## Declare explicit checks

`inspect` and generated-world `analyze` default to observations. Use
`--expectations FILE --require-conclusion` for reviewed, scene-specific numeric
requirements. Read `availableMetrics` first; unavailable/unsupported or empty
support cannot pass. Checks never evaluate expressions or approve images.

```json
{
  "schemaVersion": 1,
  "description": "The selected page needs ten observed samples.",
  "checks": [{
    "id": "enough-observations",
    "metric": "query.validSamples",
    "units": "samples",
    "minSamples": 10,
    "min": 10,
    "explanation": "This review requires ten measured retained positions."
  }]
}
```

Definitions require 1–64 checks, unique lowercase/hyphen IDs, allowlisted metrics,
finite inclusive min/max and explanations. Units must match exactly;
`minSamples` defaults to one. Point/transect/rectangle metrics describe the
returned page; rank metrics describe the complete bounded selected population.
An uncontrolled descriptive comparison cannot support a conclusive check.
With a required conclusion exits are 0 passed, 2 insufficient/no checks, 3 failed;
invalid input exits 1. Findings retain the definitions and each evaluation, while
preserving parent producer failures.
