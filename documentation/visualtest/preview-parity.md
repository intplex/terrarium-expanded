# Preview parity against diagnostic references

`parity` compares saved standalone preview numbers with production source
references from a closed Minecraft diagnostic run. It uses Python alone and
reads retained evidence offline. It opens no client, server or world, invokes
no Java worker and downloads no source data.

```console
python scripts/visualtest/cli.py parity documentation/visualtest/evidence/preview-a --run build/visual-tests/CLOSED_RUN_ID --output documentation/visualtest/evidence/parity-a
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/parity-a
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/parity-a --at -1 0
```

Use an existing closed diagnostic directory with successful `results.json`
and `launch-status.json`, its manifest, `data/source-samples.json.gz` and
`data/columns.json.gz`. Existing client diagnostic runs are valid inputs;
a dedicated-server run is also supported. A compact Squaremap retention bundle
omits the numeric reference and block evidence and cannot supply this comparison.
The command explains missing inputs and never creates a replacement world.
Each result requires a new output directory. Keep retained results under the
ignored `documentation/visualtest/evidence/` directory.

## Exact model equality

The scored footprint is the intersection of the preview and diagnostic bounds.
Every retained preview point in that footprint is required. Coordinates join
by exact integer X/Z; no nearest sample or interpolation fills a gap. Preview
spacing eight therefore checks only its actual retained subset. Missing source
rows, invalid preview values and unsupported observations remain explicit.
Duplicate coordinates are invalid input.

At matched supported points these fields must be exactly equal:

| Field | Meaning |
| --- | --- |
| `terrainY` | Refined production terrain height |
| `effectiveSolidTopY` | Effective mapped bed height |
| `oceanMask` | Accepted production ocean classification |
| `waterBodyKind` | `NONE`, `LAKE` or `RIVER` |
| `inlandWaterInterior` | Production inland submersion eligibility |
| `inlandWaterY` | Applicable inland head |
| `mappedWaterSurfaceY` | Applicable combined mapped head |

Applicability is part of equality. An observed inapplicable head differs from
an applicable head; missing support differs from both. Payload bytes beneath
an inapplicable preview value do not become measurements. A numerically equal
fallback can still have degraded input support. Empty support cannot pass.

Read the identity checks alongside model counts. A strict pass requires matching
seed, active dimension, effective settings, recorded policies, relevant resources,
effective pack contents and shared production code, plus a common frozen fixture
or verifiable matching consumed-input bytes. Worker and loader tooling have their
own identities; their intentional differences are separate from production code.
Source inventory scope is conservative batch, including halo and lake lookups.
Matching a URL, seed, cache directory or Git commit alone supplies no source-byte
equality proof. Missing, changed or unstable dependencies leave the comparison
uncontrolled, with reasons retained.

New producers record `common-loaded-class-canonical-v2` for shared code. Pinned
ASM 9.9 rebuilds each class's constant-pool layout and omits only its verifier
`StackMapTable`; executable instructions, annotations, signatures, debug metadata
and stack/local limits remain part of the digest. Canonical bytes are hashed,
never executed. The exact raw class digest remains recorded separately under
`common-loaded-class-bytes-v1`. Runtime modifier and effective pack controls
remain independent of this normalization.

The reader compares v1 with v1 and v2 with v2. It never reconstructs a new policy
from historical hashes or silently upgrades old receipts. A bounded offline
comparison of the real pilot's hash-bound class artifacts found **240/240**
canonical matches, while **0/240** raw class files matched. The retained v1 pilot
remains incomparable, including its missing consumed-source proof. The experiment
is retained under `documentation/visualtest/evidence/preview-parity-20261226/code-identity-investigation/`.

Historical policies keep their recorded meanings. An unsupported historical
source-reference version is reported without relabeling it as the current
policy. Diagnostic references are a post-generation production replay, with
their own source reads and clock. Even an exact controlled replay match cannot
prove every original generation-time decision or geographic truth.

## Placement observations

Generated columns are analyzed separately. The result reports signed measured
ground minus mapped bed, visible cover height, and actual water top minus mapped
head where both exist. Optional generated biome IDs retain their recorded sample
Y. Missing ground, water or biome data stays unknown. Read cover and fluid
semantics in the [artifact guide](artifacts.md).

Tree cover, structures, carvers, freezing and elapsed fluid behavior can change
placed columns. These observations describe the recorded world epoch and do
not affect model equality. Changing only final tree cover therefore changes the
placement description while leaving model parity unchanged. A visual resemblance
between rendered maps is never the pass criterion.

## Results and CI

`parity.json` records immutable parent identities, independent model and placement
outcomes, per-field counts, matched/missing/degraded/excluded support and identity
reasons. The concise report and mismatch records retain exact locations and both
values. Lossless compressed observations support offline coordinate inspection.
Supporting files have contained relative paths and SHA-256 references.
Each observation stream is bounded to **262,144 records**, **512 MiB decoded**
and **1 MiB per JSONL row**. The scored overlap spans at most 512 blocks per
axis. Original diagnostic JSON streams are decoded incrementally with a
2 GiB cap and a 4 MiB individual JSON record/metadata cap. These are input and
output limits, rather than an estimate of Python object memory.

| Exit | Meaning |
| --- | --- |
| 0 | Complete exact model parity on controlled, nonempty support |
| 1 | Invalid input, corrupt evidence or execution/publication failure |
| 2 | Incomparable inputs, uncontrolled identity or incomplete support |
| 3 | Verified model mismatches |

Observed discrepancies remain available when the result is inconclusive. Do not
turn exit two into a passing CI check. Placement differences never turn an exact
model check into a failure. Keep the result's component outcomes when aggregating
verification jobs.

The [offline inspector](agent-analysis.md) preserves the parity producer outcome,
world ID, replay phase, evidence links and explicit clocks. A clock not recorded
by the diagnostic producer remains null. Parity inspection uses sparse exact
block coordinates in the overlap; gaps are unobserved. Its coverage also retains
the producer's retained-point denominators and original preview sampling, so a
coarse preview is never presented as full-resolution terrain support. Legacy
embedded parity fixture records remain readable.

Automated and generated-world acceptance are recorded separately in
[plan 19's verification status](../visualtest-expansion/19-preview-parity.md).
