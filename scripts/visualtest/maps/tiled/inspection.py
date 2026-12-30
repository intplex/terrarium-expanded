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

# A clipped owner can touch only a sliver of a 128x128 viewer chunk. Keep
# unfinished chunks as arrays between owner transactions, including on resume.
# Complete chunks and the published viewer always use the original gzip JSON.
_PARTIAL = b"partial-v1\0"
# Raw int64 values and uint8 validity may be larger than compact integer JSON.
_PARTIAL_LIMIT = 2 * MAX_SCRIPT_BYTES


def _pack_partial(payload):
    fields, planes = {}, []
    for name, field in payload["fields"].items():
        fields[name] = {
            key: value
            for key, value in field.items()
            if key not in ("values", "validity")
        }
        planes.append(np.asarray(field["values"], dtype="<i8").tobytes())
        planes.append(np.asarray(field["validity"], dtype="u1").tobytes())
    header = script_json({**payload, "fields": fields}).encode("ascii")
    raw = b"".join([header, b"\n", *planes])
    if len(raw) > _PARTIAL_LIMIT:
        raise ValueError("Partial numeric chunk exceeds its decoded byte budget")
    return _PARTIAL + zlib.compress(raw, level=1)


def _unpack_partial(data):
    # Older caches retained gzip JSON for incomplete chunks as well.
    if not data.startswith(_PARTIAL):
        return json.loads(gzip.decompress(data))
    decoder = zlib.decompressobj()
    raw = decoder.decompress(data[len(_PARTIAL) :], _PARTIAL_LIMIT + 1)
    if len(raw) > _PARTIAL_LIMIT or not decoder.eof or decoder.unused_data:
        raise ValueError("Invalid partial numeric chunk stream")
    offset = raw.index(b"\n") + 1
    payload = json.loads(raw[:offset])
    width, height = payload["window"][2:]
    if not (0 < width <= DATA_EDGE and 0 < height <= DATA_EDGE):
        raise ValueError("Invalid partial numeric chunk dimensions")
    for field in payload["fields"].values():
        for key, dtype in (("values", "<i8"), ("validity", "u1")):
            plane = np.frombuffer(raw, dtype=dtype, count=width * height, offset=offset)
            field[key] = plane.reshape(height, width).copy()
            offset += plane.nbytes
    if offset != len(raw):
        raise ValueError("Invalid partial numeric chunk size")
    return payload


def _viewer_data(payload):
    raw = encode_numeric(payload)
    if len(raw) > MAX_SCRIPT_BYTES:
        raise ValueError("Native inspector chunk exceeds its decoded byte budget")
    return gzip.compress(raw, compresslevel=6, mtime=0)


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
            payload = _unpack_partial(previous[1])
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
        data = _viewer_data(payload) if filled.all() else _pack_partial(payload)
        store.db.execute(
            "INSERT OR REPLACE INTO numeric VALUES(?,?,?,?,?,?,1)",
            (
                column,
                row,
                json.dumps(payload["window"]),
                json.dumps(owners),
                data,
                zlib.compress(filled.tobytes()),
            ),
        )


def publish_numeric(store, output, directory):
    last_key, published = (-1, -1), 0
    while row := store.db.execute(
        "SELECT x,y,data,filled FROM numeric WHERE dirty=1 AND (x,y)>(?,?) ORDER BY x,y LIMIT 1",
        last_key,
    ).fetchone():
        x, y, cached, filled = row
        last_key = x, y
        identifier = f"data-{x}-{y}"
        data = (
            _viewer_data(_unpack_partial(cached))
            if cached.startswith(_PARTIAL)
            else cached
        )
        if len(data) > MAX_SCRIPT_BYTES:
            raise ValueError(
                "Native inspector chunk exceeds its compressed byte budget"
            )
        content = f"TerrainViewerPackedData({script_json(identifier)},{script_json(base64.b64encode(data).decode('ascii'))});\n".encode(
            "ascii"
        )
        write_bytes(output / directory / "data" / (identifier + ".js"), content)
        store.db.execute(
            "INSERT OR REPLACE INTO assets VALUES(?,?)",
            (f"{directory}/data/{identifier}.js", len(content)),
        )
        complete = all(zlib.decompress(filled))
        store.db.execute(
            "UPDATE numeric SET dirty=0,data=?,filled=? WHERE x=? AND y=?",
            (None if complete else cached, None if complete else filled, x, y),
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
