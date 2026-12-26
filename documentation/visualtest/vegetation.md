# Vegetation observations

`verify --vegetation` measures placed leaves, woody blocks and other plants in
one fresh dedicated-server world. It uses the supported Fabric Minecraft
1.21.11 backend without a display or graphical client. Ordinary previews stay
numeric and create no world; ordinary generation and diagnostic runs do not
install this accumulator. Read [verification](minecraft-verification.md) for
retained-input requirements, accepted EULA selection and lifecycle outcomes.

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --vegetation --halo-chunks 1 --output documentation/visualtest/evidence/vegetation-a
python scripts/visualtest/cli.py inspect documentation/visualtest/evidence/vegetation-a --probe vegetation --at 0 0
```

Select bounds contained in the parent preview and use a fresh output directory.
The probe works independently of caves, aquifers and other observers. Combined
aquifer experiments capture vegetation in the primary world only.

## What is measured

The initial observation runs on the server thread at
`server-post-tick-after-full-v1`, while successful FULL chunks retain their
generation tickets. A missing or failed FULL chunk fails extraction. Each scored
column is read once from the build ceiling down. The same scan retains the
existing accepted `groundY`, visible block/height, biome and biome sampling Y.
The original ground and legacy `treeCover` policies remain unchanged.

Only plant voxels strictly above the first accepted ground enter vegetation
metrics. A log below that ground contributes nothing. Snow can obscure visible
leaves without becoming a plant. Air, ice, snow and bare soil are excluded even
when a resolved tag overlaps them. Structures may still satisfy the existing
ground policy; these observations cannot identify individual trees or tell
natural logs from player or feature placement.

The versioned policy retains resolved leaf, log, flower and sapling tag members
alongside explicit vanilla land and aquatic plant lists. Every matching category
is retained, with highest Y, block ID and voxel count. Published precedence
selects the cover-map colour for ties at the highest plant Y; it does not erase
overlaps. Waterlogging uses the existing diagnostics convention: a water-bearing
block other than plain water, including intrinsically aquatic plants. Unique
waterlogged plant voxels are counted once even when several categories match.
Unmatched cover block IDs stay
available for review instead of becoming invented plants.

Unknown ground makes above-ground categories, canopy height and waterlogging
metrics unavailable. Known ground with no plant is a measured bare column.
Canopy height is highest leaf Y minus accepted ground Y, in blocks; a known
column without leaves has no canopy height. Leaf cover divides unique leafy
columns by **columns with known ground**, including bare ground. Zero eligible
columns produce a null ratio. Summaries show each denominator, including biome
breakdowns. Three known columns with one leafy column plus an unknown column
therefore yield 1/3 cover.

## Files and maps

The publication under `probes/vegetation/` contains `result.json`, byte-preserved
`columns.json.gz`, north-up `cover.png`, `canopy-height.png` and legends. Each
native pixel is exactly one scored block column:
`pixel(u,v) = (minX+u,minZ+v)`, with east right and south down. Bare ground and
unknown ground have separate colours; canopy maps also distinguish known ground
without leaves. Legends and coordinate details live outside the native rasters.

The Python publisher validates the lossless receipt, dimensions, row order,
coordinates, classification policy and value ranges before recomputing counts
and maps. Offline `inspect --probe vegetation --at X Z` exposes retained category
overlaps and the joined ground, visible height and biome at that coordinate.
No lookup launches Minecraft or fetches geographic data. Publication retains the
common phase and tick/game-time clocks separately from render, save and shutdown.

## Bounds and verification

Preflight and Java capture both enforce at most **16,384 scored columns**,
**4,194,304 full-height voxel reads**, **64 MiB compressed** and **256 MiB decoded**
rows. At the normal 384-block dimension height the voxel cap permits at most
10,922 columns. The runner still enforces 512 blocks per axis and a declared
0–8 chunk halo. Halo columns do not enter vegetation statistics.
The derived coordinate result must also fit the offline reader's **32 MiB**
JSON limit; exceeding it fails publication and retains the producer evidence.
Select a smaller rectangle for unusually diverse cover.

```console
python -m unittest discover -s scripts/visualtest/tests -p "test_vegetation*.py" -v
gradlew.bat :fabric:test --tests "*Vegetation*Test" --tests "*WorldDiagnosticsTest" --tests "*VerificationSessionTest"
```

The [Python fixtures](../../scripts/visualtest/tests/test_vegetation.py) check
lossless input validation, aligned maps and exact denominator accounting.
[Lifecycle fixtures](../../scripts/visualtest/tests/test_vegetation_verification.py)
check coordinate details, omitted flags and failure publication.
The [scan fixtures](../../fabric/src/test/java/com/github/intplex/visualtest/WorldDiagnosticsTest.java)
and [classification fixtures](../../fabric/src/test/java/com/github/intplex/visualtest/VegetationDiagnosticsTest.java)
exercise the generated-column policy without creating a world.
[Observer fixtures](../../fabric/src/test/java/com/github/intplex/visualtest/VegetationProbeTest.java)
check preflight, omitted selection and missing FULL coverage. CI configures these
checks on Ubuntu and Windows without accepting a EULA or starting Minecraft.
See the [plan status](../visualtest-expansion/15-vegetation.md) for measured runtime
acceptance and pending environments.
