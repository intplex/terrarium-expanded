# Generate worlds and select regions

Check [backend compatibility](compatibility.md) and the [prerequisites](README.md) first. All examples run from the repository root. Catalogue scenarios live in [fabric/src/gametest/resources/scenarios](../../fabric/src/gametest/resources/scenarios/); the full input contract is [scenario.schema.json](../../fabric/src/gametest/resources/scenario.schema.json), with cross-field validation in [ScenarioDefinition](../../fabric/src/gametest/java/com/github/intplex/visualtest/ScenarioDefinition.java).

## Launch one case

```powershell
python scripts/visualtest/cli.py run bundled-defaults
python scripts/visualtest/cli.py run gibraltar-z10-vanilla
python scripts/visualtest/cli.py run gibraltar-z10-vanilla --screenshots
python scripts/visualtest/cli.py run 'documentation/visualtest/evidence/my-investigation/scenario.json' --live
```

The positional argument accepts a catalogue ID, a catalogue filename, or an existing JSON filepath. The runner generates, maps, saves and closes normally, with no initial screenshots by default. `--screenshots` explicitly runs the scenario's capture list. `--live` retains the active official client/server context for requested follow-up screenshots, even without initial captures. Use `survey` for compact regional map retention; an ordinary diagnostic `run` retains its full runtime bundle.

| Optional argument | Purpose |
| --- | --- |
| `--eula 'C:\path\eula.txt'` | Existing accepted EULA file; defaults to root `eula.txt` when present, otherwise `build/visual-test-config/eula.txt`. |
| `--backend auto` / `server` / `client` | Auto uses the dedicated server unless screenshots or live review are requested. Explicit server rejects graphical requests. |
| `--java-home 'C:\path\jdk'` | Select a Java 21+ installation for this invocation. |
| `--gradle-user-home 'C:\path\gradle-cache'` | Use an existing Gradle dependency cache. |
| `--offline` | Gradle dependency resolution only; geographic tile requests remain online/cache. |
| `--structures on` / `off` / `scenario` | Enable/disable structures, or keep `serverProperties.generate-structures` from the scenario (default). |
| `--output-level normal` / `debug` | Concise outcomes, warnings and crashes (default), or full command output and Gradle diagnostics. |
| `--screenshots` | Take the scenario's initial in-game screenshots; omitted by default. |
| `--map-only` | Render a map scenario produced by `survey plan`, skipping detailed extraction and camera views. Cannot combine with live review, screenshots or source replay. |
| `--source-provenance` | Add at most 4,096 post-generation production sampling replay records with source identities and recovery decisions; disabled by default, may read additional tiles. |
| `--visual-tests auto` / `true` / `false` | Explicitly override backend enablement; omitting it respects Gradle configuration. Unsupported versions cannot be force-enabled. |

The CLI selects the regional Gradle workflow and forwards paths as individual arguments. Build integration and the lower-level foundation task are described in the [script map](../../scripts/visualtest/README.md); they are not additional routine entry points. Region seeds come from the scenario JSON.

A structure override applies only to the new world. It does not edit the input file: the run retains its original bytes in `scenario.requested.json` and its effective settings in `scenario.json`. Different structure settings are different comparison inputs. For example, `run gibraltar-z10-vanilla --structures off` creates a scene without generated structures.

Source provenance is a bounded replay with a separate clock, not a trace of original generation-time consumption. See [optional diagnostics](diagnostics.md) before enabling it. Geographic analysis and explicit check flags belong to `analyze`, so they can be added later to an existing retained bundle; source replay must be selected when launching the new world.

## Author a scenario

Copy a catalogue case into your ignored evidence directory, give it a new `id`, and edit the intended settings. This minimal case selects a bounded geographic rectangle:

