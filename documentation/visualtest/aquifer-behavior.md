# Paired aquifer behavior

`verify --aquifers` compares actual generated fluid states in **two sequential
fresh headless Minecraft worlds**. Start with a retained production preview and
select a small rectangle. The primary keeps its resolved preset. The control
inverts only `generation.aquifers`; `generation.lava_aquifers`, caves, inland
water, structures, seed, bounds, halo and generation request order stay fixed.
No graphical client, display, GPU or Xvfb is required.

```console
python scripts/visualtest/cli.py verify PREVIEW --block-bounds -16 -16 16 16 --halo-chunks 1 --aquifers --output documentation/visualtest/evidence/aquifers-001
```

The bounds must lie inside the preview footprint. The supported Fabric
Minecraft 1.21.11 backend and an existing accepted EULA are required. See
[Minecraft verification](minecraft-verification.md) for retained-input checks,
runtime configuration, save/shutdown requirements and retention budgets.
Omitting `--aquifers` schedules no control world or aquifer capture. Combining
`--aquifers --caves` still creates two worlds; only the primary runs the cave
probe.

## Modes and attribution

The effective modes follow the production
[`EarthAquiferMode`](../../common/src/main/java/com/github/intplex/earth/terrain/EarthAquiferMode.java):

| `generation.aquifers` | `generation.lava_aquifers` | Effective mode |
| --- | --- | --- |
| false | either value | `off` |
| true | false | `water_only` |
| true | true | `water_and_lava` |

The control retains the configured lava flag even when its effective mode is
`off`. All signed differences are **enabled minus disabled**, including when
the primary has aquifers disabled. The retained expected patch documents that
single intentional input edit. Existing strict same-input run comparisons keep
their original rules.

Each world verifies its live and persisted Earth profile. Pair comparisons
check decoded presets, ordered pack identities and contents, runtime, consumed
source-byte identities, selected bounds, halo, request order and indexed FULL
coverage. An unexpected change or unavailable source match prevents a
controlled conclusion. Read each comparison and its reason; a matching seed or
matching terrain heights alone does not establish attribution. Both attempts
and their failure evidence remain retained when a world fails.

Loom can assign a new generated common-container pack ID to each development
launch. Only that ID is canonicalized, after verifying its explicit marker,
loaded-code origin and code/resource fingerprints. Other pack IDs keep their
exact comparison rules; original active and saved pack orders remain retained.

The source comparison uses a test-only `preLaunch` observer installed before
production initialization loads source resources. Its generation decoder
inventory freezes before any initial probe reads. Its conservative batch scope can include speculative or
shared decoder work; it cannot assign a source read to one column or reconstruct
all source bytes. A separate model-read inventory records supporting reference
sampling after that freeze. These records stay distinct from later cache copies
and from the preview's own source observations. An explicitly empty model
inventory is allowed when those reads use already cached snapshots and complete
generation inventories match. A missing or empty generation inventory cannot
establish a controlled comparison.

## Snapshot and interval policy

Both worlds observe the `server-post-tick-after-full-v1` phase, on the server
thread after requested chunks are FULL while their tickets remain held. Other
selected observers share this initial phase before any optional extra tick
interval. Map rendering, saving and shutdown have separate clocks.

Preflight limits capture to **16,384 interior columns**, **4,194,304 scored
voxels**, and a build height of at most **4,096**. Serialized evidence is bounded
at 64 MiB compressed and 256 MiB decoded. A selection may meet the general
512-block-per-axis verification limit and still exceed the capture budget.
Halo chunks remain part of the FULL coverage check but are excluded from
aquifer column totals. Each world incurs its own generation and capture cost.

Full-height column records retain fluid states as half-open Y intervals.
Comparison joins the same X/Z columns and intersects observed Y coverage before
computing changes. A missing column or interval is excluded and stays
unobserved; it never becomes an invented dry cell. Transitions include wet to
dry and dry to wet. Counts separate water, lava, waterlogged, flowing and source
properties; these counts can overlap. Each total is split above, at and below
the production model's bed. Model references describe intended terrain, while
fluid intervals describe blocks observed in Minecraft.

