# Water placement observations

`verify --water-placement` compares mapped surface-water candidates with actual
blocks at one recorded tick in a fresh dedicated server. Start from a retained
preview and select an explicit half-open interior:

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -16 -16 16 16 --water-placement --output documentation/visualtest/evidence/placed-water-a
```

The [verification runner](minecraft-verification.md) validates the retained
settings, supported Minecraft profile, bounds and existing accepted EULA before
launch. This flag needs no display or graphical client. It observes only the
primary world when combined with the paired aquifer experiment. On its own it
adds one snapshot, with no control world, interval wait or timed second
observation. Every probe defaults off.

## Observation and reference phases

Actual block reads run at `server-post-tick-after-full-v1` on the server thread,
with the requested FULL chunks ticketed. The snapshot retains build limits,
server tick and game time. Column evidence includes surface class, measured
ground, water top, contiguous water bottom, observed floor, ice and full-height
fluid intervals. Fluid ID, source state, amount and waterlogging remain
distinct. The actual mapped-bed cell and supporting face supply physical
context where observed; missing support remains unknown.

The lossless intervals read the actual `WATERLOGGED` property. Aquatic plants
without that property, such as seagrass, remain embedded water. The original
`WorldDiagnostics` column scan is retained with its established broader
non-plain-water cover convention; its historical waterlogged-cover summaries
are distinct from the interval-based `waterloggedCells` count.

Full-resolution production references come from the same sampling boundary as
`TerrainInvestigationEvidence`, with phase
`water-placement-model-reference-v1`, candidate policy `mapped-water-band-v1`
and observation policy `water-placement-v1`.
These later references are not a trace of original world-generation decisions.
The original preview is another retained observation: it joins only where the
preview actually sampled an X/Z coordinate. Coarse gaps, invalid samples and
missing regional tiles remain unmatched, even when the server measures every
selected block column.

Read the profile, generation version, reference policy and consumed-source
identity comparisons before attributing a difference across phases. Changed
or unavailable reference identity leaves attribution unresolved while keeping
the measured blocks and mapped values. Matching numeric values alone cannot
establish identical source bytes. See [source quality](source-quality.md) and
the [clock semantics](artifacts.md).

Production currently supplies no independent generation-version identifier.
The capture records `generationVersion: null` with that reason; the
`generationVersion` comparison therefore remains `unresolved`, and so does the
overall attribution status even when the recorded profile, policies, values
and observed source keys match. Retained code identity and the resolved profile
remain available without filling that missing identity.

## Candidate bands and counts

The normal mapped band is the half-open interval
`[effectiveSolidTopY + 1, mappedWaterSurfaceY + 1)`, clipped to the dimension's
build limits and evaluated using the shared production water policy. An ocean
classification alone does not create an eligible water band. A rejected,
absent or out-of-range candidate stays distinct from a dry observation and
from unknown support.

`expectedWetCells` counts the full eligible band. Missing columns and unknown
model support are excluded from that aggregate; gaps within an eligible band
remain `unobservedCandidateCells`. The exact accounting is:

| Measure | Meaning |
| --- | --- |
| `expectedWetCells` | `observedCandidateCells + unobservedCandidateCells`. |
| `observedCandidateCells` | `plainWaterCells + waterloggedCells + embeddedWaterCells + iceCells + otherFluidCells + absentCells`. |
| `plainWaterCells` | Water fluid in a `minecraft:water` block, excluding waterlogging; source and flowing counts partition this measure. |
| `waterloggedCells` | Water fluid with the observed waterlogging property. |
| `embeddedWaterCells` | Water fluid in another block without the waterlogging property. |
| `iceCells` | Observed ice in the candidate band. |
| `otherFluidCells` | A fluid other than water in the candidate band. |
| `absentCells` | Observed candidates with neither water fluid, another fluid nor ice; includes air and dry solid blocks. |
| `absentPlainWaterCells` | `observedCandidateCells - plainWaterCells`; includes waterlogging, embedded water, ice and other fluids as separately reported substitutes. |

Source and flowing plain water both count as wet. Observed gaps never count as
dry cells or plain-water substitutes. For example, bed 59 and mapped head 62
produce candidates at Y=60, 61 and 62. If two cells contain plain water and the
third contains air, `expectedWetCells` is three, `plainWaterCells` is two and
both absent measures are one. Replacing that air cell with a waterlogged plant
keeps `absentPlainWaterCells` at one but makes `absentCells` zero and
`waterloggedCells` one.

Each measured column receives one agreement category. Missing observations use
`unobserved`; missing mapped values or incomplete model water data use
`unknown-model-support`; a supported model without a band uses `no-candidate`.
For eligible bands, precedence is `unobserved` for any candidate gap, then
`other-fluid`, `ice-covered`, `waterlogged`, `embedded-water`, `missing-water`,
`flowing-water`, and finally `open-water`. Each of these categories is selected
when its corresponding band count is nonzero; all component counts remain
available when several kinds occur in the same column. Physical `bedSupport`
is recorded independently as `upper-face-full`, `open-or-partial-face` or
`unknown`; an unknown collision face does not erase an otherwise supported
model band.

`belowBandWaterCells` and `aboveBandWaterCells` count observed plain water
outside eligible bands. `waterWithoutCandidateCells` counts observed plain
water in supported columns without a candidate.

Water below a mapped band can represent a legitimate submerged shaft, isolated
bed infill or cave water. Its presence alone is not a defect. An open observed
bed and a dry mapped band describe the snapshot geometry; they cannot establish
when drainage occurred or its cause. A one-cell restored bed records the actual
bed block and its support without claiming that the restoration pass ran.

## Bounds and retained evidence

Preflight limits capture to **16,384 scored columns** and **1,048,576 full-height
voxels**. It budgets one snapshot using
`voxels * 192 + columns * 2048` estimated bytes, with a **512 MiB** limit.
Compressed capture is limited to **64 MiB** and decoded capture to **256 MiB**.
The scored interior supplies measurement denominators; the declared generation
halo is context. The exact request and cost remain in
`inputs/verification-request.json` and `verification.json`.

The publication under `probes/water-placement/` contains:

| Path | Contents |
| --- | --- |
| `result.json` | Probe outcome, clocks, identity comparisons, denominators, coordinate observations, top water pairs and hashed evidence links. |
| `columns.json.gz` | Byte-preserved original full-height intervals, model values and column scans. |
| `joined-columns.json.gz` | Lossless derived rows with band counts, support, water tops, agreement and exact original-preview joins. |
| `agreement.png`, `agreement.json` | Categorical map plus its exact row-major values and color legend. |
| `water-top-delta.png`, `water-top-delta.json` | Signed actual-minus-mapped water-top map plus exact nullable values and symmetric scale. |
| `transects.json` | Up to three fixed-Z rows selected from the highest-ranked water-top pairs, or the first scored row when no pair applies. |
| `report.html` | Offline maps, count summary, evidence links and suggested follow-ups. |

Native images use one pixel per scored column, east right and south down. The
actual top is the highest observed plain-water cell in the full column;
waterlogging and embedded water do not supply that top. A delta requires an
eligible band, a plain-water top and complete full-height observation. Positive
actual-minus-mapped values are blue, negative values orange, zero gray and
unavailable values purple. Applicable water-top pairs are ranked by absolute
delta, then Z and X, retaining at most 16 examples, including zero deltas when
they qualify. These are observations rather than automatic defects.

`measuredColumns` and `matchedPreviewSamples` have separate denominators.
`comparablePreviewSamples` requires at least one valid model field at the
matched coordinate; `changedPreviewSamples` counts retained model-field
differences at those exact joined coordinates. Missing samples remain
unmatched. A complete observation may still have unresolved attribution or
unknown model support; completion does not certify water placement as correct.

`result.json` keeps its coordinate observations compact. Each measured column
has scalar query values and `details.joinedColumnIndex`, a zero-based index into
the row-major `columns` array in `joined-columns.json.gz`.
`details.originalPreviewMatched` reports whether the exact original-preview
join exists. Full band counts, states, original scans and preview differences
remain in that lossless joined row; inspection does not duplicate them into
every query response. Completely missing columns are omitted from query
observations and remain missing in reader coverage, while their explicit
`unobserved` rows remain in the joined artifact and categorical map.

The original producer files under each retained world's
`verification/water-placement/` are `columns.json.gz`, `source-inventory.json`
and `model-source-inventory.json`. The generation inventory is frozen before
any initial probe samples model references; the later model inventory has its
own conservative scope. Hashes pin the published copies.
Full-height intervals are ascending and half open, including explicit dry and
air states. They retain block registry ID and state, nullable fluid ID, source
state, amount, waterlogging, nullable falling state, ice, and nullable upper-face
and full-collision observations. `mappedBed` and `belowMappedBed` retain actual
states at the mapped bed and one cell below, or null outside build limits.
These physical observations describe the snapshot, rather than proving which
generation pass placed a block.

The retained publication supports offline coordinate lookup:

```console
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/placed-water-a --probe water-placement --at -16 -16
```

Inspection reads evidence without launching a server or filling missing data.
The report links [cave geometry](cave-drainage.md) and
[timed fluid observations](fluid-updates.md) as possible follow-ups; those probes
run only when explicitly selected. A single snapshot cannot establish the
original placement instant, causal history or long-term equilibrium. Later
Squaremap and saved-world epochs remain separate.

See [plan 18's verification status](../visualtest-expansion/18-water-placement.md#implementation-verification--2026-12-26)
for automated acceptance, measured generated-world evidence and environment
limits. CI fixture coverage is separate from generated-world acceptance.
