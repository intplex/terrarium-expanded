"""Retained-coordinate reader acceptance with real numeric receipts."""

import contextlib
import gzip
import io
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import visualtest.analysis.inspection as inspect_data
import visualtest.previews.bundle as bundle
import visualtest.previews.controller as preview
import visualtest.tests.support.regional as regional_tests
from visualtest.analysis.inspection import comparison as comparison_reader
from visualtest.analysis.inspection import source as inspection_source
from visualtest.previews.bundle import worker as bundle_worker
from visualtest.tests.test_preview import make_fixture, write_json
from visualtest.tests.test_preview_compare import build_fixture

SCRIPT_ROOT = Path(__file__).parents[1]


class InspectionDataTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def single(self):
        scenario = self.root / "scenario.json"
        write_json(scenario, dict(schemaVersion=1, seed="9007199254740993"))
        output = self.root / "single"

        def runner(path):
            make_fixture(output, bundle.read_json(path))
            return 0

        with (
            patch.object(
                preview,
                "code_identity",
                return_value=dict(status="unavailable", reason="fixture"),
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = preview.execute_preview(
                output,
                scenario=scenario,
                project=SCRIPT_ROOT.parents[1],
                bounds=None,
                spacing=4,
                layers="none",
                runner=runner,
            )
        self.assertEqual(0, code)
        return output

    def test_coarse_negative_coordinates_and_validity_are_lossless(self):
        source = inspect_data.load_source(self.single())
        record = source.cell(0, 0)
        self.assertEqual(dict(x=-3, z=-1), record["sampled"])
        self.assertEqual(-3, record["fields"]["terrainY"])
        self.assertIs(type(record["fields"]["terrainY"]), int)
        self.assertEqual("NONE", record["fields"]["waterBodyKind"])
        self.assertEqual("9007199254740993", source.input_hashes["seed"])
        dry = source.cell(
            1, 0, ["terrainY", "oceanMask", "mappedWaterSurfaceY", "absent"]
        )
        for name in ("terrainY", "oceanMask"):
            self.assertIs(type(dry["fields"][name]), int)
            self.assertEqual(0, dry["fields"][name])
            self.assertEqual("valid", dry["validity"][name])
        self.assertEqual("inapplicable", dry["validity"]["mappedWaterSurfaceY"])
        self.assertIsNone(dry["fields"]["mappedWaterSurfaceY"])
        self.assertEqual("unavailable", dry["validity"]["absent"])
        self.assertEqual(6, len(list(source.iter_cells())))

    def test_staggered_owners_share_row_bands_and_preserve_missing_reasons(self):
        grid = dict(
            width=8,
            height=512,
            blocksPerPixel=1,
            blockBounds=dict(minX=-5, minZ=-400, maxXExclusive=3, maxZExclusive=112),
        )
        owners = {}
        for key, left, top, right, bottom in (
            ("east", 5, 400, 8, 512),
            ("west", 0, 0, 2, 512),
            ("middle", 2, 400, 5, 512),
            ("north", 2, 0, 8, 400),
        ):
            owners[key] = dict(
                id=key,
                sampleWindow=dict(
                    minColumn=left,
                    minRow=top,
                    maxColumnExclusive=right,
                    maxRowExclusive=bottom,
                ),
            )
        outcomes = dict(
            east="interrupted", west="pending", north="failed", middle="pending"
        )
        index = dict(kind="preview-regional", id="bands", tileOutcomes=outcomes)
        path = self.root / "preview.json"
        write_json(path, index)
        source = inspect_data.InspectionSource(
            self.root,
            path,
            index,
            grid,
            {"terrainY": {}},
            owners=owners,
        )
        self.assertEqual((0, 400, 512), source._row_starts)
        self.assertEqual([], list(source.verified_owners()))
        for x, z, expected in (
            (0, 0, "west"),
            (1, 511, "west"),
            (2, 399, "north"),
            (2, 400, "middle"),
            (4, 511, "middle"),
            (5, 400, "east"),
            (7, 511, "east"),
        ):
            with self.subTest(x=x, z=z):
                self.assertEqual(expected, source.owner_id_at(x, z))
                self.assertEqual(
                    "tile-" + outcomes[expected],
                    source.cell(x, z)["missingReasons"]["terrainY"],
                )
        for x, z in ((-1, 0), (8, 0), (0, -1), (0, 512)):
            self.assertIsNone(source.owner_id_at(x, z))

    def test_mutated_index_and_unsupported_version_are_rejected(self):
        root = self.single()
        source = inspect_data.load_source(root)
        index = bundle.read_json(root / "preview.json")
        index["extra"] = True
        write_json(root / "preview.json", index)
        with self.assertRaisesRegex(ValueError, "changed"):
            source.assert_unchanged()
        index["schemaVersion"] = 2
        write_json(root / "preview.json", index)
        with self.assertRaisesRegex(ValueError, "version 1"):
            inspect_data.load_source(root)

    def test_comparison_decodes_direction_and_missing_pairs(self):
        root = build_fixture(self.root / "comparison")
        source = inspect_data.load_source(
            root, dict(minX=-1, minZ=-1, maxXExclusive=0, maxZExclusive=0)
        )
        loss = source.cell(1, 0, ["waterPresence", "effectiveSolidTopY"])
        self.assertEqual("wet → dry", loss["fields"]["waterPresence"])
        self.assertEqual(0, loss["fields"]["effectiveSolidTopY"])
        self.assertEqual(1, len(source._cache["effectiveSolidTopY"][0]))
        missing = inspect_data.load_source(root).cell(4, 0, ["effectiveSolidTopY"])
        self.assertEqual("unobserved", missing["validity"]["effectiveSolidTopY"])
        self.assertIsNone(missing["fields"]["effectiveSolidTopY"])

    def test_comparison_payload_changed_after_open_is_rejected(self):
        root = build_fixture(self.root / "comparison")
        source = inspect_data.load_source(root)
        path = root / source._comparison["effectiveSolidTopY"]["path"]
        path.write_bytes(path.read_bytes()[:-2])
        with self.assertRaisesRegex(ValueError, "Truncated|SHA-256"):
            source.cell(0, 0, ["effectiveSolidTopY"])

    def test_comparison_sparse_page_retains_only_selected_values_and_missing_codes(
        self,
    ):
        root = build_fixture(self.root / "comparison")
        source = inspect_data.load_source(root)
        source.select_cells([(4, 0), (0, 0), (4, 0)])
        self.assertEqual([0, 4], source._selected_indexes)
        self.assertEqual(
            -2,
            source.cell(0, 0, ["effectiveSolidTopY"])["fields"]["effectiveSolidTopY"],
        )
        missing = source.cell(4, 0, ["effectiveSolidTopY"])
        self.assertEqual("unobserved", missing["validity"]["effectiveSolidTopY"])
        self.assertIsNone(missing["fields"]["effectiveSolidTopY"])
        self.assertEqual(
            [2, 2], [len(values) for values in source._cache["effectiveSolidTopY"]]
        )
        self.assertEqual(18, source._comparison_cache_bytes)
        with self.assertRaisesRegex(ValueError, "outside the selected page"):
            source.cell(1, 0, ["effectiveSolidTopY"])
        full = inspect_data.load_source(root)
        full.cell(0, 0, ["effectiveSolidTopY"])
        self.assertEqual(
            [5, 5], [len(values) for values in full._cache["effectiveSolidTopY"]]
        )
        source.select_cells([(1, 0)])
        self.assertEqual(0, source._comparison_cache_bytes)
        self.assertEqual(
            0, source.cell(1, 0, ["effectiveSolidTopY"])["fields"]["effectiveSolidTopY"]
        )
        self.assertEqual(
            [1, 1], [len(values) for values in source._cache["effectiveSolidTopY"]]
        )
        source.select_cells([])
        self.assertEqual({}, source._cache)
        self.assertEqual(0, source._comparison_cache_bytes)

    def test_comparison_sparse_page_coordinates_are_bounded_and_inside_window(self):
        root = build_fixture(self.root / "comparison")
        source = inspect_data.load_source(
            root, dict(minX=-1, minZ=-1, maxXExclusive=0, maxZExclusive=0)
        )
        for coordinates in ([(0, 0)], [(True, 0)], [(1,)], [(1, 0)] * 1002):
            with self.subTest(coordinates=coordinates[:2]):
                with self.assertRaises(ValueError):
                    source.select_cells(coordinates)
        source.select_cells([(1, 0)])
        self.assertEqual(
            "wet → dry", source.cell(1, 0, ["waterPresence"])["fields"]["waterPresence"]
        )

    def test_full_comparison_window_fails_cache_budget_before_decoding(self):
        index_path = self.root / "comparison.json"
        write_json(
            index_path,
            dict(schemaVersion=1, kind="preview-comparison", id="cache-budget"),
        )
        large_grid = dict(
            width=4096,
            height=4096,
            blocksPerPixel=1,
            blockBounds=dict(minX=0, minZ=0, maxXExclusive=4096, maxZExclusive=4096),
        )
        metadata = dict(
            path="never-open.bin.gz",
            primitive="int64",
            validity=dict(path="never-valid.bin.gz", primitive="uint8"),
        )
        source = inspect_data.InspectionSource(
            self.root,
            index_path,
            bundle.read_json(index_path),
            large_grid,
            {"terrainY": {"units": "block-y-delta"}},
            comparison={"terrainY": metadata},
        )
        with patch.object(
            comparison_reader,
            "_decode_comparison",
            side_effect=AssertionError("must not decode"),
        ):
            with self.assertRaisesRegex(ValueError, "128 MiB"):
                source.cell(0, 0, ["terrainY"])
        self.assertEqual({}, source._cache)

    def test_comparison_cache_cap_accounts_for_all_cached_fields(self):
        root = build_fixture(self.root / "comparison")
        source = inspect_data.load_source(root)
        with patch.object(inspection_source, "MAX_COMPARISON_CACHE_BYTES", 60):
            source.cell(0, 0, ["terrainY"])
            self.assertEqual(45, source._comparison_cache_bytes)
            with patch.object(
                comparison_reader,
                "_decode_comparison",
                side_effect=AssertionError("must not decode"),
            ):
                with self.assertRaisesRegex(ValueError, "128 MiB"):
                    source.cell(0, 0, ["effectiveSolidTopY"])
        self.assertEqual(45, source._comparison_cache_bytes)

    def test_sparse_decoder_retains_integer_fragments_across_stream_chunk_edges(self):
        count = 20000
        values = [-(index << 32) + index for index in range(count)]
        payload = b"".join(struct.pack("<q", value) for value in values)
        path = self.root / "stream.bin.gz"
        # Uncompressed deflate blocks ensure 64 KiB compressed reads cut through
        # individual int64s instead of aligning decoded fragments to primitives.
        path.write_bytes(gzip.compress(payload, compresslevel=0, mtime=0))
        metadata = dict(primitive="int64", sha256=bundle.digest(path))
        selected = [0, 8190, 8191, 8192, 8193, 16380, 16383, 19999]
        decoded = inspect_data._decode_comparison(
            path, metadata, count, (0, 0, count, 1, count), selected
        )
        self.assertEqual([values[index] for index in selected], list(decoded))
        self.assertEqual(len(selected), len(decoded))

    def test_sparse_decoder_validates_unselected_bytes_and_trailing_streams(self):
        path = self.root / "integrity.bin.gz"
        payload = struct.pack("<5q", 1, 2, 3, 4, 5)
        path.write_bytes(gzip.compress(payload, mtime=0))
        metadata = dict(primitive="int64", sha256=bundle.digest(path))
        path.write_bytes(gzip.compress(struct.pack("<5q", 1, 2, 3, 4, 6), mtime=0))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            inspect_data._decode_comparison(path, metadata, 5, (0, 0, 5, 1, 5), [0])
        path.write_bytes(gzip.compress(payload, mtime=0) + gzip.compress(b"", mtime=0))
        metadata["sha256"] = bundle.digest(path)
        with self.assertRaisesRegex(ValueError, "trailing"):
            inspect_data._decode_comparison(path, metadata, 5, (0, 0, 5, 1, 5), [0])


class InspectionRegionalTests(unittest.TestCase):
    plan = regional_tests.RegionalCase.plan
    runner = regional_tests.RegionalCase.runner
    execute = regional_tests.RegionalCase.execute

    def setUp(self):
        regional_tests.RegionalCase.setUp(self)

    def test_partial_missing_owners_remain_explicit(self):
        self.plan(tile_blocks=32, spacing=8, layers="none")
        self.execute()
        source = inspect_data.load_source(self.output)
        records = list(source.iter_cells(fields=["terrainY"]))
        self.assertTrue(any(record["status"] == "missing" for record in records))
        self.assertTrue(any(record["status"] == "observed" for record in records))
        self.assertEqual(source.grid["width"] * source.grid["height"], len(records))
        self.assertEqual("partial", source.outcomes["status"])

    def test_rectangle_skips_unrelated_numeric_payloads(self):
        plan = self.plan(tile_blocks=32, spacing=8, layers="none")
        self.execute(max_tiles=20)
        first = plan["tiles"][0]
        spacing, grid = plan["blocksPerPixel"], plan["globalGrid"]
        selection = dict(
            minX=grid["blockBounds"]["minX"]
            + first["sampleWindow"]["minColumn"] * spacing,
            minZ=grid["blockBounds"]["minZ"]
            + first["sampleWindow"]["minRow"] * spacing,
        )
        selection.update(
            maxXExclusive=selection["minX"] + 1, maxZExclusive=selection["minZ"] + 1
        )
        index = bundle.read_json(self.output / "preview.json")
        unrelated = next(
            record for record in index["tiles"] if record["id"] != first["id"]
        )
        worker_path = self.output / unrelated["workerResult"]["path"]
        worker = bundle.read_json(worker_path)
        receipt = bundle.read_json(worker_path.parent / worker["tile"]["path"])
        payload = worker_path.parent / receipt["fields"]["terrainY"]["path"]
        payload.write_bytes(b"corrupt unrelated numeric payload")
        with patch.object(
            bundle_worker,
            "verify_worker_result",
            wraps=bundle_worker.verify_worker_result,
        ) as verify:
            source = inspect_data.load_source(self.output, block_bounds=selection)
            self.assertEqual(1, verify.call_count)
        self.assertEqual(
            "observed", next(source.iter_cells(selection, ["terrainY"]))["status"]
        )
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            inspect_data.load_source(self.output)


if __name__ == "__main__":
    unittest.main()
