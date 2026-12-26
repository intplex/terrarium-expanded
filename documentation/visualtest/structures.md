# Structure observations

`verify --structures` observes actual valid structure starts in a fresh dedicated
server. It uses the supported Fabric Minecraft 1.21.11 backend without a display
or graphical client. It preserves the retained preview's `generate-structures`
setting and Earth village policy. The flag requests a measurement; existing
`run` and `survey plan --structures on|off|scenario` options still select
generation settings. Read [verification](minecraft-verification.md) for retained
inputs, bounds, EULA selection and lifecycle outcomes.

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --structures --halo-chunks 2 --output documentation/visualtest/evidence/starts-a
```

Choose bounds contained in the parent preview and a fresh output directory. The
probe works independently of caves, aquifers and vegetation. When combined with
aquifers, structures are observed only in the primary world.

## Starts, bounds and switches

The initial observation runs on the server thread at
`server-post-tick-after-full-v1`, while the requested successful FULL chunks
retain generation tickets. Every interior and declared halo chunk must be FULL.
Collection reads existing `getAllStarts()` entries without loading extra chunks,
querying placement candidates or generating structures. Invalid starts do not
enter the census. Valid starts are deduplicated by registry ID and start chunk
X/Z within that world; conflicting duplicate records fail observation. Two
different structure IDs at one origin remain two starts.

The census and overlap tests are independent:

| Start chunk origin | Inclusive bounding box | Interpretation |
| --- | --- | --- |
| Inside the half-open scored bounds | Any position | Count once in that ID's census |
| Outside the scored bounds | Overlaps scored X/Z | Show a crossing box and retain as a possible neighbor |
| Outside the scored bounds | No overlap | Retain as a possible neighbor only |

An origin is the containing chunk's minimum block X/Z, including negative and
unaligned bounds. Origins exactly on an exclusive upper edge do not count.
Bounding boxes retain inclusive maxima; they describe possible overlap rather
than occupied blocks or a measured structure footprint. Starts beyond the
observed halo remain unknown and can have boxes crossing the scored terrain.

The producer checks the active server structure switch and the production
`EarthWorldgenToggles.allowsStructure` policy against the requested profile.
Settings mismatch fails verification after retaining observed starts. Disabled
generation is recorded separately from enabled generation with zero observed
starts. Unexpected observed starts remain evidence even when the relevant
generation policy is disabled.

## Neighbors and interpretation

Nearest-neighbor observations compare start chunk origins in blocks, separately
for each structure ID. Halo starts are candidates even when their boxes do not
intersect the scored bounds. Two origins one chunk apart have distance **16
blocks**. A missing observed neighbor retains a null distance. Distances that
could be shortened by an unobserved start outside the surveyed footprint are
marked edge-censored; a small halo cannot establish regional spacing.

Resolved monument placement and biome tag configuration remain linked evidence.
A surface biome sample does not establish the full-radius monument eligibility
predicate. One start does not establish a density or spacing distribution.
Counts describe this seed, settings, bounds and observation phase only.

## Files and verification

The publication under `probes/structures/` contains `result.json`, byte-preserved
`starts.json` and `monument-configuration.json`, `overlay.png`, `map-legend.json`
and a local `report.html`. The result retains per-ID counts, scored area,
surveyed footprint, generation switches, same-type neighbor observations and
hashed links to producer `data/structures.json` and configuration records.

Each native overlay pixel is one scored block column:
`pixel(u,v) = (minX+u,minZ+v)`, with east right and south down. Scored origins use
cross symbols; crossing bounding boxes use orange outlines. Read the legend and
bounds together; map pixels do not supply additional starts. The ordinary
diagnostic `data/structures.json` format remains supported.

The offline publisher recomputes classifications and counts from retained start
records. Missing or conflicting evidence fails publication. Observation clocks,
map rendering, saving and shutdown remain separate; a retained observation does
not turn a later lifecycle failure into success. Omitting `--structures` creates
no structures probe output.

Offline `inspect BUNDLE --probe structures --at X Z` reads sparse observations
at scored start chunk origins. Multiple structure IDs at one origin share a
coordinate record. A completed empty census has no point record, so
the coordinate response remains missing while the probe is complete. Read
the probe status, census and surveyed footprint in `result.json` to distinguish
a completed zero survey from unavailable probe evidence. A point query does not
scan additional columns or launch Minecraft.

```console
python -m unittest discover -s scripts/visualtest/tests -p "test_structures*.py" -v
gradlew.bat :fabric:test --tests "*Structure*Test" --tests "*WorldDiagnosticsTest" --tests "*VerificationSessionTest"
```

The [Python fixtures](../../scripts/visualtest/tests/test_structures.py),
[collection fixtures](../../fabric/src/test/java/com/github/intplex/visualtest/StructuresDiagnosticsTest.java)
and [observer fixtures](../../fabric/src/test/java/com/github/intplex/visualtest/StructuresProbeTest.java)
exercise these semantics without creating a Minecraft world. CI configures
Python fixtures on Ubuntu and Windows and Java fixtures on Ubuntu without
starting Minecraft or accepting a EULA. Read the
[plan status](../visualtest-expansion/16-structures.md) for measured test and
runtime acceptance; workflow configuration is not Linux generated-world evidence.
