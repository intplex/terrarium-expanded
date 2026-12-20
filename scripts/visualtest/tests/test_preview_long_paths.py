"""Long Java-produced Windows paths retain ordinary logical bundle references."""

import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
import preview_bundle as bundle
from test_preview import make_fixture, reference, write_json


class FilesystemPathTests(unittest.TestCase):
    def test_filesystem_adapter_is_idempotent_and_does_not_change_posix_paths(self):
        path = Path(tempfile.gettempdir()) / "preview adapter" / "nested.json"
        converted = bundle.filesystem_path(path)
        self.assertEqual(converted, bundle.filesystem_path(converted))
        if os.name == "nt":
            self.assertTrue(str(converted).startswith("\\\\?\\"))
            self.assertEqual(path.absolute(), bundle._logical_path(converted))
            unc = Path("\\\\example-server\\preview-share\\nested\\file.bin.gz")
            self.assertEqual(
                "\\\\?\\UNC\\example-server\\preview-share\\nested\\file.bin.gz",
                str(bundle.filesystem_path(unc)),
            )
        else:
            self.assertEqual(path, converted)

    @unittest.skipUnless(os.name == "nt", "Windows MAX_PATH acceptance")
    def test_real_long_path_numeric_worker_bundle_and_retained_resource(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        # Remove via the I/O adapter before TemporaryDirectory's ordinary cleanup.
        self.addCleanup(shutil.rmtree, bundle.filesystem_path(temporary.name))
        root = Path(temporary.name)
        for index in range(5):
            root /= f"regional-preview-segment-{index}-" + "x" * 44
        self.assertGreater(len(str(root)), 320)
        io_root = bundle.filesystem_path(root)
        scenario = io_root / "inputs/scenario.json"
        scenario_bytes = b'{"schemaVersion":1,"seed":"9007199254740993"}'
        scenario.parent.mkdir(parents=True)
        scenario.write_bytes(scenario_bytes)
        request = dict(
            schemaVersion=1,
            kind="preview-request",
            id="long-path-fixture",
            blocksPerPixel=4,
            scenarioSha256=hashlib.sha256(scenario_bytes).hexdigest(),
            codeIdentity={"status": "unavailable", "reason": "fixture"},
            layers=[],
        )
        _, tile_reference = make_fixture(io_root, request)
        result = bundle.read_json(root / "worker-result.json")
        inventory_path = io_root / result["inputs"]["inventory"]["path"]
        inventory = bundle.read_json(inventory_path)
        resource = (
            io_root
            / "inputs/resources/data/terrarium_expanded/worldgen/noise_settings/earth_overworld.json"
        )
        resource.parent.mkdir(parents=True)
        resource.write_bytes(b'{"retained":"resource bytes"}')
        resource_reference = reference(io_root, resource)
        resource_reference["bytes"] = resource.stat().st_size
        inventory["resources"] = [resource_reference]
        inventory["retainedRuntimeInputs"] = [resource_reference]
        write_json(inventory_path, inventory)
        result["inputs"]["inventory"] = reference(io_root, inventory_path)
        write_json(io_root / "worker-result.json", result)

        _, tile = bundle.verify_worker_result(root, request)
        self.assertEqual(
            [-3, 0, 12, 40, -100, 999], list(tile.planes["terrainY"].iter_values())
        )
        self.assertEqual(6, len(list(tile.sample_coordinates())))
        logical_tile = bundle.bundle_path(root, tile_reference["path"])
        self.assertFalse(str(logical_tile).startswith("\\\\?\\"))
        self.assertEqual(
            tile_reference["path"], logical_tile.relative_to(root).as_posix()
        )
        self.assertTrue(
            all(
                not str(plane.path).startswith("\\\\?\\")
                for plane in tile.planes.values()
            )
        )
        self.assertGreater(len(str(root / resource_reference["path"])), 400)
        self.assertEqual(
            resource_reference["sha256"],
            bundle.digest(root / resource_reference["path"]),
        )


if __name__ == "__main__":
    unittest.main()
