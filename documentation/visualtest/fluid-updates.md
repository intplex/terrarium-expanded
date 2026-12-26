# Timed fluid observations

`verify --fluid-ticks N` captures two fluid observations in one fresh dedicated
server. It uses ordinary Minecraft simulation without a display, connected
players, fluid placement, injected ticks or changes to tick speed. Start from a
retained preview and select an explicit interior:

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -16 -16 16 16 --halo-chunks 1 --fluid-ticks 100 --output documentation/visualtest/evidence/fluids-a
```

The preview must contain the selected bounds and the runner must have an
existing accepted EULA. See [verification inputs](minecraft-verification.md)
for supported profiles and strict retained-input checks. This flag runs only
on the primary world when combined with the paired aquifer experiment.

## Interval and coverage

N is an integer from **1 to 1,200** elapsed server ticks. Zero, negative,
fractional, overflowing and over-budget requests fail before launch. One tick
is a valid interval. Elapsed ticks do not count individual scheduled fluid
updates: a given cell may update zero or many times. The initial observation
may already contain flow since generation.

Both snapshots use `server-post-tick-after-full-v1`, after ordinary server work
at the end of tick T and tick T+N. The disposable server disables automatic
empty-server pausing. Explicit tickets retain the requested chunks, including
the recorded halo, and the callback checks FULL status and block-ticking
eligibility throughout the window. Per-chunk interruptions remain visible;
affected columns are excluded from resolved transition totals. Missing
snapshots, missed callbacks and incorrect tick deltas fail the measurement.
The callbacks and probe tickets are released on completion or failure.

Capture reads only the scored interior over its full build height. The halo
supports simulation and is recorded separately. Radius-one ticking tickets can
also load an additional one-chunk FULL ring beyond that halo. The preflight
records its estimated chunk count separately from the requested observation
footprint; ordinary spawn and dependency generation can add further chunks.
Preflight limits capture to
**16,384 columns** and **1,048,576 voxels per endpoint**, and budgets both
immutable snapshots together with their output. The exact byte and memory
limits are retained in `inputs/verification-request.json` and the cost record.
The Java wait budget and launcher wall deadline account for the requested
interval. Encoding, Squaremap rendering, save and shutdown follow the interval;
their clocks are separate. Read the [clock semantics](artifacts.md).

## Retained evidence

`probes/fluid-updates/result.json` links the two hashed gzip snapshots, exact
changed coordinates, per-chunk coverage and a signed wet-cell change map.
Snapshots preserve full-height intervals with fluid registry ID, source state,
amount, falling property where applicable, waterlogging and block registry ID,
plus server tick and game time. Dry intervals remain explicit.

The offline comparison aligns exact X/Y/Z positions. It reports newly wet,
newly dry, flow-to-source, source-to-flow, amount and falling changes, fluid
replacements, waterlogging changes and changes outside mapped water bands.
Categories can overlap. Unsupported mapped bands remain unknown. Endpoint
differences from interrupted chunks remain available separately from resolved
counts; missing coverage never becomes evidence of an unchanged dry cell.

The native map uses one pixel per scored column, east right and south down.
Its signed value is final wet cells minus initial wet cells. Zero net change
can include replacement, amount changes or equal wetting and drying; consult
the coordinate list and category counts. Offline
`inspect BUNDLE --probe fluid-updates --at X Z` reads retained per-column
observations and interval clocks without launching a producer.

Endpoint observations cannot establish the exact sequence, cause, equilibrium
or absence of transient flow. A later map or saved world represents a later
epoch. Omitting `--fluid-ticks` adds no interval wait or second snapshot.

See the [implementation status](../visualtest-expansion/17-fluid-updates.md)
for measured acceptance and remaining environments. Automated fixtures create
no Minecraft world; CI configuration is separate from generated-world evidence.
