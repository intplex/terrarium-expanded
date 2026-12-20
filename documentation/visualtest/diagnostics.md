# Investigate terrain with optional diagnostics

Start with overhead maps. Enable detailed measurements or request a useful Minecraft view when they answer a specific question. Analysis reads retained bundles without launching Minecraft or changing terrain. These tools apply to any supported Earth region; they contain no Arctic-specific terrain fix.

## Choose the evidence needed

| Question | Optional tool | When it runs |
| --- | --- | --- |
| What was measured, and which component failed? | `analyze --finding-id ID` | Reads an existing run; default case is `terrain`. |
| Where are long height discontinuities or mapped sea-level plateaus? | `analyze --geography` | Adds masked measurements and an aligned map/transect figure. |
| Is dry ground confidently outside an independent land reference? | `analyze --geography --shoreline FILE` | Uses a supplied, documented GeoJSON; never downloads a reference. |
| Does a declared numeric requirement hold? | `analyze --expectations FILE --require-conclusion` | Evaluates explicit checks; never approves an image baseline. |
| Which elevation and recovery decisions does production sampling make? | `run SCENARIO --source-provenance` | Enables a bounded replay after generation; requires a fresh run. |

From the repository root:

```powershell
$run = 'build/visual-tests/REPLACE-WITH-THE-RUN-ID'
python scripts/visualtest/cli.py analyze --run $run --finding-id terrain-review-001
python scripts/visualtest/cli.py analyze --run $run --finding-id terrain-geography-001 --geography
```

Each new ID writes `reviews/<id>.html`, JSON, Markdown and a target overlay. Geographic analysis also writes `<id>.geography.svg`: derived ground/water/reference maps and a coordinate-linked transect. Its embedded images are diagnostic figures, not Minecraft screenshots. Parent run results and earlier findings remain intact. `--case coast`, `cave` and `monuments` retain their more focused measurements; an unknown historical recipe does not erase a measured current-code observation.

## Read outcomes by component

The finding report explains world generation, owning-process outcome, individual stages/assertions, measurements, optional diagnostics, capture support and declared checks separately. Expand detailed metadata only when needed.

Without declared checks, finding status is `observed`: measurements were retained, and terrain correctness has not been asserted. With checks, status is `passed`, `failed` or `incomplete`. A successful pipeline can contain a failed terrain check. A failed producer run remains failed even when a screenshot or a later analysis succeeds. Causal attribution and historical reproduction are separate explanations, not implied by a passing numeric check.

| CLI result | Meaning |
| --- | --- |
| Ordinary `analyze`: exit 0 | Finding retained; inspect its status and components. |
| `--require-conclusion`: exit 0 | Every declared check has available measurements and passes. |
| `--require-conclusion`: exit 2 | No checks declared, or a required measurement/control is unavailable. |
| `--require-conclusion`: exit 3 | At least one declared check fails. |
| Exit 1 | Invalid input, conflicting ID or another analysis/publication error. |

## Geographic measurements

`--geography` measures adjacent accepted-ground steps, straight runs meeting chosen step/length thresholds, and supporting source-reference plateaus at `seaLevel-1`. It conservatively excludes retained structure-start X/Z footprints and unknown ground. Read the structure-masking component: missing structure records cannot certify exclusion. Plateau counts do not identify raw elevation zero or prove that a location should be ocean.

```powershell
python scripts/visualtest/cli.py analyze --run $run --finding-id terrain-lines-001 --geography --min-step 4 --min-run 32
```

The defaults select steps of at least four blocks sustained along a straight run of at least 32 blocks. They select inspection leads, not globally invalid cliffs. Both thresholds must be positive integers. `--min-step`, `--min-run` and shoreline options require `--geography`. Geographic coverage is limited to 512 columns per axis.

Useful metrics include `geography.maximumGroundStep`, `geography.longestDiscontinuityBlocks`, `geography.mappedSeaLevelPlateauColumns`, `geography.dryOffshoreColumns` and `geography.dryOffshoreFraction`. The finding's `availableMetrics` gives exact supported names and current values. Null means unavailable; zero means an observed count of zero. Shoreline fractions have no value when there are no classified offshore columns.

Descriptive counts can be zero when no eligible population was observed. Acceptance metrics for absent discontinuities or dry offshore ground remain null in that situation, so an empty survey cannot pass a zero-defect check. Declare a minimum sample count as well when a conclusion needs a particular survey size.

## Supply an independent shoreline

Use WGS84 longitude/latitude land polygons in a GeoJSON `FeatureCollection`. Its top-level `visualtestReference` must identify the reference and declare where all land geometry is represented. A file containing only a few selected islands cannot establish ocean elsewhere. This synthetic rectangle illustrates the format only:

```json
{
  "type": "FeatureCollection",
  "visualtestReference": {
    "name": "Synthetic schema example; not real coastline data",
    "source": "Synthetic rectangle for documentation",
    "version": "1",
    "uncertaintyMeters": 250,
    "coverageBounds": [-5, -5, 5, 5]
  },
  "features": [
    {
      "type": "Feature",
      "properties": {},
      "geometry": {
        "type": "Polygon",
        "coordinates": [[[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]]]
      }
    }
  ]
}
```