```json
{
  "schemaVersion": 1,
  "id": "gibraltar-review",
  "seed": "7123456",
  "settings": {
    "worldPreset": "terrarium_expanded:earth",
    "base": "server-earth",
    "presetOverrides": {
      "zoom": 10,
      "biome_integration": "vanilla",
      "spawn_latitude": 35.979335,
      "spawn_longitude": -5.368864
    }
  },
  "serverProperties": { "generate-structures": true },
  "additionalDatapacks": [],
  "region": {
    "center": { "latitude": 35.979335, "longitude": -5.368864 },
    "chunks": { "width": 16, "depth": 16 },
    "haloChunks": 2,
    "requestOrder": "bounded-parallel",
    "concurrency": 4
  },
  "data": { "mode": "online-cache" },
  "captures": [
    {
      "id": "overhead",
      "anchor": "region-center",
      "surfaceOffset": 48,
      "yaw": 180,
      "pitch": 90,
      "width": 1600,
      "height": 900
    }
  ],
  "expectations": [
    { "kind": "active-earth-profile" },
    { "kind": "all-requested-chunks-full" }
  ]
}
```

The seed is a signed 64-bit decimal **string**, never a JSON number. These examples verify setup and completed generation; they do not assert that the terrain is geographically correct.

Use `"captures": []` for routine map/diagnostic cases. Define camera poses only when needed, and pass `--screenshots` to execute that list. Regional map plans also set `"expectations": []` because semantic block extraction was not requested; ordinary diagnostic scenarios retain their explicit expectations.

`base: "bundled"` uses the shipped production resource and forbids overrides. `base: "server-earth"` copies the actual editable starter pack and recursively merges `presetOverrides` into its overworld biome source. Customized cases require `biome_integration: "vanilla"`. Alternatively, `presetFile` names a complete scenario-relative player preset and excludes `base`/`presetOverrides`. Inspect the retained resolved preset to confirm effective settings rather than assuming omitted defaults.

Additional scenario-relative folder/ZIP datapacks are supported within the runner's vanilla testing scope. If `datapackOrder` is supplied, list every installed runner pack ID once from lower to higher priority, including the implicit `server-earth` pack when present. The runner records installed bytes and verifies active/saved pack order. Use the current player schema and data-pack format; another Minecraft version can require different resources.

## Coordinates and workload

`region.center` uses the production geographic projection at the selected Earth zoom. Set the spawn override nearby as well; changing the scored center does not change the preset's spawn location. To select exact block columns, replace the example's entire `region` object with:

```json
{
  "blockBounds": {
    "minX": -256,
    "minZ": -256,
    "maxXExclusive": 256,
    "maxZExclusive": 256
  },
  "haloChunks": 2,
  "requestOrder": "sequential"
}
```

Bounds are half open: `[minX,maxXExclusive) × [minZ,maxZExclusive)`. Negative coordinates use mathematical floor division. A raw map pixel `(u,v)` represents `(minX+u,minZ+v)`, east right and south down. Changing zoom changes geographic coverage per block; an unknown-zoom HUD coordinate cannot determine a geographic location.

| Setting | Supported bound |
| --- | --- |
| Interior | 1–32 chunks or at most 512 block columns per axis |
| Halo | 0–8 chunks around the interior |
| Bounded-parallel concurrency | 1–8 outstanding runner submissions, default 4 |
| Initial captures | 0–8, centered on the scored region; executed only with `--screenshots` |

Start with a 256×256 interior and a two-chunk halo. Measure duration and retained bytes before selecting a larger case or tiled survey. The halo does not prove edge independence. Minecraft startup searches, dependencies and viewing can request chunks outside the declared footprint; concurrency bounds runner submissions rather than every Minecraft request.

`sequential` requests ascending Z-major/X-minor chunks one at a time. `reversed` reverses that exact sequence. `bounded-parallel` uses ascending batches. Keep seed, resolved settings, source bytes, bounds and runtime matched for an order control; record live tick differences. Keep intentionally changed zoom/aquifer cases separate from strict same-input comparisons.

Initial screenshots use either absolute `y` or `surfaceOffset` above the actual center-column world surface. They are perspective images and do not establish whole-region coverage. Squaremap and numeric layers cover the scored interior. Optional `generationTicks`, `mapTicks` and `renderTicks` deadlines are measured in game ticks. Batch runs also have a fifteen-minute Gradle wall-clock limit; live reviews require an explicit finish while individual operations remain bounded.

The [catalogue](../../fabric/src/gametest/resources/scenario-catalogue.json) and [investigation selections](../../fabric/src/gametest/resources/stage4-selection.json) offer geographic, order and aquifer cases. Some are discovery anchors rather than reported defect coordinates. The `invalid-player-option` case intentionally passes only for its precise expected setup rejection and produces no world evidence.
