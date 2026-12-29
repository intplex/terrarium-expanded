"""Globally aligned compressed numeric chunks for bounded offline inspection."""

import base64
import gzip
import json
import zlib
from typing import Any

import numpy as np

from visualtest.maps.map_viewer import MAX_SCRIPT_BYTES, script_json

from .files import write_bytes
from .numeric_json import encode_numeric
from .policy import DATA_EDGE
from .pyramid import intersections


def update_numeric(store, owner, fields, width, height):
    payload: dict[str, Any]
    x, y, _, _ = owner.window
    for column, row, (left, top, tw, th) in intersections(owner.window, DATA_EDGE):
        chunk_x, chunk_y = column * DATA_EDGE, row * DATA_EDGE
        cw, ch = min(DATA_EDGE, width - chunk_x), min(DATA_EDGE, height - chunk_y)
        previous = store.db.execute(
            "SELECT owners,data,filled FROM numeric WHERE x=? AND y=?", (column, row)
        ).fetchone()
        if previous:
            if previous[1] is None:
                raise ValueError(
                    "Completed numeric chunk cannot be overwritten by another producer"
                )
            owners = json.loads(previous[0])
            payload = json.loads(gzip.decompress(previous[1]))
            filled = (
                np.frombuffer(zlib.decompress(previous[2]), dtype=np.uint8)
                .reshape(ch, cw)
                .copy()
            )
        else:
            owners, filled = [], np.zeros((ch, cw), dtype=np.uint8)
            payload = dict(
                id=f"data-{column}-{row}", window=[chunk_x, chunk_y, cw, ch], fields={}
            )
        if owner.id not in owners:
            owners.append(owner.id)
        for name, field in fields.items():
            target = payload["fields"].get(name)
            if target is None:
                target = {
                    key: value
                    for key, value in field.items()
                    if key not in ("values", "validity")
                }
                target.update(values=None, validity=None)
                payload["fields"][name] = target
            for key in ("values", "validity"):
                incoming = field[key][top - y : top - y + th, left - x : left - x + tw]
                if key == "values" and "dictionary" in field:
                    dictionary = list(target["dictionary"])
                    for label in field["dictionary"]:
                        if label not in dictionary:
                            dictionary.append(label)
                    remap = np.asarray(
                        [dictionary.index(label) for label in field["dictionary"]]
                    )
                    observed = (
                        field["validity"][
                            top - y : top - y + th, left - x : left - x + tw
                        ]
                        == 1
                    )
                    incoming = (
                        np.where(observed, remap[np.where(observed, incoming, 0)], 0)
                        if len(remap)
                        else np.zeros(incoming.shape, dtype=np.int64)
                    )
                    target["dictionary"] = dictionary
                if tw == cw and th == ch:
                    values = np.asarray(incoming, dtype=np.int64)
                else:
                    values = (
                        np.asarray(target[key], dtype=np.int64).reshape(ch, cw)
                        if target[key] is not None
                        else np.zeros((ch, cw), dtype=np.int64)
                    )
                    values[
                        top - chunk_y : top - chunk_y + th,
                        left - chunk_x : left - chunk_x + tw,
                    ] = incoming
                target[key] = values
        filled[
            top - chunk_y : top - chunk_y + th, left - chunk_x : left - chunk_x + tw
        ] = 1
        raw = encode_numeric(payload)
        if len(raw) > MAX_SCRIPT_BYTES:
            raise ValueError("Native inspector chunk exceeds its decoded byte budget")
        store.db.execute(
            "INSERT OR REPLACE INTO numeric VALUES(?,?,?,?,?,?,1)",
            (
                column,
                row,
                json.dumps(payload["window"]),
                json.dumps(owners),
                gzip.compress(raw, compresslevel=6, mtime=0),
                zlib.compress(filled.tobytes()),
            ),
        )


def publish_numeric(store, output, directory):
    last_key, published = (-1, -1), 0
    while row := store.db.execute(
        "SELECT x,y,data,filled FROM numeric WHERE dirty=1 AND (x,y)>(?,?) ORDER BY x,y LIMIT 1",
        last_key,
    ).fetchone():
        x, y, data, filled = row
        last_key = x, y
        identifier = f"data-{x}-{y}"
        content = f"TerrainViewerPackedData({script_json(identifier)},{script_json(base64.b64encode(data).decode('ascii'))});\n".encode(
            "ascii"
        )
        if len(data) > MAX_SCRIPT_BYTES:
            raise ValueError(
                "Native inspector chunk exceeds its compressed byte budget"
            )
        write_bytes(output / directory / "data" / (identifier + ".js"), content)
        store.db.execute(
            "INSERT OR REPLACE INTO assets VALUES(?,?)",
            (f"{directory}/data/{identifier}.js", len(content)),
        )
        complete = all(zlib.decompress(filled))
        store.db.execute(
            "UPDATE numeric SET dirty=0,data=?,filled=? WHERE x=? AND y=?",
            (None if complete else data, None if complete else filled, x, y),
        )
        published += 1
        if published % 128 == 0:
            store.db.commit()
    store.db.commit()


def numeric_records(store, directory):
    return [
        dict(
            id=f"data-{x}-{y}",
            path=f"{directory}/data/data-{x}-{y}.js",
            window=json.loads(window),
            ownerIds=json.loads(owners),
        )
        for x, y, window, owners in store.db.execute(
            "SELECT x,y,window,owners FROM numeric ORDER BY y,x"
        )
    ]
