"""Decode retained planes once for all maps and viewer products in a batch."""

import gzip
import sys
from array import array
from dataclasses import dataclass
from functools import cached_property

from visualtest.previews.bundle import VerifiedPlane, VerifiedTile, filesystem_path
from visualtest.runtime.timing import Timings


@dataclass(frozen=True)
class CachedPlane(VerifiedPlane):
    timing: Timings | None = None

    @cached_property
    def values(self):
        if self.timing is not None:
            with self.timing.phase("numericDecode"):
                return self._read_values()
        return self._read_values()

    def _read_values(self):
        primitive = {"int32": "i", "uint32": "I", "uint8": "B"}[self.metadata["type"]]
        values = array(primitive)
        # Java produced these immutable bytes. Presentation decodes their format
        # once; explicit offline readers own checksums and model-value audits.
        with gzip.open(filesystem_path(self.path), "rb") as stream:
            decoded = stream.read(self.samples * values.itemsize + 1)
        if len(decoded) != self.samples * values.itemsize:
            raise ValueError("Retained render plane no longer matches its saved grid")
        values.frombytes(decoded)
        if sys.byteorder != "little" and values.itemsize > 1:
            values.byteswap()
        return values

    def iter_values(self):
        return iter(self.values)


def cached_tile(attempt_root, receipt, settings, quality, timing=None):
    """Rehydrate trusted producer metadata; plane bytes remain lazy until used."""
    samples = receipt["grid"]["width"] * receipt["grid"]["height"]
    planes: dict[str, VerifiedPlane] = {
        name: CachedPlane(attempt_root / metadata["path"], metadata, samples, timing)
        for name, metadata in receipt["fields"].items()
    }
    return VerifiedTile(receipt, planes, settings, quality)
