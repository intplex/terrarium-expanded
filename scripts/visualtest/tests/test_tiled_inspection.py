"""Packed inspector chunks preserve dictionary meaning across physical owners."""

import gzip
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from visualtest.maps.tiled.files import write_bytes
from visualtest.maps.tiled.inspection import (
    numeric_records,
    publish_numeric,
    update_numeric,
)
from visualtest.maps.tiled.numeric_json import encode_numeric
from visualtest.maps.tiled.store import TileStore
from visualtest.tests.test_tiled_region import unpack


class TiledInspectionTests(unittest.TestCase):
    def test_partial_owners_encode_json_only_at_publication_and_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            plan = {"planDigest": "fixed"}

            def add_slice(store, x):
                update_numeric(
                    store,
                    SimpleNamespace(id=str(x), window=(x, 0, 1, 2)),
                    {
                        "depth": dict(
                            units="blocks",
                            values=np.array([[-(1 << 31) + x], [(1 << 32) - 1 - x]]),
                            validity=np.array([[1], [2]]),
                        )
                    },
                    4,
                    2,
                )

            with patch(
                "visualtest.maps.tiled.inspection.encode_numeric", wraps=encode_numeric
            ) as encode:
                store = TileStore(output / "cache.sqlite3", plan)
                try:
                    add_slice(store, 0)
                    add_slice(store, 2)
                    encode.assert_not_called()
                    publish_numeric(store, output, "viewer")
                    self.assertEqual(1, encode.call_count)
                    path = output / numeric_records(store, "viewer")[0]["path"]
                    partial = unpack(path)
                    self.assertEqual(
                        [1, 0, 1, 0, 2, 0, 2, 0],
                        partial["fields"]["depth"]["validity"],
                    )
                finally:
                    store.close()
                store = TileStore(output / "cache.sqlite3", plan)
                try:
                    add_slice(store, 1)
                    self.assertEqual(1, encode.call_count)
                    add_slice(store, 3)
                    publish_numeric(store, output, "viewer")
                    self.assertEqual(2, encode.call_count)
                    full = unpack(path)["fields"]["depth"]
                    self.assertEqual(
                        [-(1 << 31) + x for x in range(4)]
                        + [(1 << 32) - 1 - x for x in range(4)],
                        full["values"],
                    )
                    self.assertEqual([1] * 4 + [2] * 4, full["validity"])
                    self.assertEqual("blocks", full["units"])
                finally:
                    store.close()

    def test_prior_partial_gzip_json_can_still_be_extended(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            store = TileStore(output / "cache.sqlite3", {"planDigest": "fixed"})
            try:
                for x in range(2):
                    update_numeric(
                        store,
                        SimpleNamespace(id=str(x), window=(x, 0, 1, 1)),
                        {
                            "y": dict(
                                values=np.array([[x + 10]]), validity=np.array([[1]])
                            )
                        },
                        2,
                        1,
                    )
                    publish_numeric(store, output, "viewer")
                    payload = unpack(
                        output / numeric_records(store, "viewer")[0]["path"]
                    )
                    if x == 0:
                        store.db.execute(
                            "UPDATE numeric SET data=?",
                            (gzip.compress(encode_numeric(payload), mtime=0),),
                        )
                self.assertEqual([10, 11], payload["fields"]["y"]["values"])
            finally:
                store.close()

    def test_empty_unselected_dictionary_and_reordered_neighbour_ids_stitch(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            store = TileStore(output / "cache.sqlite3", {"planDigest": "fixed"})
            try:
                for identifier, x, labels, values, validity in (
                    ("empty", 0, [], [0, 0], [0, 0]),
                    ("west", 2, ["plains", "desert"], [0, 1], [1, 1]),
                    ("east", 4, ["desert", "plains"], [0, 1], [1, 1]),
                ):
                    owner = SimpleNamespace(id=identifier, window=(x, 0, 2, 1))
                    fields = {
                        "biomeId": dict(
                            dictionary=labels,
                            values=np.asarray([values]),
                            validity=np.asarray([validity]),
                        )
                    }
                    update_numeric(store, owner, fields, 6, 1)
                publish_numeric(store, output, "viewer")
                record = numeric_records(store, "viewer")[0]
                self.assertEqual(["empty", "west", "east"], record["ownerIds"])
                field = unpack(output / record["path"])["fields"]["biomeId"]
                labels = [
                    field["dictionary"][value] if valid == 1 else None
                    for value, valid in zip(
                        field["values"], field["validity"], strict=True
                    )
                ]
                self.assertEqual(
                    [None, None, "plains", "desert", "desert", "plains"], labels
                )
                self.assertIsNone(
                    store.db.execute("SELECT data FROM numeric").fetchone()[0]
                )
            finally:
                store.close()

    def test_interrupted_publication_resumes_remaining_chunks_without_rewriting_done_data(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            store = TileStore(output / "cache.sqlite3", {"planDigest": "fixed"})
            try:
                fields = {
                    "height": dict(
                        values=np.arange(300).reshape(1, 300),
                        validity=np.ones((1, 300), dtype=np.uint8),
                    )
                }
                update_numeric(
                    store,
                    SimpleNamespace(id="owner", window=(0, 0, 300, 1)),
                    fields,
                    300,
                    1,
                )
                store.db.commit()
                written = []

                def interrupted(path, content):
                    if written:
                        raise OSError("Synthetic publication interruption")
                    write_bytes(path, content)
                    written.append(path)

                with patch(
                    "visualtest.maps.tiled.inspection.write_bytes",
                    side_effect=interrupted,
                ):
                    with self.assertRaisesRegex(OSError, "interruption"):
                        publish_numeric(store, output, "viewer")
                self.assertEqual(
                    2,
                    store.db.execute(
                        "SELECT count(*) FROM numeric WHERE dirty=1"
                    ).fetchone()[0],
                )
                store.close()
                store = TileStore(output / "cache.sqlite3", {"planDigest": "fixed"})
                with patch(
                    "visualtest.maps.tiled.inspection.write_bytes", wraps=write_bytes
                ) as writer:
                    publish_numeric(store, output, "viewer")
                self.assertEqual(2, writer.call_count)
                self.assertNotIn(
                    written[0], [call.args[0] for call in writer.call_args_list]
                )
                values = [
                    value
                    for record in numeric_records(store, "viewer")
                    for value in unpack(output / record["path"])["fields"]["height"][
                        "values"
                    ]
                ]
                self.assertEqual(list(range(300)), values)
                self.assertEqual(
                    (0, None),
                    store.db.execute(
                        "SELECT sum(dirty),sum(length(data)) FROM numeric"
                    ).fetchone(),
                )
            finally:
                store.close()
