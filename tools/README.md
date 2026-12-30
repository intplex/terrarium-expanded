# Data builders

Use the repository `.venv` and install the development requirements from the
repository root:

```console
python -m pip install -r scripts/visualtest/requirements-dev.txt
python -m pip install -r tools/requirements-geospatial.txt
```

The second command is optional and supplies the native geographic/image libraries
used by the ecoregion, coastline and ocean-temperature builders. The offline tile
downloader needs only its [Pillow requirement](Offline-mode/requirements.txt).
The server datapack validator uses the development requirements' `jsonschema`.

Existing scripts remain entry points. Shared pure data encodings live in
`scripts/terrain_tools/`; builder-specific processing stays beside its data.
See the individual directories for source data, output formats and commands.

Run `python scripts/visualtest/cli.py check --group lint` for repository-wide Ruff
lint/import checks and formatting validation, plus the visualtest type checks.
Formatting and linting do not import native dependencies or start data downloads.
