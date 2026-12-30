"""Encode bounded integer viewer arrays without expanding uniform planes to lists."""

import numpy as np

from visualtest.maps.map_viewer import script_json


def integer_array(values):
    values = np.asarray(values, dtype=np.int64).ravel()
    if not values.size:
        return "[]"
    first = int(values[0])
    if int(values.min()) == first == int(values.max()):
        number = str(first)
        return "[" + (number + ",") * (values.size - 1) + number + "]"
    return script_json(values.tolist())


def encode_numeric(payload):
    """Preserve the existing data-only JSON schema, field order and escaping."""
    fields = []
    for name, field in payload["fields"].items():
        metadata = {
            key: value
            for key, value in field.items()
            if key not in ("values", "validity")
        }
        encoded = script_json(metadata)[:-1] + ("," if metadata else "")
        encoded += '"values":' + integer_array(field["values"])
        encoded += ',"validity":' + integer_array(field["validity"]) + "}"
        fields.append(script_json(name) + ":" + encoded)
    header = script_json(
        {key: value for key, value in payload.items() if key != "fields"}
    )[:-1]
    return (header + ',"fields":{' + ",".join(fields) + "}}").encode("ascii")
