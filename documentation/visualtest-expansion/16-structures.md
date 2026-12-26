# 16 · Structures

**Status** Implemented on the installed
[verification runner](12-minecraft-verification.md), with automated acceptance
and a bounded Windows dedicated-server pilot.
Read the [operator guide](../visualtest/structures.md) for the measurement contract and
the [handoff index](README.md) for dependencies. Linux generated-world acceptance
remains pending.

## Goal

Count actual structure starts and show which bounding boxes cross the selected
terrain. The boolean `verify --structures` requests observation only. Preserve
the preview's generation settings, including `generate-structures` and village
policy. The existing `run` and `survey plan` option `--structures on|off|scenario`
keeps its separate meaning. No other probe is required.

Invocation for a preview containing these columns

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/preview-a --block-bounds -32 -32 32 32 --structures --output documentation/visualtest/evidence/starts-a
```

## Implementation

1. Register `structures` with the runner. Check the actual server setting and
   [EarthWorldgenToggles.allowsStructure](../../common/src/main/java/com/github/intplex/earth/terrain/EarthWorldgenToggles.java)
   against the requested profile. Record disabled generation explicitly and
   preserve any unexpected starts. Fail a settings mismatch.
2. Reuse [WorldDiagnostics.snapshot](../../fabric/src/gametest/java/com/github/intplex/visualtest/WorldDiagnostics.java)
   and its `data/structures.json`. On the server thread, verify every required
   interior and halo chunk reached FULL. Collect valid `getAllStarts()` entries,
   deduplicated by registry ID and start chunk X/Z within one world. Preserve
   inclusive bounding boxes and fail conflicting duplicate records. Avoid extra
   chunk loads, placement queries and structure generation.
3. Apply the following independent tests. Use the containing chunk's minimum
   block coordinates even when bounds are negative or unaligned.

| Start chunk origin inside half-open bounds | Box overlaps scored X/Z | Use |
| --- | --- | --- |
| Yes | Either | Count once in the census |
| No | Yes | Show crossing box and keep as a possible neighbor |
| No | No | Keep as a possible neighbor only |

4. Factor the observation logic in [monument_analysis](../../scripts/visualtest/lib/investigate.py)
   for same-type nearest neighbors. Include halo candidates, mark edge-censored
   distances and retain null when no neighbor is observed. Preserve resolved
   placement and biome tag evidence for monuments. Avoid inferring eligibility
   from a single biome sample or density from a single start.

## Deliverables and acceptance

Write `probes/structures/result.json` with per-ID counts, scored area, surveyed
footprint, generation switches and links to the start records. Add a north-up
overlay with distinct symbols for scored origins and crossing boxes. Boxes
indicate possible overlap. Starts beyond the observed halo remain unknown.

- Test duplicate starts, two IDs at one origin, an invalid start, negative
  coordinates, exclusive upper edges, a halo-only intersection and missing FULL
  chunks. Check a known pair one chunk apart yields 16 blocks.
- Compare a bounded run against its diagnostic records. Distinguish disabled
  generation from enabled generation with zero observed starts. Verify old
  structure overrides still work and omitted probes produce no probe output.

## Implementation verification — 2026-12-26

Measured on Windows with Python 3.12.3 and JDK 22.0.1:

- The complete Python suite passed **669 tests in 248.978 seconds** using
  `python -m unittest discover -s scripts/visualtest/tests -p 'test_*.py'`.
  Focused `test_structures*.py` discovery passed **15 tests in 5.547 seconds**;
  `test_verification_aquifers.py` passed **13 tests in 65.886 seconds**, also
  included in the full run. The
  [start fixtures](../../scripts/visualtest/tests/test_structures.py) cover
  duplicates/conflicts, independent negative/unaligned origin and inclusive box
  tests, exclusive upper edges, halo neighbors, exact 16-block distances, null
  and censored distances, missing FULL chunks, tampered evidence and map colors.
  The [lifecycle fixtures](../../scripts/visualtest/tests/test_structures_verification.py)
  check standalone/combined CLI dispatch, pinned switches, omitted outputs,
  raw-record retention, enabled/disabled empty censuses and retained starts on a
  settings mismatch. The
  [paired fixture](../../scripts/visualtest/tests/test_verification_aquifers.py)
  checks primary-only capture and rebased start/configuration/map/observation
  references without modifying the original primary attempt.
- **60 Java tests in 9 suites passed** in a **45-second** Gradle invocation.
  The [collection](../../fabric/src/test/java/com/github/intplex/visualtest/StructuresDiagnosticsTest.java)
  and [observer](../../fabric/src/test/java/com/github/intplex/visualtest/StructuresProbeTest.java)
  fixtures cover invalid starts, two IDs at one origin, conflicts, required FULL
  interior/halo chunks, production village policy and settings mismatches.
  Existing diagnostic, observer, headless generation, Earth settings,
  [artifact](../../fabric/src/test/java/com/github/intplex/visualtest/RegionArtifactsTest.java)
  and [report](../../fabric/src/test/java/com/github/intplex/visualtest/RegionReportTest.java)
  fixtures also passed. The existing workspace-local
  `vegetation-implementation-20261226/test-init.gradle` selected JUnit temporary
  storage under ignored evidence. An initial JDK 19 configuration failure and
  a server source allowlist compilation failure were corrected before this
  passing invocation; neither failure counts as acceptance. An artifact
  ownership regression was also corrected and checked before the pilot.
- Ruff checks passed for the changed Python files. The
  [CI workflow](../../.github/workflows/visualtest-verification.yml) configures
  Python structures fixtures on Ubuntu and Windows and Java fixtures on Ubuntu.
  It does not start Minecraft or accept a EULA, and is not measured Linux runtime
  acceptance.
- `python scripts/visualtest/cli.py check --group gradle --offline` passed in
  **61 seconds**: **36 compatibility**, **4 publication**, **35 finalizer** and
  **14 server finalizer** checks, plus retained runtime configuration policy
  validation, with no failures.

The Java invocation used `JAVA_HOME=C:/SSD-dev/java-jdk/jdk-22.0.1` and a
workspace-local Java temporary directory:

```powershell
$env:JAVA_TOOL_OPTIONS = (($env:JAVA_TOOL_OPTIONS + ' -Djava.io.tmpdir=C:/SSD-dev/github-repos/terrarium-expanded/documentation/visualtest/evidence/structures-implementation-20261226/java-temp').Trim())
.\gradlew.bat --offline --console=plain --no-problems-report -I documentation/visualtest/evidence/vegetation-implementation-20261226/test-init.gradle :fabric:test --tests '*Structure*Test' --tests '*RegionArtifactsTest' --tests '*RegionReportTest' --tests '*WorldDiagnosticsTest' --tests '*VerificationSessionTest' --tests '*HeadlessVisualTestTest' --tests '*RegionGenerationTest' --tests '*EarthWorldEvidenceTest'
```

The bounded Windows pilot is retained under
`documentation/visualtest/evidence/structures-implementation-20261226/structures-001/`.
It uses the retained
`documentation/visualtest/evidence/vegetation-implementation-20261226/preview-002/`
parent, scenario `lake-como-z10-vanilla`, seed `7123456`, zoom **10**, half-open
bounds **[6528,-37616,6560,-37584)** and halo **1**. This budgets **1,024 scored
columns**, **4 interior chunks** and **16 requested FULL chunks**. Only structures
are selected. Generation is enabled and villages are disabled, inherited from
the parent without an override. The observed footprint is
**[6512,-37632,6576,-37568)**, including the declared halo.

```console
python scripts/visualtest/cli.py verify documentation/visualtest/evidence/vegetation-implementation-20261226/preview-002 --block-bounds 6528 -37616 6560 -37584 --halo-chunks 1 --structures --offline --output documentation/visualtest/evidence/structures-implementation-20261226/structures-001
```

World `verify-0d9f426259304d0d83f4d58b04892a44-primary` completed **16/16 requested
FULL chunks**, Squaremap rendering, active/persisted settings checks, save and
normal shutdown. Verification completed in **255.828 seconds**, with no recorded
failures. Structures were observed at server tick/game time **223** in the
common initial phase. Both retained dimension/noise resource hashes matched the
parent, and the runtime code identity was complete. Every other scientific probe
was `not-requested`.

The census observed **zero scored starts, zero crossing boxes and zero halo
starts**. Each of the **34 registered structure IDs** retains an explicit zero
census alongside its resolved generation policy. The server generation switch
and production village policy matched their retained requested values. This is
an enabled-generation empty census, rather than disabled generation or missing
evidence. There are no scored origins from which to measure neighbor distances.

The independent
`documentation/visualtest/evidence/structures-implementation-20261226/check_raw_structures.py`
passed and retained `structures-001/raw-structures-acceptance.json`. It verified
**11 evidence references**, independently recomputed every per-ID origin/box
count, checked byte identity between published and producer `data/structures.json`,
confirmed all required FULL chunks and the absence of column-scan output, and
checked the native **32×32** overlay dimensions. The blank overlay was visually
inspected and agrees with the zero observed starts. Compact retained evidence
occupied approximately **3.11 MB (3,109,359 bytes)** including the raw-check
receipt and retained point query at the final check; the owned runtime/save is
separate.

The offline `inspect --probe structures --at 6528 -37616` query retained
`structures-001/inspect-empty-origin.json`. It reported a complete probe and a
missing point record, with no sampled origin. Structure coordinate observations
are sparse scored start origins, so this empty census supplies no point row.
The query launched no world and made no network request; counts remain in
`probes/structures/result.json`.

Runtime acceptance is limited to this Windows empty-census window. Nonzero
starts, crossing boxes, adjacent-start distances, unexpected starts and disabled
generation are established by fixtures. Linux generated-world acceptance remains
pending. The parent retained **1,023 degraded-source samples out of 1,024** and
the runtime retained biome fallback warnings during wider startup lookups. This
acceptance establishes observation/publication and lifecycle consistency; it
does not establish geographic correctness or preview parity.
