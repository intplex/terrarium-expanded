"""Atomic replacement of derived assets, independent of immutable producer files."""

import uuid

from visualtest.previews.bundle import filesystem_path
from visualtest.runtime.publication import replace_file


def write_bytes(path, content):
    path = filesystem_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_bytes(content)
        replace_file(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
