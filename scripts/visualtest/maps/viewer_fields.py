"""Build inspector fields from each retained plane once using vectorized decisions."""

import numpy as np

from visualtest.maps.tiled.fields import numeric_fields
from visualtest.maps.tiled.optional_layers import coverage_codes


def fields_for_viewer(tile):
    grid = tile.receipt["grid"]
    shape = grid["height"], grid["width"]
    arrays, metadata = {}, {}
    for name, plane in tile.planes.items():
        # Exhaust the iterator so its final CRC, length and SHA checks still run.
        values = np.fromiter(plane.iter_values(), dtype=plane.metadata["type"])
        if values.size != shape[0] * shape[1]:
            raise ValueError(f"Relief plane {name} disagrees with its tile grid")
        arrays[name], metadata[name] = values.reshape(shape), plane.metadata
    checked = set()
    for name, details in metadata.items():
        if (
            name == "columnValid"
            or name.endswith("Valid")
            or details.get("role") == "validity"
        ):
            continue
        validity = details.get("validity", "columnValid")
        if validity not in arrays:
            raise ValueError(f"Relief plane {name} requires retained {validity}")
        if validity not in checked:
            if not np.isin(arrays[validity], (0, 1, 2)).all():
                raise ValueError(f"Relief plane {name} has an invalid validity code")
            checked.add(validity)
    if tile.settings is not None:
        fields = numeric_fields(arrays, tile.settings, metadata).fields
    else:
        fields = {
            name: {
                **{
                    key: details[key]
                    for key in ("dictionary", "codes", "units")
                    if key in details
                },
                "values": np.where(
                    arrays[details.get("validity", "columnValid")] == 1, arrays[name], 0
                ),
                "validity": arrays[details.get("validity", "columnValid")],
            }
            for name, details in metadata.items()
            if name != "columnValid"
            and not name.endswith("Valid")
            and details.get("role") != "validity"
        }
        fields["sourceSupport"] = dict(
            values=coverage_codes(arrays, metadata),
            validity=np.ones(shape, dtype=np.uint8),
            dictionary=["valid", "degraded", "unavailable", "outside-coverage"],
        )
    return {
        name: {
            **field,
            "values": field["values"].ravel().tolist(),
            "validity": field["validity"].ravel().tolist(),
        }
        for name, field in fields.items()
    }
