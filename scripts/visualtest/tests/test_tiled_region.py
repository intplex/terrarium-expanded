"""Native tiled publication keeps queries and relief aligned across physical owners."""

import base64
import contextlib
import gzip
import io
import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

import numpy as np

from visualtest.maps.map_viewer import _fields, _read_rgba
from visualtest.maps.preview_layers import LAYER_NAMES
from visualtest.maps.tiled.native import NativeSource
from visualtest.maps.tiled.publisher import publish_tiled_region
from visualtest.previews.bundle import read_json
from visualtest.previews.produced import load_produced_tile
from visualtest.tests.support.regional import RegionalCase, bounds
from visualtest.tests.test_preview import reference, write_json


def unpack(path):
    text = path.read_text(encoding="ascii")
    identifier, encoded = json.loads(
        "[" + text[len("TerrainViewerPackedData(") : -3] + "]"
    )
    payload = json.loads(gzip.decompress(base64.b64decode(encoded)))
    assert identifier == payload["id"]
    return payload


class TiledRegionTests(RegionalCase):
    def setUp(self):
        super().setUp()
        # This fixture appends biome planes before publishing terminal metadata.
        # Collection starts at the final drain, after the synthetic task is built.
        collector = patch(
            "visualtest.previews.regional.collection.ReceiptCollector.start"
        )
        collector.start()
        self.addCleanup(collector.stop)

    def runner(self, path):
        result = super().runner(path)
        for task in read_json(path)["tasks"]:
            if "biomes" not in read_json(Path(task["request"]))["layers"]:
                continue
            attempt = Path(task["request"]).parent
            worker = read_json(attempt / "worker-result.json")
            receipt_path = attempt / worker["tile"]["path"]
            receipt = read_json(receipt_path)
            height, width = receipt["grid"]["height"], receipt["grid"]["width"]
            metadata = dict(
                type="uint32",
                shape=[height, width],
                validity="biomeIdValid",
                dictionary=["minecraft:plains"],
                units="registry-id-index",
                decodedLength=height * width * 4,
            )
            plane = receipt_path.parent / "biomeId.bin.gz"
            plane.write_bytes(gzip.compress(bytes(height * width * 4), mtime=0))
            receipt["fields"]["biomeId"] = dict(reference(attempt, plane), **metadata)
            receipt["biomeSampling"] = dict(
                label="Surface biome source",
                policy="surface-only-quart-v1",
                quartCoordinates="floorDiv(sampleX,4), floorDiv(sampleZ,4)",
                sourceBlockCoordinates="QuartPos.toBlock(quartX), QuartPos.toBlock(quartZ)",
                quartY=0,
                undergroundDelegate=False,
            )
            if getattr(self, "sample_mask", False):
                columns = np.zeros((height, width), dtype=np.uint8)
                columns[::2, ::2] = 1
                path = attempt / receipt["fields"]["columnValid"]["path"]
                path.write_bytes(gzip.compress(columns.tobytes(), mtime=0))
                receipt["fields"]["columnValid"].update(reference(attempt, path))
                receipt["statistics"]["validSamples"] = int(columns.sum())
                worker["statistics"] = receipt["statistics"]
            else:
                columns = np.ones((height, width), dtype=np.uint8)
            valid_plane = receipt_path.parent / "biomeIdValid.bin.gz"
            valid_plane.write_bytes(gzip.compress(columns.tobytes(), mtime=0))
            receipt["fields"]["biomeIdValid"] = dict(
                reference(attempt, valid_plane),
                type="uint8",
                shape=[height, width],
                role="validity",
                units="validity-code",
                codes={"0": "unobserved", "1": "valid", "2": "inapplicable"},
                decodedLength=height * width,
            )
            write_json(receipt_path, receipt)
            worker["tile"] = reference(attempt, receipt_path)
            write_json(attempt / "worker-result.json", worker)
        return result

    def produced(self):
        index = read_json(self.output / "preview.json")
        tiles = {
            record["id"]: load_produced_tile(
                (self.output / record["request"]["path"]).parent
            )[1]
            for record in index["tiles"]
        }
        return index, tiles

    def test_dense_generation_preserves_every_native_query_and_all_layers(self):
        self.plan(tile_blocks=32, spacing=8, layers="all")
        self.assertEqual(0, self.execute(max_tiles=20))
        index, tiles = self.produced()
        self.assertEqual(set(LAYER_NAMES), set(index["layers"]))
        self.assertIn(
            "Strict majority of native block columns",
            index["layers"]["water"]["legend"]["conventions"]["overview"],
        )
        manifest = read_json(self.output / index["viewer"]["path"])
        self.assertEqual(1, manifest["grid"]["blocksPerPixel"])
        self.assertEqual(
            "continuous-area",
            next(layer for layer in manifest["layers"] if layer["id"] == "topography")[
                "levelPolicy"
            ],
        )
        self.assertTrue(manifest["ownerTiles"])
        for name in ("water", "coastline", "water-height", "bathymetry"):
            layer = next(item for item in manifest["layers"] if item["id"] == name)
            self.assertIn("uncertaintyLevels", layer)
            self.assertTrue((self.output / layer["overviewOverlay"]).is_file())
        source = NativeSource(
            self.output, read_json(self.output / "plan.json"), index["tiles"], tiles
        )
        payloads = [
            unpack(self.output / record["path"]) for record in manifest["dataTiles"]
        ]
        self.assertEqual(
            48 * 48,
            sum(record["window"][2] * record["window"][3] for record in payloads),
        )
        for owner in source.owners.values():
            expected = _fields(owner.tile)
            x, y, width, height = owner.window
            payload = next(
                item
                for item in payloads
                if item["window"][0] <= x < item["window"][0] + item["window"][2]
                and item["window"][1] <= y < item["window"][1] + item["window"][3]
            )
            cw = payload["window"][2]
            for name, field in expected.items():
                for row in range(height):
                    for column in range(width):
                        actual_index = (
                            (y + row - payload["window"][1]) * cw
                            + x
                            + column
                            - payload["window"][0]
                        )
                        offset = row * width + column
                        self.assertEqual(
                            field["validity"][offset],
                            payload["fields"][name]["validity"][actual_index],
                            name,
                        )
                        self.assertEqual(
                            field["values"][offset],
                            payload["fields"][name]["values"][actual_index],
                            name,
                        )

    def test_closed_publication_reuses_native_assets_without_reopening_planes(self):
        plan = self.plan(tile_blocks=32, spacing=8, layers="topography,water")
        self.execute(max_tiles=20)
        index, tiles = self.produced()
        path = self.output / "tiled/images/topography/level-0/0-0.png"
        original = path.read_bytes()
        with patch.object(
            NativeSource,
            "plane",
            side_effect=AssertionError("Completed planes were reopened"),
        ):
            result = publish_tiled_region(
                self.output, plan, index["tiles"], tiles=tiles
            )
        self.assertEqual(0, result["assetStatistics"]["changedOwners"])
        self.assertEqual(original, path.read_bytes())
        with contextlib.closing(
            sqlite3.connect(self.output / "tiled/cache.sqlite3")
        ) as connection:
            self.assertEqual(
                0,
                connection.execute(
                    "SELECT count(*) FROM arrays WHERE data IS NOT NULL"
                ).fetchone()[0],
            )

    def test_partial_owners_stitch_aligned_numeric_chunks_and_repair_relief_halos(self):
        plan = self.plan(
            tile_blocks=128,
            spacing=8,
            layers="topography,water",
            block_bounds=bounds(-17, -11, 145, 139),
        )
        self.execute(max_tiles=1)
        partial = read_json(self.output / "preview.json")
        manifest = read_json(self.output / partial["viewer"]["path"])
        pixels = np.frombuffer(
            _read_rgba(
                self.output / "tiled/images/topography/level-0/0-0.png", 162, 150
            ),
            dtype=np.uint8,
        ).reshape(150, 162, 4)
        self.assertEqual(0, pixels[-1, -1, 3])
        self.execute(max_tiles=20)
        index, tiles = self.produced()
        result = publish_tiled_region(
            self.root / "fresh",
            plan,
            index["tiles"],
            tiles=tiles,
            evidence_root=self.output,
        )
        self.assertGreater(result["assetStatistics"]["changedOwners"], 1)
        for path in (self.output / "tiled/images").rglob("*.png"):
            self.assertEqual(
                path.read_bytes(),
                (self.root / "fresh" / path.relative_to(self.output)).read_bytes(),
                str(path),
            )
        manifest = read_json(self.output / index["viewer"]["path"])
        self.assertTrue(
            any(len(record["ownerIds"]) > 1 for record in manifest["dataTiles"])
        )
        for record in manifest["dataTiles"]:
            x, y, width, height = record["window"]
            self.assertEqual((0, 0), (x % 128, y % 128))
            self.assertLessEqual(max(width, height), 128)
            self.assertEqual(
                width * height,
                len(
                    unpack(self.output / record["path"])["fields"][
                        "effectiveSolidTopY"
                    ]["values"]
                ),
            )

    def test_sampled_native_holes_stay_unobserved_but_coarse_maps_are_estimates(self):
        self.sample_mask = True
        self.plan(
            block_bounds=bounds(0, 0, 4, 4),
            layers="topography,water,quality,biomes",
            sample_percent=25,
        )
        self.execute(max_tiles=20)
        index = read_json(self.output / "preview.json")
        manifest = read_json(self.output / index["viewer"]["path"])
        self.assertEqual(25, manifest["samplePercent"])
        self.assertIn(
            "Estimated strict majority of observed selected block columns",
            index["layers"]["water"]["legend"]["conventions"]["overview"],
        )
        self.assertIn(
            "Observed-sample average",
            index["layers"]["topography"]["legend"]["conventions"]["overview"],
        )
        payload = unpack(self.output / manifest["dataTiles"][0]["path"])
        for name, field in payload["fields"].items():
            self.assertEqual(0, field["validity"][1], name)
        for name in ("topography", "water", "quality", "biomes"):
            native = _read_rgba(
                self.output / f"tiled/images/{name}/level-0/0-0.png", 4, 4
            )
            self.assertEqual(0, native[7], name)
            coarse = _read_rgba(
                self.output / f"tiled/images/{name}/level-2/0-0.png", 1, 1
            )
            self.assertEqual(255, coarse[3], name)

    def test_explicit_offline_redraw_uses_dense_tiles_and_preserves_parent(self):
        from visualtest.previews.regional.rendering import execute_regional_render

        self.plan(layers="topography,water", spacing=8)
        self.execute(max_tiles=20)
        original = (self.output / "preview.json").read_bytes()
        derived = self.root / "redraw"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                execute_regional_render(
                    self.output, derived, "topography,water", uncertainty_overlay=False
                ),
            )
        result = read_json(derived / "render.json")
        self.assertEqual(1, result["grid"]["blocksPerPixel"])
        self.assertEqual(
            "continuous-area", result["layers"]["topography"]["levelPolicy"]
        )
        self.assertNotIn("uncertaintyOverlay", result["layers"]["water"]["legend"])
        self.assertNotIn("uncertaintyLevels", result["layers"]["water"])
        self.assertFalse((derived / "tiled/images/water-uncertainty").exists())
        self.assertEqual(original, (self.output / "preview.json").read_bytes())

    def test_offline_detail_modes_share_native_data_and_keep_requested_inspectors(self):
        from visualtest.previews.bundle import digest
        from visualtest.previews.regional.rendering import execute_regional_render

        self.plan(layers="topography,water", spacing=8)
        self.execute(max_tiles=20)
        expected_assets = None
        for mode in ("none", "json", "html", "all"):
            with self.subTest(mode=mode), contextlib.redirect_stdout(io.StringIO()):
                output = self.root / ("details-" + mode)
                self.assertEqual(
                    0,
                    execute_regional_render(
                        self.output, output, "topography,water", map_details=mode
                    ),
                )
                result = read_json(output / "render.json")
                viewer = read_json(output / result["viewer"]["path"])
                assets = {
                    path.relative_to(output).as_posix(): digest(path)
                    for directory in (
                        output / "tiled/images",
                        output / "tiled/viewer/data",
                    )
                    for path in directory.rglob("*")
                    if path.is_file()
                }
                if expected_assets is None:
                    expected_assets = assets
                self.assertEqual(expected_assets, assets)
                for name, layer in result["layers"].items():
                    metadata_path = output / "tiled/overview" / (name + ".json")
                    inspector_path = output / "tiled/overview" / (name + ".html")
                    self.assertEqual(mode in ("json", "all"), metadata_path.is_file())
                    self.assertEqual(mode in ("html", "all"), inspector_path.is_file())
                    self.assertEqual(mode in ("json", "all"), "data" in layer["legend"])
                    self.assertEqual(
                        mode in ("html", "all"), "report" in layer["legend"]
                    )
                    if metadata_path.is_file():
                        metadata = read_json(metadata_path)
                        self.assertNotIn("values", metadata)
                        self.assertNotIn("dataTiles", metadata)
                        self.assertEqual(
                            result["viewer"], metadata["numericData"]["manifest"]
                        )
                        self.assertEqual(
                            "shared-packed-numeric-chunks",
                            metadata["numericData"]["policy"],
                        )
                        self.assertLess(metadata_path.stat().st_size, 65536)
                        descriptor = next(
                            value for value in viewer["layers"] if value["id"] == name
                        )
                        self.assertEqual(
                            metadata_path.relative_to(output).as_posix(),
                            descriptor["metadata"],
                        )
                    if inspector_path.is_file():
                        self.assertIn(
                            f"../viewer/inspect.html#{name}",
                            inspector_path.read_text(encoding="utf-8"),
                        )
                shared = output / "tiled/viewer/inspect.html"
                self.assertEqual(mode in ("html", "all"), shared.is_file())
                if shared.is_file():
                    contents = shared.read_text(encoding="utf-8")
                    self.assertIn('<base href="../../">', contents)
                    self.assertIn("TerrainMapViewer?.setLayer", contents)
                    self.assertIn("terrain-viewer-manifest", contents)
