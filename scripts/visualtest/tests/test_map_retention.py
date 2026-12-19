"""Compact evidence and scratch-ownership checks using disposable file fixtures."""

import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import map_retention as retention


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def png(alpha=255):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    rows = b"".join(b"\0" + bytes((80, 100, 130, alpha)) * 16 for _ in range(16))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


class MapRetentionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.owned_root = self.root / "build/visual-tests"
        self.owned_root.mkdir(parents=True)
        self.destination = self.root / "survey/maps/run-1"

    def make_run(self, *, identifier="run-1", owned=False, alpha=255):
        source = self.owned_root / identifier
        source.mkdir()
        if owned:
            retention.claim_map_scratch(
                source, expected_run_id=identifier, owned_root=self.owned_root
            )
        bounds = {"minX": -16, "minZ": -16, "maxXExclusive": 0, "maxZExclusive": 0}
        scenario = {
            "id": "map-fixture",
            "seed": "7123456",
            "region": {"blockBounds": bounds},
            "captures": [],
            "expectations": [],
        }
        write(source / "scenario.json", scenario)
        image = source / "images/surface.png"
        image.parent.mkdir()
        image.write_bytes(png(alpha))
        raster = {
            "path": "images/surface.png",
            "sha256": retention._sha(image),
            "width": 16,
            "height": 16,
            "coveredColumns": 256,
            "complete": True,
        }
        render = {
            "status": "complete",
            "preRenderSaveCompleted": True,
            "renderCompleted": True,
            "bounds": bounds,
            "raster": raster,
        }
        manifest = {
            "runId": identifier,
            "scenarioId": scenario["id"],
            "requestedSeed": scenario["seed"],
            "scenarioSha256": retention._sha(source / "scenario.json"),
            "evidenceMode": "maps",
            "finishedAt": "2026-12-12T23:00:00Z",
            "serverClosedNormally": True,
            "liveSaveCompleted": True,
            "region": {"interior": bounds, "completion": {"complete": True}},
            "squaremap": render,
        }
        write(source / "manifest.json", manifest)
        write(source / "results.json", {"runId": identifier, "status": "passed"})
        write(
            source / "launch-status.json",
            {
                "run_id": identifier,
                "status": "success",
                "finished_at": "2026-12-12T23:00:01Z",
            },
        )
        write(source / "configuration/squaremap/render.json", render)
        write(source / "configuration/resolved-earth-preset.json", {"zoom": 8})
        write(
            source / "configuration/source-identity.json",
            {"mappingResources": "fixture"},
        )
        (source / "configuration/squaremap/config.yml").write_text(
            "config-version: 2\n"
        )
        (source / "logs").mkdir()
        (source / "logs/latest.log").write_text("normal map completion\n")
        for relative in [
            "runtime/earth-world/level.dat",
            "runtime/terrarium/tiles/source.png",
            "data/columns.json.gz",
            "captures/overview.png",
        ]:
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"omitted original bytes")
        (source / "report.html").write_text(
            '<a href="runtime/earth-world/level.dat">Saved world</a>'
        )
        manifest["resolvedPresetSha256"] = retention._sha(
            source / "configuration/resolved-earth-preset.json"
        )
        manifest["artifacts"] = [
            {
                "path": relative,
                "bytes": (source / relative).stat().st_size,
                "sha256": retention._sha(source / relative),
                "complete": True,
            }
            for relative in sorted(
                (
                    retention.REQUIRED
                    - {"manifest.json", "results.json", "launch-status.json"}
                )
                | {"logs/latest.log", "report.html"}
            )
        ]
        write(source / "manifest.json", manifest)
        return source

    def export(self, source):
        return retention.export_map_run(
            source, self.destination, expected_run_id=source.name
        )

    def discard(self, source):
        return retention.discard_map_scratch(
            source,
            self.destination / retention.RECEIPT,
            expected_run_id=source.name,
            owned_root=self.owned_root,
        )

    def set_backend(self, source, requested="auto", resolved="server"):
        identity = {"requestedBackend": requested, "resolvedBackend": resolved}
        for filename in ("manifest.json", "results.json", "launch-status.json"):
            value = json.loads((source / filename).read_text())
            write(source / filename, {**value, **identity})
        write(source / "launch.json", {"run_id": source.name, **identity})
        if resolved == "server":
            write(
                source / "shutdown.json",
                {"runId": source.name, "status": "stopped", **identity},
            )
            write(
                source / "saved-settings.json",
                {"runId": source.name, "verified": True, **identity},
            )
        return identity

    def test_compact_export_retains_and_verifies_backend_identity(self):
        source = self.make_run()
        identity = self.set_backend(source)
        result = self.export(source)
        for name, value in identity.items():
            self.assertEqual(value, result[name])
        self.assertEqual(result, retention.verify_map_export(self.destination))
        for filename in ("shutdown.json", "saved-settings.json"):
            self.assertEqual(
                (source / filename).read_bytes(),
                (self.destination / filename).read_bytes(),
            )
        result["resolvedBackend"] = "client"
        write(self.destination / retention.RECEIPT, result)
        with self.assertRaisesRegex(ValueError, "backend differs"):
            retention.verify_map_export(self.destination)

    def test_server_export_requires_verified_matching_shutdown_and_saved_settings(self):
        for index, (filename, replacement) in enumerate(
            (
                ("shutdown.json", None),
                ("saved-settings.json", None),
                ("shutdown.json", {"status": "stopping"}),
                ("saved-settings.json", {"verified": False}),
                ("saved-settings.json", {"verified": 1}),
                ("shutdown.json", {"runId": "other-run"}),
                ("saved-settings.json", {"runId": "other-run"}),
                (
                    "shutdown.json",
                    {"requestedBackend": "client", "resolvedBackend": "client"},
                ),
                (
                    "saved-settings.json",
                    {"requestedBackend": "client", "resolvedBackend": "client"},
                ),
            )
        ):
            with self.subTest(filename=filename, replacement=replacement):
                source = self.make_run(identifier=f"server-{index}")
                self.set_backend(source)
                path = source / filename
                if replacement is None:
                    path.unlink()
                else:
                    write(path, {**json.loads(path.read_text()), **replacement})
                with self.assertRaises((OSError, ValueError)):
                    self.export(source)
                self.assertTrue(source.is_dir())
                self.assertFalse(self.destination.exists())

    def test_explicit_client_export_preserves_legacy_receipt_requirements(self):
        source = self.make_run()
        self.set_backend(source, requested="client", resolved="client")
        self.assertEqual("complete", self.export(source)["status"])
        self.assertFalse((source / "shutdown.json").exists())
        self.assertFalse((source / "saved-settings.json").exists())

    def test_inconsistent_or_missing_launch_backend_preserves_producer(self):
        source = self.make_run()
        self.set_backend(source)
        write(
            source / "launch.json",
            {"requestedBackend": "client", "resolvedBackend": "client"},
        )
        with self.assertRaisesRegex(ValueError, "backend differs"):
            self.export(source)
        self.assertTrue(source.is_dir())
        self.assertFalse(self.destination.exists())
        (source / "launch.json").unlink()
        with self.assertRaises(OSError):
            self.export(source)
        self.assertTrue(source.is_dir())

    def test_compact_export_retains_exact_map_and_configuration_but_not_worlds(self):
        source = self.make_run()
        result = self.export(source)
        self.assertEqual("complete", result["status"])
        self.assertEqual(256, result["renderedColumns"])
        self.assertEqual(result, retention.verify_map_export(self.destination))
        for row in result["files"]:
            target = self.destination / row["path"]
            self.assertEqual(
                row["sha256"], hashlib.sha256(target.read_bytes()).hexdigest()
            )
            if row["origin"] == "producer":
                self.assertEqual(
                    (source / row["path"]).read_bytes(), target.read_bytes()
                )
        self.assertEqual(
            sum(row["bytes"] for row in result["files"]), result["retainedBytes"]
        )
        self.assertFalse((self.destination / "runtime").exists())
        self.assertFalse((self.destination / "data").exists())
        self.assertFalse((self.destination / "captures").exists())
        report = (self.destination / "report.html").read_text(encoding="utf-8")
        self.assertNotIn('href="runtime/', report)
        self.assertIn("not evaluated", report)
        self.assertTrue((source / "runtime/earth-world/level.dat").exists())

    def test_cleanup_requires_verified_fresh_ownership_and_is_idempotent(self):
        source = self.make_run(owned=True)
        self.export(source)
        self.assertEqual("discarded", self.discard(source)["status"])
        self.assertFalse(source.exists())
        self.assertEqual("already-absent", self.discard(source)["status"])
        self.assertEqual(
            "complete", retention.verify_map_export(self.destination)["status"]
        )

    def test_preexisting_closed_run_cannot_be_claimed_or_deleted(self):
        source = self.make_run()
        with self.assertRaisesRegex(ValueError, "fresh nonterminal"):
            retention.claim_map_scratch(
                source, expected_run_id=source.name, owned_root=self.owned_root
            )
        self.export(source)
        with self.assertRaisesRegex(ValueError, "fresh-run ownership"):
            self.discard(source)
        self.assertTrue(source.exists())

    def test_failed_active_and_unsaved_producers_are_not_exported(self):
        for key in (
            "failed",
            "active",
            "open",
            "unsaved",
            "incomplete-generation",
            "diagnostics",
        ):
            with self.subTest(key=key):
                source = self.make_run(identifier="run-" + key)
                manifest = retention._read(source / "manifest.json")
                if key == "failed":
                    write(
                        source / "results.json",
                        {"runId": source.name, "status": "failed"},
                    )
                elif key == "active":
                    (source / "launch-status.json").unlink()
                elif key == "open":
                    manifest["serverClosedNormally"] = False
                elif key == "unsaved":
                    manifest["liveSaveCompleted"] = False
                elif key == "incomplete-generation":
                    manifest["region"]["completion"]["complete"] = False
                else:
                    manifest["evidenceMode"] = "diagnostics"
                write(source / "manifest.json", manifest)
                with self.assertRaises((ValueError, FileNotFoundError)):
                    retention.export_map_run(
                        source, self.destination, expected_run_id=source.name
                    )
                self.assertFalse(self.destination.exists())
                self.assertTrue(source.exists())

    def test_missing_or_nonopaque_map_is_not_complete_evidence(self):
        source = self.make_run(alpha=0)
        with self.assertRaisesRegex(ValueError, "opaque"):
            self.export(source)
        (source / "images/surface.png").unlink()
        with self.assertRaisesRegex(ValueError, "missing images/surface.png"):
            self.export(source)

    def test_input_and_renderer_identity_mismatches_are_rejected(self):
        for field in ("scenarioSha256", "requestedSeed", "scenarioId", "squaremap"):
            with self.subTest(field=field):
                source = self.make_run(identifier="run-" + field.lower())
                manifest = retention._read(source / "manifest.json")
                manifest[field] = {} if field == "squaremap" else "different"
                write(source / "manifest.json", manifest)
                with self.assertRaises(ValueError):
                    retention.export_map_run(source, self.destination)

    def test_corrupt_export_never_authorizes_scratch_deletion(self):
        source = self.make_run(owned=True)
        self.export(source)
        (self.destination / "images/surface.png").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "bytes differ"):
            self.discard(source)
        self.assertTrue(source.exists())

    def test_source_change_after_export_preserves_scratch(self):
        source = self.make_run(owned=True)
        self.export(source)
        manifest = retention._read(source / "manifest.json")
        manifest["changedAfterExport"] = True
        write(source / "manifest.json", manifest)
        with self.assertRaisesRegex(ValueError, "changed after"):
            self.discard(source)
        self.assertTrue(source.exists())

    def test_configuration_modified_before_export_is_not_reblessed(self):
        for relative in (
            "configuration/resolved-earth-preset.json",
            "configuration/source-identity.json",
            "logs/latest.log",
        ):
            with self.subTest(relative=relative):
                source = self.make_run(
                    identifier="run-" + str(len(list(self.owned_root.iterdir())))
                )
                (source / relative).write_text('{"modified":true}\n')
                with self.assertRaisesRegex(ValueError, "original producer artifact"):
                    self.export(source)
                self.assertFalse(self.destination.exists())

    def test_configuration_modified_after_export_is_preserved_for_inspection(self):
        source = self.make_run(owned=True)
        self.export(source)
        (source / "configuration/source-identity.json").write_text(
            '{"modified":true}\n'
        )
        with self.assertRaisesRegex(ValueError, "original producer artifact"):
            self.discard(source)
        self.assertTrue(source.exists())

    def test_uninventoried_launcher_change_after_export_prevents_cleanup(self):
        source = self.make_run(owned=True)
        self.export(source)
        launch = source / "launch-status.json"
        launch.write_text(launch.read_text() + "\n")
        with self.assertRaisesRegex(ValueError, "changed after compact publication"):
            self.discard(source)
        self.assertTrue(source.exists())

    def test_origin_label_cannot_hide_original_configuration(self):
        source = self.make_run()
        self.export(source)
        receipt = retention._read(self.destination / retention.RECEIPT)
        row = next(
            row
            for row in receipt["files"]
            if row["path"] == "configuration/source-identity.json"
        )
        row["origin"] = "derived"
        write(self.destination / retention.RECEIPT, receipt)
        with self.assertRaisesRegex(ValueError, "derived-file policy"):
            retention.verify_map_export(self.destination)

    def test_other_controller_and_changed_ownership_preserve_scratch(self):
        source = self.make_run(owned=True)
        self.export(source)
        owner = retention._read(source / retention.OWNERSHIP)
        owner["token"] = "0" * 32
        write(source / retention.OWNERSHIP, owner)
        with self.assertRaisesRegex(ValueError, "ownership changed"):
            self.discard(source)
        with patch.object(retention.os, "getpid", return_value=os.getpid() + 1):
            with self.assertRaisesRegex(ValueError, "fresh-run ownership"):
                self.discard(source)
        self.assertTrue(source.exists())

    def test_scratch_target_must_be_exact_child_of_named_build_root(self):
        source = self.make_run(owned=True)
        self.export(source)
        for target in (self.owned_root, self.root, source.parent / "another-run"):
            with self.subTest(target=target):
                with self.assertRaises(ValueError):
                    retention.discard_map_scratch(
                        target,
                        self.destination / retention.RECEIPT,
                        expected_run_id=source.name,
                        owned_root=self.owned_root,
                    )
        self.assertTrue(source.exists())

    def test_existing_destination_is_preserved(self):
        source = self.make_run()
        self.destination.mkdir(parents=True)
        sentinel = self.destination / "existing.txt"
        sentinel.write_text("preserve")
        with self.assertRaisesRegex(ValueError, "existing map destination"):
            self.export(source)
        self.assertEqual("preserve", sentinel.read_text())

    def test_copy_failure_leaves_partial_receipt_and_never_deletes_source(self):
        source = self.make_run(owned=True)
        with patch.object(
            retention.shutil, "copyfileobj", side_effect=OSError("fixture interruption")
        ):
            with self.assertRaisesRegex(ValueError, "staging retained"):
                self.export(source)
        self.assertFalse(self.destination.exists())
        partial = list(self.destination.parent.glob(".map-*.partial"))
        self.assertEqual(1, len(partial))
        receipt = retention._read(partial[0] / retention.RECEIPT)
        self.assertEqual("partial", receipt["status"])
        self.assertIn("fixture interruption", receipt["failure"])
        self.assertTrue(source.exists())

    def test_undeclared_and_traversal_files_are_rejected(self):
        source = self.make_run()
        self.export(source)
        extra = self.destination / "extra.txt"
        extra.write_text("unexpected")
        with self.assertRaisesRegex(ValueError, "exact retention inventory"):
            retention.verify_map_export(self.destination)
        extra.unlink()
        receipt = retention._read(self.destination / retention.RECEIPT)
        receipt["files"][0]["path"] = "../outside.txt"
        write(self.destination / retention.RECEIPT, receipt)
        with self.assertRaisesRegex(ValueError, "escapes"):
            retention.verify_map_export(self.destination)

    def test_long_nested_datapack_paths_fit_short_staging_directory(self):
        identifier = "20261213-025443-ae59e854"
        source = self.make_run(identifier=identifier)
        relative = "configuration/datapack/server-earth/data/terrarium_expanded/worldgen/world_preset/earth.json"
        path = source / relative
        write(path, {"generator": "retained original configuration"})
        manifest = retention._read(source / "manifest.json")
        manifest["artifacts"].append(
            {
                "path": relative,
                "bytes": path.stat().st_size,
                "sha256": retention._sha(path),
                "complete": True,
            }
        )
        write(source / "manifest.json", manifest)
        template = self.root / "p" / "maps" / identifier / relative
        padding = max(1, 241 - len(str(template)))
        self.destination = self.root / ("p" * padding) / "maps" / identifier
        old_staging = self.destination.with_name(f".{identifier}.{'a' * 32}.partial")
        self.assertGreater(len(str(old_staging / relative)), 260)
        self.export(source)
        self.assertEqual(path.read_bytes(), (self.destination / relative).read_bytes())
        self.assertEqual(
            "complete", retention.verify_map_export(self.destination)["status"]
        )

    def test_linked_unretained_runtime_blocks_recursive_cleanup(self):
        source = self.make_run(owned=True)
        self.export(source)
        preserved = self.root / "player-world"
        preserved.mkdir()
        (preserved / "keep.txt").write_text("preserved")
        try:
            (source / "runtime/linked-world").symlink_to(
                preserved, target_is_directory=True
            )
        except OSError as error:
            if os.name != "nt":
                self.skipTest(f"Creating a test symlink is unavailable: {error}")
            import _winapi

            try:
                _winapi.CreateJunction(
                    str(preserved), str(source / "runtime/linked-world")
                )
            except OSError as junction_error:
                self.skipTest(
                    f"Creating a test junction is unavailable: {junction_error}"
                )
        with self.assertRaisesRegex(ValueError, "Linked/reparse"):
            self.discard(source)
        self.assertEqual("preserved", (preserved / "keep.txt").read_text())
        self.assertTrue(source.exists())


if __name__ == "__main__":
    unittest.main()