`coverageBounds` is `[west,south,east,north]` in degrees. `Polygon` and `MultiPolygon` are supported; rings must be closed and the supplied topology must be valid. Holes are separate water context and are not automatically classified as offshore ocean. Split antimeridian-crossing rings/coverage before use. References are bounded to 32 MiB and 200,000 vertices; geographic shoreline scenes span at most ten degrees per axis inside the supported Earth projection.

```powershell
python scripts/visualtest/cli.py analyze --run $run --finding-id shoreline-review-001 --geography --shoreline 'documentation/visualtest/evidence/my-investigation/land-reference.geojson' --shoreline-buffer-meters 1000
```

The buffer defaults to 1,000 metres and must be at least the reference's declared uncertainty. A small additional distance-model guard excludes ambiguous threshold points. The local spherical distance model produces buffered classifications, not precise coast-distance estimates. Near-shore and coverage-edge points stay uncertain; outside-coverage points remain unclassified. Offshore dry-ground metrics exclude unknown ground, structure footprints and ice-covered columns. A generalized cartographic coastline is supporting evidence with uncertainty, not an exact coast oracle.

The finding records the reference path, metadata and hash. **Retain the actual GeoJSON beside the investigation**; an external input path/hash does not copy or preserve its bytes. Record the original dataset, processing/clipping method and licensing in the investigation notes.

## Declare a falsifiable check

First inspect measurements and `availableMetrics`. Then write a scene-specific expectation JSON with `schemaVersion: 1`, a nonblank `description` and 1–64 `checks`. Each check requires a unique lowercase/hyphen `id`, an available `metric`, at least one finite numeric `min`/`max`, and a plain-language `explanation`. Bounds are inclusive. Unknown fields, unknown/disabled metrics, duplicate IDs and reversed bounds are rejected. No expressions are executed.

This example tests a matched generation-order control, rather than applying a universal terrain-slope rule:

```json
{
  "schemaVersion": 1,
  "description": "Changing only chunk request order must preserve measured ground heights in this selected scene.",
  "checks": [
    {
      "id": "ground-order-stability",
      "metric": "comparison.changedColumns.groundY",
      "min": 0,
      "max": 0,
      "explanation": "Every scored column should retain its accepted ground height when source bytes, settings, runtime and bounds match."
    }
  ]
}
```

```powershell
python scripts/visualtest/cli.py analyze --run $run --finding-id order-check-001 --compare-run 'build/visual-tests/REPLACE-WITH-MATCHED-CONTROL' --expectations 'documentation/visualtest/evidence/my-investigation/order-check.json' --require-conclusion
```

A noncomparable control leaves the metric unavailable and cannot pass. Match seed, resolved settings, source/resource bytes, runtime and scored bounds; observation age can still confound fluids and decoration. An intentional zoom or aquifer change needs a different interpretation. Geographic checks need `--geography`; offshore checks also need a suitable shoreline. Choose bounds and tolerances from reviewed scene requirements, including real islands and coastal lowlands. The parsed expectation definition is embedded in the finding for later review; it does not modify scenario assertions or approve a baseline.

## Record source decisions when needed

For standalone previews, use `preview --source-provenance --layers quality`.
Its separate `preview-replay` phase, consumed-input inventories and coverage map
are documented in [source quality](source-quality.md). The generated-world
workflow below retains its existing phase and output format.

```powershell
python scripts/visualtest/cli.py run 'documentation/visualtest/evidence/my-investigation/scenario.json' --live --source-provenance
```

This flag adds `data/source-provenance.json.gz` using the production sampler at up to 4,096 evenly spaced integer columns, at most 64 per axis, including the scored edges. Records include raw/effective elevation, tile/zoom/pixel identities, configured and automatic recovery decisions, mapped terrain height and links to generated-block evidence. Unselected columns remain unobserved. PNG hashes identify the bytes decoded into sampled tile objects when recorded; null means unknown. Source URLs are not instrumented by this trace.

The phase is explicitly `post-generation-production-replay`. This is a new sampling operation after generation, with its own clock and possible additional tile reads; it cannot certify the bytes or decisions originally used to generate a saved chunk. It can update sampling diagnostics. Preserve source bytes and distinguish replay/reference/block observations when comparing runs. Raw numeric zero is not an independently verified ocean or no-data classification.

## Keep screenshots meaningful

Select a measured target and a camera pose that explains it: usually one overview and one close view, with an underwater or cave view only when the question needs it. Use the same world while [live review](live-review.md) is active. Link a matching successful receipt to a new finding with `--receipt`; an unrelated screenshot is not target evidence.

Captures record the rendered camera, a centre-ray target and a usefulness assessment. `usable` means basic geometric/readiness checks passed and terrain or fluid is in view; a person or agent still needs to verify that the intended symptom is visible. `needs-review` identifies an obstructed or low-information view. `unusable` identifies a failed rendered pose or obvious invalid frame; retries and rejected evidence remain recorded. An image of the sun, an obstructing wall or an empty sky does not explain a terrain anomaly, even if the PNG is valid. Inspect the image, keep its outcome, and request a better measured pose without altering blocks or fluids.
