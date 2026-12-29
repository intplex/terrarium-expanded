"""Compressed derived tile state; transactions make resumable updates idempotent."""

import json
import sqlite3
import zlib

import numpy as np

from .policy import STORE_POLICY


def compact(values):
    maximum = int(values.max(initial=0))
    dtype = np.dtype(
        "u1"
        if maximum <= 255
        else "<u2"
        if maximum <= 65535
        else "<u4"
        if maximum <= 4294967295
        else "<u8"
    )
    if values.min(initial=0) < 0:
        raise ValueError("Derived tile sums cannot become negative")
    return (
        dtype.str,
        json.dumps(values.shape),
        zlib.compress(values.astype(dtype).tobytes(), 6),
    )


class TileStore:
    def __init__(self, path, plan):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA auto_vacuum=INCREMENTAL")
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS owners(id TEXT PRIMARY KEY,signature TEXT,coverage TEXT);
            CREATE TABLE IF NOT EXISTS arrays(kind TEXT,level INTEGER,x INTEGER,y INTEGER,
              dtype TEXT,shape TEXT,data BLOB,dirty INTEGER NOT NULL,
              PRIMARY KEY(kind,level,x,y)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS numeric(x INTEGER,y INTEGER,window TEXT,
              owners TEXT,data BLOB,filled BLOB,dirty INTEGER,
              PRIMARY KEY(x,y)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS assets(path TEXT PRIMARY KEY,bytes INTEGER NOT NULL);
        """)
        identity = json.dumps([STORE_POLICY, plan["planDigest"]])
        existing = self.get_metadata("identity")
        if existing is not None and existing != identity:
            raise ValueError("Derived tile store belongs to another frozen producer")
        self.set_metadata("identity", identity)
        self.db.commit()

    def get_metadata(self, key):
        row = self.db.execute(
            "SELECT value FROM metadata WHERE key=?", (key,)
        ).fetchone()
        return row[0] if row else None

    def set_metadata(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO metadata VALUES(?,?)", (key, value))

    def owner_signature(self, identifier):
        row = self.db.execute(
            "SELECT signature FROM owners WHERE id=?", (identifier,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def mark_owner(self, identifier, signature, coverage):
        self.db.execute(
            "INSERT OR REPLACE INTO owners VALUES(?,?,?)",
            (identifier, json.dumps(signature), json.dumps(coverage)),
        )

    def owner_coverages(self):
        return [
            json.loads(row[0]) for row in self.db.execute("SELECT coverage FROM owners")
        ]

    def array(self, kind, level, x, y, shape, fill=0):
        row = self.db.execute(
            "SELECT dtype,shape,data FROM arrays WHERE kind=? AND level=? AND x=? AND y=?",
            (kind, level, x, y),
        ).fetchone()
        if row is None:
            return np.full(shape, fill, dtype=np.int64)
        if row[2] is None:
            raise ValueError(
                "Completed derived cache is sealed; use a new output to redraw changed inputs"
            )
        return (
            np.frombuffer(zlib.decompress(row[2]), dtype=np.dtype(row[0]))
            .reshape(json.loads(row[1]))
            .astype(np.int64)
        )

    def put_array(self, kind, level, x, y, values):
        dtype, shape, data = compact(values)
        self.db.execute(
            "INSERT OR REPLACE INTO arrays VALUES(?,?,?,?,?,?,?,1)",
            (kind, level, x, y, dtype, shape, data),
        )

    def array_keys(self, *, dirty=False):
        query = "SELECT kind,level,x,y,shape FROM arrays" + (
            " WHERE dirty=1" if dirty else ""
        )
        return [
            (kind, level, x, y, tuple(json.loads(shape)))
            for kind, level, x, y, shape in self.db.execute(query)
        ]

    def clean_array(self, kind, level, x, y):
        self.db.execute(
            "UPDATE arrays SET dirty=0 WHERE kind=? AND level=? AND x=? AND y=?",
            (kind, level, x, y),
        )

    def seal(self):
        self.db.execute("UPDATE arrays SET data=NULL WHERE dirty=0")
        self.set_metadata("sealed", "true")
        self.db.commit()
        # SQLite advances this pragma once per returned row. Finalizing its
        # cursor early leaves most free pages allocated in the database file.
        for _ in self.db.execute("PRAGMA incremental_vacuum"):
            pass
        self.db.commit()

    def close(self):
        self.db.commit()
        self.db.close()
