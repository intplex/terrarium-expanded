"""Canonical query JSON shared by pagination signatures and retained reports."""

import json


def encoded(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
