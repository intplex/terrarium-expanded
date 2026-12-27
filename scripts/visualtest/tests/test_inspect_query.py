"""Exact offline coordinate traversal and bounded continuation work."""

from itertools import islice
from pathlib import Path
from types import SimpleNamespace
import base64
import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
from inspect_query import (  # noqa: E402
    MAX_SCAN,
    _encoded,
    _followup,
    _offset,
    _selection,
    _token,
    rectangle_cells,
    run_inspection,
    transect_cells,
)


def grid(*, min_x=-5, min_z=-3, max_x=5, max_z=4, spacing=4):
    return dict(
        blockBounds=dict(
            minX=min_x, minZ=min_z, maxXExclusive=max_x, maxZExclusive=max_z
        ),
        blocksPerPixel=spacing,
        width=(max_x - min_x + spacing - 1) // spacing,
        height=(max_z - min_z + spacing - 1) // spacing,
    )


class InspectQueryTests(unittest.TestCase):
    def test_continuation_requires_an_integer_schema_version(self):
        for version in (True, 1.0):
            with self.subTest(version=version):
                document = dict(
                    schemaVersion=version, query="query", parent="parent", offset=1
                )
                token = base64.urlsafe_b64encode(json.dumps(document).encode()).decode()
                with self.assertRaises(ValueError):
                    _offset(token, "query", "parent")

    def test_fine_water_lead_selects_an_available_explicit_probe(self):
        source = SimpleNamespace(root=Path("retained-preview"), grid=grid(spacing=1))
        followup = _followup(
            source, dict(sampled=dict(x=-4, z=-2), rankKind="ocean-boundary")
        )
        self.assertEqual("available", followup["integrationStatus"])
        self.assertEqual("explicit-verification", followup["nextStep"])
        self.assertIn("--water-placement", followup["verificationArguments"])
        self.assertEqual(source.grid["blockBounds"], followup["blockBounds"])
        self.assertFalse(followup["executesAutomatically"])

    def test_negative_coarse_transect_and_reverse_visit_each_intersected_cell_once(
        self,
    ):
        endpoints = (-4, -2, 4, 3)
        expected = [(0, 0), (1, 0), (1, 1), (2, 1)]
        self.assertEqual(expected, list(transect_cells(grid(), endpoints)))
        self.assertEqual(
            expected[::-1],
            list(transect_cells(grid(), (*endpoints[2:], *endpoints[:2]))),
        )

    def test_transects_clip_to_parent_and_respect_half_open_edges(self):
        self.assertEqual(
            [(0, 0), (1, 0), (2, 0)], list(transect_cells(grid(), (-20, 0, 20, 0)))
        )
        self.assertEqual(
            [(2, 0), (1, 0), (0, 0)], list(transect_cells(grid(), (20, 0, -20, 0)))
        )
        self.assertEqual(
            [(1, 0), (1, 1)], list(transect_cells(grid(), (0, -20, 0, 20)))
        )
        self.assertEqual([], list(transect_cells(grid(), (-20, 4, 20, 4))))
        self.assertEqual(
            [(0, 0), (1, 0), (2, 0)], list(transect_cells(grid(), (-20, -3, 20, -3)))
        )

    def test_diagonal_corner_crossings_do_not_add_side_cells(self):
        unit = grid(min_x=0, min_z=0, max_x=4, max_z=4, spacing=1)
        expected = [(0, 0), (1, 1), (2, 2), (3, 3)]
        self.assertEqual(expected, list(transect_cells(unit, (0, 0, 3, 3))))
        self.assertEqual(expected[::-1], list(transect_cells(unit, (3, 3, 0, 0))))

    def test_interior_tangent_corner_is_excluded_but_requested_endpoints_retained(self):
        unit = grid(min_x=0, min_z=0, max_x=4, max_z=4, spacing=1)
        self.assertEqual([], list(transect_cells(unit, (-1, 1, 1, -1))))
        self.assertEqual([(0, 0)], list(transect_cells(unit, (-1, 1, 0, 0))))
        self.assertEqual([(0, 0)], list(transect_cells(unit, (0, 0, -1, 1))))

    def test_empty_and_zero_length_transects(self):
        self.assertEqual([], list(transect_cells(grid(), (-20, -20, -19, -19))))
        self.assertEqual([(1, 1)], list(transect_cells(grid(), (-1, 1, -1, 1))))
        self.assertEqual([], list(transect_cells(grid(), (5, 1, 5, 1))))

    def test_large_integer_transect_uses_exact_fraction_arithmetic(self):
        origin = 9_007_199_254_740_993
        precise = grid(min_x=origin, max_x=origin + 9, min_z=0, max_z=1)
        self.assertEqual(
            [(0, 0), (1, 0), (2, 0)],
            list(transect_cells(precise, (origin, 0, origin + 8, 0))),
        )

    def test_transect_scan_budget_rejects_excessive_traversal(self):
        long_grid = grid(min_x=0, min_z=0, max_x=MAX_SCAN + 4, max_z=1, spacing=1)
        with self.assertRaisesRegex(ValueError, "exceeds 262144"):
            list(transect_cells(long_grid, (0, 0, MAX_SCAN + 3, 0)))

    def test_rank_rejects_point_and_transect_combinations(self):
        for selection in (
            dict(at=[0, 0], transect=None),
            dict(at=None, transect=[0, 0, 1, 1]),
        ):
            with self.subTest(selection=selection):
                with self.assertRaisesRegex(ValueError, "--block-bounds only"):
                    _selection(
                        SimpleNamespace(
                            rank="height-step", block_bounds=None, **selection
                        )
                    )

    def test_rectangle_clips_negative_bounds_and_includes_partial_cells(self):
        bounds = dict(minX=-10, minZ=-2, maxXExclusive=0, maxZExclusive=2)
        self.assertEqual(
            [(0, 0), (1, 0), (0, 1), (1, 1)], list(rectangle_cells(grid(), bounds))
        )
        self.assertEqual(
            [(0, 1), (1, 1)], list(rectangle_cells(grid(), bounds, offset=2))
        )
        bounds.update(minX=10, maxXExclusive=20)
        self.assertEqual([], list(rectangle_cells(grid(), bounds)))

    def test_rectangle_deep_offset_indexes_directly(self):
        large = grid(min_x=0, min_z=0, max_x=4096, max_z=4096, spacing=1)
        cells = rectangle_cells(large, large["blockBounds"], offset=4096 * 4096 - 2)
        self.assertEqual([(4094, 4095), (4095, 4095)], list(islice(cells, 3)))

    def test_rectangle_continuation_decodes_only_returned_page_and_lookahead(self):
        large = grid(min_x=0, min_z=0, max_x=4096, max_z=4096, spacing=1)
        calls = []
        parent_digest = "a" * 64
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            def cell(column, row, fields=None):
                calls.append((column, row))
                return dict(
                    cell=dict(column=column, row=row),
                    sampled=dict(x=column, z=row),
                    fields={"terrainY": 10},
                    validity={"terrainY": "valid"},
                    status="observed",
                    evidence=[],
                )

            source = SimpleNamespace(
                root=root,
                index_path=root / "preview.json",
                index_sha256=parent_digest,
                index=dict(kind="preview", id="fixture"),
                grid=large,
                fields={"terrainY": {"units": "block-y"}},
                parent=dict(id="fixture", kind="preview", indexSha256=parent_digest),
                outcomes={"status": "complete"},
                coverage={"validSamples": 4096 * 4096},
                input_hashes={},
                cell=cell,
            )
            args = SimpleNamespace(
                bundle=str(root),
                at=None,
                transect=None,
                rank=None,
                block_bounds=[0, 0, 4096, 4096],
                limit=2,
                fields="terrainY",
                probe=None,
                output_level="normal",
                expectations=None,
                require_conclusion=False,
                output=None,
                invocation=[],
            )
            signature = hashlib.sha256(
                _encoded(
                    dict(
                        kind="rectangle",
                        requested={"blockBounds": large["blockBounds"]},
                        fields=["terrainY"],
                        limit=2,
                        probe=None,
                    )
                )
            ).hexdigest()
            args.continuation = _token(4096 * 4096 - 4, signature, parent_digest)
            with (
                patch("inspect_data.load_source", return_value=source),
                patch("inspect_query.digest", return_value=parent_digest),
            ):
                finding, code = run_inspection(args)
            self.assertEqual(0, code)
            self.assertEqual([(4092, 4095), (4093, 4095), (4094, 4095)], calls)
            self.assertEqual(2, finding["returnedRecords"])
            self.assertIsNotNone(finding["continuation"])


if __name__ == "__main__":
    unittest.main()
