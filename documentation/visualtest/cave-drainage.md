# Cave drainage geometry

`verify --caves` observes actual generated blocks in one fresh headless Minecraft
server, then searches the retained voxels offline. It preserves the preview's
cave, aquifer, inland-water and structure settings. It adds no fluid observation
interval and changes no blocks. Preview sampling alone cannot observe carved
cavities; use this probe for selected coordinates after inspecting a preview.

```console
python scripts/visualtest/cli.py verify PREVIEW --block-bounds -16 -16 16 16 --halo-chunks 1 --caves --output documentation/visualtest/evidence/caves-001
```

The bounds must lie inside the parent preview. An existing accepted EULA and the
supported Fabric 1.21.11 backend are required. See the
[verification guide](minecraft-verification.md) for retained-input validation,
runtime configuration, save/shutdown checks and source-identity limitations.
Without `--caves`, neither voxel capture nor traversal runs.

## Bounded capture

Before creating an output or launching Minecraft, preflight expands the interior
outward to chunk boundaries and adds the declared halo on all sides. It scores
only interior columns, while retaining the entire build-height range of all
observed columns. Negative coordinates use floor division. It reports voxel
count, queue allowance and worst-case decoded output. Oversized volumes reject
with a smaller suggested rectangle. The fixed limits are 4,194,304 voxels,
128 MiB of estimated queue storage, 320 MiB decoded JSON and 128 MiB compressed
voxel output. Actual serialization and decompression are bounded separately.
These allowances are not a total process RAM cap: JSON decoding and Minecraft
have additional memory costs. Compact run storage reduces typical captures.

Small selections can still exceed the budget with a large halo or tall
dimension. Reduce the selected rectangle or explicitly choose a smaller halo;
the runner never silently reduces observed coverage. The usual verification
limit of 512 blocks per axis is an outer limit, not a promise that every probe
can capture that volume.
Mapped observations outside Earth projection coverage fail explicitly, including
when only the halo crosses that boundary.

At the common `server-post-tick-after-full-v1` phase, the server thread reads
ticketed FULL chunks at one recorded tick and game time. Vertical runs retain a
palette of block IDs and state, fluid ID, source flag and amount, and collision
classification. Air, plain water, waterlogged blocks, other fluids, solids and
uncertain shapes remain distinct. Full-resolution production references retain
terrain, mapped bed/head, ocean mask, inland interior eligibility and water-input
completeness for the same columns. These references describe the production
model; the voxel runs describe generated blocks. Serialization follows the
snapshot on the coordinator.

## Search policy

Each interior mapped bed is classified as blocked, open, submerged or uncertain.
Only face-adjacent air and plain water with empty collision are traversable.
Waterlogged blocks and other fluids do not become passable water. Partial or
unknown collision shapes remain uncertain.

A search starts from plain source water above the mapped bed, with a known mapped
head and observed collision-free air immediately above its surface. Plain water
must connect that surface continuously to the capped starting voxel. The initial
head is the lower of the observed source Y and mapped Y. It retains
the greatest admissible head per voxel, enforces each local permitted ceiling
and carried head, and lowers the carried head when entering a lower mapped
water surface. A dry terrain roof limits local passage without lowering the
head carried onward. A reported route passes through an observed mapped bed
opening and reaches an observed cavity below that bed. Every route retains
each coordinate, its highest permitted Y and crossed chunk planes. The producer
replays every emitted route against the retained voxels and head policy.

Search output distinguishes `empty-candidates`, `routes-observed`,
`no-route-observed-within-bounds` and `incomplete-search`. Missing neighbors,
unobserved volume edges, ambiguous collisions, unresolved route-prefix choices and exhausted budgets remain
explicit. Partial searches retain positive path evidence and return a nonzero
verification outcome. A bounded negative result never certifies global
containment.

This is a geometric test. A route establishes neither actual flow nor water loss
over time. Ocean repair and inland placement use different propagation rules;
the snapshot cannot identify the generation phase that formed an opening.
[Timed fluid observations](../visualtest-expansion/17-fluid-updates.md) remain a
separate feature.

## Retained evidence

`probes/caves/result.json` records bounds, phase, tick, policy, scored counts,
outcome, per-column observations and hashed evidence links. `paths.json` holds
coordinate routes. `cross-section.svg` labels a representative opening (or states
why no opening is available). The original compressed runs remain under
`worlds/<run-id>/verification/caves/volume.json.gz`. These files survive removal
of the disposable runtime. Open `report.html` for component outcomes and links,
or query a scored mapped column offline:

```console
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/caves-001 --probe caves --at -1 0
```

The query reads retained observations and never launches Minecraft. Halo columns
are excluded from totals and point records. A missing record remains unobserved.

## Verification

```console
python -m unittest discover -s scripts/visualtest/tests -p "test_cave*.py" -v
```

[Traversal fixtures](../../scripts/visualtest/tests/test_cave_drainage.py) cover
an opening crossing X = -1 to 0, diagonal separation, lower downstream heads,
dry roofs, waterlogged barriers, missing neighbors, budgets and path replay.
[Lifecycle checks](../../scripts/visualtest/tests/test_cave_verification.py)
cover explicit selection, no-launch budgets and retained evidence validation.
Java capture tests run in `:fabric:test --tests '*Cave*Test'`. The
[CI workflow](../../.github/workflows/visualtest-verification.yml) runs Python
fixtures on Windows and Ubuntu and compiles/tests the Java observer on Ubuntu;
it does not start Minecraft or accept the EULA. Measured runtime acceptance is
recorded in [plan 13](../visualtest-expansion/13-cave-drainage.md).
