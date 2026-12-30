"""Source-cache cleanup preserves retained evidence and active or foreign data."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from visualtest.previews.cache import CACHE_POLICY, cleanup_source_cache
from visualtest.runtime.leases import FileLease
from visualtest.tests.support.leases import child_lease


class PreviewCacheTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.output = Path(self.temporary.name) / "preview"
        self.runtime = self.output / "runtime-data"
        self.cache = self.runtime / "cache"
        self.download = self.cache / "terrarium_expanded/terrarium/8/1/2.png"
        self.download.parent.mkdir(parents=True)
        self.download.write_bytes(b"downloaded terrain")
        self.owner = {
            "schemaVersion": 1,
            "kind": "preview-runtime-cache-owner",
            "policy": CACHE_POLICY,
            "runtimeDirectory": str(self.runtime.resolve()),
            "cacheDirectory": str(self.cache.resolve()),
            "processId": 123456,
        }
        self.marker = self.runtime / ".preview-cache-owner.json"
        self.lock = self.runtime / "worker.lock"
        self.lock.touch()
        self.write_owner()

    def write_owner(self):
        self.marker.write_text(json.dumps(self.owner), encoding="utf-8")

    def cleanup(self, *, keep=False, finished=True):
        return cleanup_source_cache(
            self.output, keep_source_cache=keep, worker_finished=finished
        )

    def test_only_downloads_are_disposable(self):
        coastline = self.cache / "terrarium_expanded/coastline/provider/6/1/2.bin.gz"
        coastline.parent.mkdir(parents=True)
        coastline.write_bytes(b"coastline")
        preserved = [
            self.runtime / "config/terrarium.json",
            self.cache / "terrarium_expanded/terrain/bad_tile_registry/registry.bin",
            self.download.parent / "notes.txt",
            self.output / "worker-result.json",
            self.output / "tiles/height.bin.gz",
        ]
        for path in preserved:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"retained")
        result = self.cleanup()
        self.assertEqual("cleaned", result["status"])
        self.assertEqual(2, result["removedFiles"])
        self.assertEqual(len(b"downloaded terraincoastline"), result["removedBytes"])
        self.assertFalse(self.download.exists())
        self.assertFalse(coastline.exists())
        self.assertTrue(all(path.read_bytes() == b"retained" for path in preserved))
        self.assertTrue(self.marker.exists())

    def test_retention_and_unconfirmed_exit_preserve_downloads(self):
        self.assertEqual("retained", self.cleanup(keep=True)["status"])
        self.assertEqual("deferred", self.cleanup(finished=False)["status"])
        self.assertTrue(self.download.exists())

    def test_closed_worker_partials_and_missing_markers_are_disposable(self):
        partial = self.download.with_name("3.png.part")
        missing = self.download.with_name("4.png.missing")
        unrelated = self.download.with_name("notes.tmp")
        for path in (partial, missing, unrelated):
            path.write_bytes(b"cache metadata")
        result = self.cleanup()
        self.assertEqual(3, result["removedFiles"])
        self.assertFalse(partial.exists())
        self.assertFalse(missing.exists())
        self.assertTrue(unrelated.exists())

    def test_live_worker_is_preserved_even_after_launcher_returns(self):
        with child_lease(self.lock):
            result = cleanup_source_cache(
                self.output, keep_source_cache=False, worker_finished=True
            )
        self.assertEqual("deferred", result["status"])
        self.assertTrue(self.download.exists())

    def test_live_pid_in_old_marker_does_not_block_closed_cache_cleanup(self):
        self.owner["processId"] = os.getpid()
        self.write_owner()
        self.assertEqual("cleaned", self.cleanup()["status"])
        self.assertTrue(self.lock.exists())

    def test_local_worker_lease_prevents_cache_cleanup(self):
        with FileLease(self.lock):
            self.assertEqual("deferred", self.cleanup()["status"])
            self.assertTrue(self.download.exists())
        self.assertEqual("cleaned", self.cleanup()["status"])

    def test_legacy_runtime_without_worker_lock_preserves_downloads(self):
        self.lock.unlink()
        self.assertEqual("deferred", self.cleanup()["status"])
        self.assertTrue(self.download.exists())

    def test_missing_or_mismatched_owner_preserves_existing_cache(self):
        self.owner["cacheDirectory"] = str(self.output.parent)
        self.write_owner()
        self.assertEqual("unmanaged", self.cleanup()["status"])
        self.marker.unlink()
        self.assertEqual("unmanaged", self.cleanup()["status"])
        self.assertTrue(self.download.exists())

    def test_redirected_cache_cannot_delete_external_files(self):
        outside = self.output.parent / "outside"
        outside.mkdir()
        external = outside / "valuable.png"
        external.write_bytes(b"keep")
        link = self.download.parent / "redirect"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except OSError as error:
            if os.name != "nt":
                self.skipTest(f"Directory symlinks unavailable: {error}")
            subprocess.run(
                ["cmd", "/d", "/c", "mklink", "/J", str(link), str(outside)],
                check=True,
                capture_output=True,
            )
        self.assertEqual("deferred", self.cleanup()["status"])
        self.assertEqual(b"keep", external.read_bytes())
        self.assertTrue(self.download.exists())


if __name__ == "__main__":
    unittest.main()