The records retain the common server tick/game time and available chunk timing.
These clocks do not certify equal fluid ticking age or identical asynchronous
generation history across worlds. Chunk inhabited time is observed, while exact
generation-completion and first-fluid-tick ages remain unavailable. Aquifers disabled still allows wet cavities:
ocean cave repair, inland submersion and subsequent flow may retain water.
Unchanged wet cells remain counted. A snapshot cannot identify the operation
that placed a surviving cell or demonstrate fluid movement over time.

## Retained output

Open `report.html` for lifecycle outcomes and evidence links, then inspect
`probes/aquifers/result.json` for both run IDs, configured/effective modes,
controlled-input comparisons, included/excluded cells, transition counts and
the timing limitations. Its evidence links retain exact changed intervals and
signed per-column maps. Positive values mean more matching fluid-property cells
with aquifers enabled; negative values mean fewer. North-up raster coordinates
use X east and Z south, one pixel per selected column. Missing data stays
explicit in numeric records; missing or partly excluded columns are transparent
in map views. Positive deltas are blue, negative red and zero white.

| Path inside the verification bundle | Contents |
| --- | --- |
| `probes/aquifers/changed-intervals.json.gz` | State palette and exact per-column changed spans, including modeled-bed relation. |
| `probes/aquifers/column-changes.json.gz` | Enabled, disabled and signed totals per selected column. |
| `probes/aquifers/delta-<property>.png`, `map-legend.json` | Per-property signed maps and their exact scale, coordinate and missing-data policy. |
| `attempts/<role>/worlds/<run-id>/verification/aquifers/columns.json.gz` | Original full-height fluid intervals, including explicit observed dry spans. |
| `attempts/<role>/worlds/<run-id>/verification/aquifers/source-inventory.json` | Frozen generation decoder source inventory. |
| `attempts/<role>/worlds/<run-id>/verification/aquifers/model-source-inventory.json` | Separate supporting modeled-reference read inventory. |

Original snapshots and producer receipts remain under
`attempts/<role>/worlds/<run-id>/`, where role is `primary` or `control`.
Each attempt's `inputs/` retains its scenario, preset, request and parent audit
inputs; `inputs/aquifer-patch.json` at the experiment root retains the expected
toggle patch. Prior saves and parent previews are preserved.
Disposable runtime paths under `build/visual-tests/` may disappear after a build
clean; retain the independent verification bundle under
`documentation/visualtest/evidence/`.

## Verification

```console
python -m unittest discover -s scripts/visualtest/tests -p "test_aquifer*.py" -v
python -m unittest discover -s scripts/visualtest/tests -p "test_verification*.py" -v
```

[Interval fixtures](../../scripts/visualtest/tests/test_aquifer_behavior.py)
cover all three modes, reversed primary direction, unchanged wet cavities,
missing intervals and mismatched inputs, with totals checked against raw spans.
The [paired lifecycle suite](../../scripts/visualtest/tests/test_verification_aquifers.py)
checks sequential worlds, primary-only extra probes, omitted-flag behavior,
deep retained paths and failure preservation. Java
[capture fixtures](../../fabric/src/test/java/com/github/intplex/visualtest/AquiferProbeTest.java)
and [source bootstrap fixtures](../../fabric/src/test/java/com/github/intplex/visualtest/AquiferSourceBootstrapTest.java)
run through `:fabric:test --tests '*Aquifer*Test'`; production mode/router
fixtures run through `:common:test --tests '*EarthAquifer*Test'`.

The [CI workflow](../../.github/workflows/visualtest-verification.yml) configures
Python fixtures on Windows and Ubuntu and Java observer checks on Ubuntu. It
does not accept the EULA or start generated-world acceptance. Measured checks,
the bounded issue7 scenario pilot and environment limits are recorded in
[plan 14](../visualtest-expansion/14-aquifer-behavior.md#implementation-verification--2026-12-20).
