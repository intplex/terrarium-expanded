# Visual terrain testing

Start with a **standalone preview** to inspect Terrarium's production surface
model. It runs the generators directly in Java, loading Minecraft libraries and
registries without a client, server, game loop or saved world. Use a **headless
Minecraft server** when the question needs actual blocks, decoration, structures
or fluid simulation. On Minecraft 1.21.1 only the dedicated server can generate
worlds through this framework. Camera capture and live review require the
separate Minecraft 1.21.11 client backend.

| Task | Command | Guide |
| --- | --- | --- |
| Sample terrain and make maps without a world | `preview` | [Previews and maps](previews.md) |
| Plan a large area and resume bounded sampling | `preview --plan-only`, `preview --resume` | [Regional previews](previews.md#regional-previews) |
| Inspect a rectangle as aligned PNGs, no browser required | `image` | [Region images](previews.md#region-images) |
| Redraw stored numbers offline | `render` | [Map layers and viewer](previews.md#map-layers) |
| Query samples, find changes or check model parity | `inspect`, `compare`, `parity` | [Offline analysis](analysis.md) |
| Measure selected generated blocks | `verify` | [Minecraft verification](verification.md) |
| Generate real regional Squaremap images | `survey` | [Squaremap surveys](surveys.md) |
| Generate a diagnostic world | `run` | [Worlds and evidence](worlds.md) |
| Maintain the framework and its contracts | `check` | [Architecture](architecture.md) |

Agents should also read the short [investigation workflow](agent-workflow.md).
All commands below run from the repository root. Discover options through the
installed command: `visualtest --help`. `python -m visualtest` and the retained
`python scripts/visualtest/cli.py` wrapper accept the same commands.

## Set up once

Use Python **3.11+** in the repository's ignored `.venv`. Runtime dependencies,
including NumPy for bounded array processing, are pinned in
[requirements.txt](../../scripts/visualtest/requirements.txt).
[Development requirements](../../scripts/visualtest/requirements-dev.txt) install
the local package in editable mode and pin Ruff, Pyright and schema validation
tools. Edits take effect without reinstalling. Optional
[browser requirements](../../scripts/visualtest/requirements-browser.txt) also
install the package and add Playwright.

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r scripts/visualtest/requirements-dev.txt
```

Linux/macOS:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r scripts/visualtest/requirements-dev.txt
```

| Requirement | Needed for |
| --- | --- |
| Python 3.11+ | Every command; planning and offline readers need no Java |
| Java 21+ and Gradle dependencies | Executing previews, generating worlds, backend `status` and Java checks |
| Geographic source access or valid cached bytes | Production sampling and world generation |
| Existing accepted Minecraft EULA | World generation only |
| PowerShell 7 (`pwsh`) | `capture`, `finish`, `export`, run/session `status` and PowerShell checks |

The server needs no display, GPU or Xvfb. Preview needs neither PowerShell nor
an EULA. `--offline` controls **Gradle dependencies** and does not disable
geographic requests. `--java-home` and `--gradle-user-home` select the build
environment.

## Make and inspect a preview

```console
visualtest status
visualtest preview --scenario gibraltar-z10-vanilla --blocks-per-pixel 4 --layers topography,water,biomes,quality --output documentation/visualtest/evidence/preview-a
visualtest image documentation/visualtest/evidence/preview-a --block-bounds -4000 -28224 -3904 -28128 --scale 6 --layers topography,water,quality --output documentation/visualtest/evidence/coast-a
visualtest inspect documentation/visualtest/evidence/preview-a
visualtest inspect documentation/visualtest/evidence/preview-a --rank height-step --limit 3
```

Open the new bundle's `report.html` locally. Switch layers, click a retained
sample, or copy a coordinate query from the viewer. The scenario supplies the
seed, Earth preset and geographic region. Explicit `--block-bounds X0 Z0 X1 Z1`
instead selects a half-open projected rectangle. Every independent output needs
a **new directory**; resume is the explicit exception.

New previews sample every model block column by default, using virtual 16×16
terrain chunks. `--blocks-per-pixel` controls the bounded static overview;
interactive zooms and numeric queries share the native block grid. Optional
`--sample-percent P` retains one deterministic random selection for every zoom
and labels partial sampling as an estimate. Older coarse bundles keep their
recorded spacing and can miss narrow features.
The preview models refined elevation, mapped water and optional surface biome
IDs. Caves, vegetation, structures, placed water and subsequent fluid changes
require [verification](verification.md). Matching model values does not certify
geographic truth or identical external source bytes.

## Check support and keep evidence

The supported profile is **Minecraft 1.21.1 / Fabric Loader 0.18.5**, Fabric API
`0.116.9+1.21.1` and Architectury `13.0.8`. The server test runtime pins
[Squaremap 1.3.2](https://modrinth.com/plugin/squaremap/version/RerxbGKf) and
checks its hash and bundled modules. The starter datapack uses format 48. `status` reports supported/enabled state without
starting Minecraft. `visualTests=auto` enables only that profile; `false`
disables it. Selecting `true` fails on mismatches. Check for `preview.enabled`
and `backends: ["server"]`. The 1.21.1 Fabric API lacks client GameTests,
so `--screenshots`, `--live` and `--backend client` cannot launch here. Disabled or unsupported tests have not
passed, and changing the flag cannot port a backend. Details are in
[compatibility and checks](architecture.md#compatibility-and-checks).

Retain investigations under **`documentation/visualtest/evidence/`**, which is
gitignored. `build/visual-tests/` contains disposable runtime worlds; Gradle
`clean` can remove them, their caches and screenshots. Preserve failed attempts
and player saves. World generation copies an already accepted EULA from root
`eula.txt`, otherwise `build/visual-test-config/eula.txt`, or an explicit
`--eula FILE`; it never accepts it for you.

Read [world outcomes and retention](worlds.md#outcomes-and-retention) before
claiming a successful run. Windows pilots and synthetic CI checks are separate
from still-pending Linux generated-world acceptance; see the
[validation scope](architecture.md#validation-scope).
