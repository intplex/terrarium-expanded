"""CLI preview/render integration with verified surface biome fixture planes."""

import contextlib
import gzip
import io
import struct
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import visualtest.previews.bundle as bundle
import visualtest.previews.controller as preview
from visualtest.runtime import process
from visualtest.tests.test_preview import (
    cli,
    make_fixture,
    reference,
    write_json,
)


class PreviewRenderCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.scenario = self.root / "scenario with spaces.json"
        write_json(self.scenario, {"schemaVersion": 1, "seed": "9007199254740993"})
        self.source = self.root / "surface preview"
        self.rendered = self.root / "rendered again"
        self.requests = []
        self.dictionary = ["minecraft:ocean", "minecraft:plains"]
        identity = patch.object(
            preview,
            "code_identity",
            return_value={"status": "unavailable", "reason": "fixture"},
        )
        identity.start()
        self.addCleanup(identity.stop)

    def complete_worker(self, args, tasks, properties):
        self.assertEqual([":common:javaPreview"], tasks)
        self.assertEqual({"previewRequest"}, set(properties))
        request = bundle.read_json(Path(properties["previewRequest"]))
        self.requests.append(request)
        output = Path(request["output"])
        receipt, tile_reference = make_fixture(output, request)
        if "biomes" not in request["layers"]:
            return 0
        names = ["minecraft:ocean", "minecraft:plains", "minecraft:plains"]
        names += ["minecraft:ocean", "minecraft:plains", None]
        indexes = [
            self.dictionary.index(name) if name is not None else 0xFFFFFFFF
            for name in names
        ]
        validity = [int(name is not None) for name in names]
        directory = output / "tiles/0000/attempt-1"
        for name, primitive, values, extra in (
            (
                "biomeId",
                "uint32",
                indexes,
                {
                    "units": "registry-id-index",
                    "validity": "biomeIdValid",
                    "dictionary": self.dictionary,
                },
            ),
            (
                "biomeIdValid",
                "uint8",
                validity,
                {
                    "role": "validity",
                    "units": "validity-code",
                    "codes": {"0": "unobserved", "1": "valid", "2": "inapplicable"},
                },
            ),
        ):
            size, packing = bundle.TYPES[primitive]
            path = directory / f"{name}.bin.gz"
            path.write_bytes(
                gzip.compress(
                    b"".join(struct.pack(packing, value) for value in values), mtime=0
                )
            )
            receipt["fields"][name] = {
                **reference(output, path),
                "type": primitive,
                "shape": [2, 3],
                "decodedLength": 6 * size,
                **extra,
            }
        receipt["statistics"].update(
            biomeValidSamples=5,
            biomeMissingSamples=1,
            biomeSampleCounts=dict(Counter(name for name in names if name is not None)),
            biomeQuartCellsSampled=4,
        )
        receipt["biomeSampling"] = {
            "label": "Surface biome source",
            "policy": "surface-only-quart-v1",
            "quartCoordinates": "floorDiv(sampleX,4), floorDiv(sampleZ,4)",
            "sourceBlockCoordinates": "QuartPos.toBlock(quartX), QuartPos.toBlock(quartZ)",
            "quartY": 0,
            "undergroundDelegate": False,
        }
        tile_path = output / tile_reference["path"]
        write_json(tile_path, receipt)
        result_path = output / "worker-result.json"
        result = bundle.read_json(result_path)
        inventory_path = output / result["inputs"]["inventory"]["path"]
        inventory = bundle.read_json(inventory_path)
        inventory["surfaceBiomes"] = {
            "registrySha256": "a" * 64,
            "resolvedMappingsSha256": "b" * 64,
        }
        write_json(inventory_path, inventory)
        result["tile"] = reference(output, tile_path)
        result["inputs"]["inventory"] = reference(output, inventory_path)
        result["components"] = {"surfaceBiomes": "complete"}
        result["statistics"] = receipt["statistics"]
        write_json(result_path, result)
        return 0

    def produce(self, output=None, layers="biomes"):
        output = self.source if output is None else output
        arguments = [
            "preview",
            "--scenario",
            str(self.scenario),
            "--block-bounds",
            "-1",
            "-1",
            "2",
            "1",
            "--blocks-per-pixel",
            "4",
            "--output",
            str(output),
            "--map-details",
            "all",
        ]
        if layers is not None:
            arguments += ["--layers", layers]
        with (
            patch.object(process, "gradle", side_effect=self.complete_worker) as child,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(0, cli.main(arguments), errors.getvalue())
            self.assertEqual(1, child.call_count)
        return bundle.read_preview(output)

    def render_arguments(self, output=None):
        return [
            "render",
            str(self.source),
            "--output",
            str(self.rendered if output is None else output),
            "--layers",
            "biomes",
            "--map-details",
            "all",
        ]

    def tree_hashes(self, root):
        return {
            path.relative_to(root).as_posix(): bundle.digest(path)
            for path in root.rglob("*")
            if path.is_file()
        }

    def test_requested_biomes_publish_verified_counts_images_and_report(self):
        index, tile = self.produce()
        self.assertEqual(["biomes"], self.requests[0]["layers"])
        self.assertEqual(5, index["statistics"]["biomeValidSamples"])
        self.assertEqual(1, index["statistics"]["biomeMissingSamples"])
        self.assertEqual(
            {"minecraft:ocean": 2, "minecraft:plains": 3},
            index["statistics"]["biomeSampleCounts"],
        )
        self.assertEqual("complete", index["components"]["surfaceBiomes"])
        self.assertEqual("complete", index["components"]["rendering"])
        self.assertEqual("uint32", tile.planes["biomeId"].metadata["type"])
        self.assertEqual(self.dictionary, tile.planes["biomeId"].metadata["dictionary"])
        self.assertEqual(5, index["layers"]["biomes"]["coverage"]["validSamples"])
        self.assertTrue((self.source / "images/biomes.png").is_file())
        self.assertIn("images/biomes.html", (self.source / "report.html").read_text())
        html = (self.source / "images/biomes.html").read_text()
        self.assertIn("Search registered ID", html)
        self.assertIn("minecraft:plains", html)
        self.assertFalse(
            any(path.name == "level.dat" for path in self.source.rglob("*"))
        )

    def test_all_selects_installed_layers_and_numeric_preview_keeps_only_planes(self):
        self.produce(layers="all")
        _, numeric = self.produce(self.root / "numeric only", layers="none")
        self.assertEqual(
            [
                "topography",
                "height",
                "hillshade",
                "slope",
                "water",
                "water-height",
                "coastline",
                "bathymetry",
                "biomes",
                "quality",
            ],
            self.requests[0]["layers"],
        )
        self.assertEqual([], self.requests[1]["layers"])
        self.assertNotIn("biomeId", numeric.planes)
        self.assertFalse((self.root / "numeric only/report.html").exists())

    def test_render_is_offline_pins_parent_and_preserves_ids_and_source_files(self):
        index, _ = self.produce()
        before = self.tree_hashes(self.source)
        with (
            patch.object(process, "gradle") as child,
            patch.object(process.subprocess, "run") as processes,
            patch.object(preview, "code_identity") as identity,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(0, cli.main(self.render_arguments()))
            child.assert_not_called()
            processes.assert_not_called()
            identity.assert_not_called()
        self.assertEqual(before, self.tree_hashes(self.source))
        result = bundle.read_json(self.rendered / "render.json")
        self.assertEqual("complete", result["status"])
        self.assertFalse(result["worldCreated"])
        self.assertEqual(
            {
                "id": index["id"],
                "path": str(self.source.resolve()),
                "indexSha256": before["preview.json"],
            },
            result["parent"],
        )
        for name in ("biomes.json", "biomes.png"):
            self.assertEqual(
                (self.source / "images" / name).read_bytes(),
                (self.rendered / "images" / name).read_bytes(),
            )
        self.assertIn("images/biomes.html", (self.rendered / "report.html").read_text())
        self.assertEqual(
            "complete", bundle.read_json(self.rendered / "status.json")["status"]
        )

    def test_default_offline_relief_renders_numeric_parent_and_preserves_source(self):
        index, _ = self.produce(layers="none")
        before = self.tree_hashes(self.source)
        with (
            patch.object(process, "gradle") as child,
            patch.object(process.subprocess, "run") as processes,
            patch.object(preview, "code_identity") as identity,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                0,
                cli.main(["render", str(self.source), "--output", str(self.rendered)]),
            )
            child.assert_not_called()
            processes.assert_not_called()
            identity.assert_not_called()
        self.assertEqual(before, self.tree_hashes(self.source))
        rendered = bundle.read_json(self.rendered / "render.json")
        self.assertEqual(["topography"], list(rendered["layers"]))
        self.assertEqual(index["id"], rendered["parent"]["id"])
        self.assertEqual(before["preview.json"], rendered["parent"]["indexSha256"])
        self.assertFalse(rendered["worldCreated"])
        self.assertTrue((self.rendered / "images/topography.png").is_file())
        data = bundle.read_json(self.rendered / "images/topography.json")
        self.assertEqual(5, data["coverage"]["validSamples"])
        self.assertNotIn("values", data)
        self.assertNotIn("xCoordinates", data)
        self.assertFalse((self.rendered / "images/topography.html").exists())

    def test_water_layers_use_base_planes_and_redraw_offline_without_mutation(self):
        names = ("coastline", "water", "water-height", "bathymetry")
        index, tile = self.produce(layers=",".join(names))
        self.assertEqual(list(names), self.requests[0]["layers"])
        self.assertNotIn("biomeId", tile.planes)
        self.assertEqual("not-requested", index["components"]["surfaceBiomes"])
        before = self.tree_hashes(self.source)
        with (
            patch.object(process, "gradle") as child,
            patch.object(process.subprocess, "run") as processes,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                0,
                cli.main(
                    [
                        "render",
                        str(self.source),
                        "--output",
                        str(self.rendered),
                        "--layers",
                        ",".join(names),
                        "--map-details",
                        "all",
                    ]
                ),
            )
            child.assert_not_called()
            processes.assert_not_called()
        self.assertEqual(before, self.tree_hashes(self.source))
        result = bundle.read_json(self.rendered / "render.json")
        self.assertFalse(result["worldCreated"])
        self.assertEqual(index["id"], result["parent"]["id"])
        self.assertEqual(before["preview.json"], result["parent"]["indexSha256"])
        self.assertEqual(list(names), list(result["layers"]))
        for name in names:
            for suffix in ("png", "json", "html"):
                filename = f"{name}.{suffix}"
                self.assertEqual(
                    (self.source / "images" / filename).read_bytes(),
                    (self.rendered / "images" / filename).read_bytes(),
                )
            coverage = result["layers"][name]["coverage"]
            self.assertEqual(6, coverage["plannedSamples"])
            self.assertEqual(6, coverage["validSamples"] + coverage["missingSamples"])
            self.assertIn(
                f"images/{name}.html", (self.rendered / "report.html").read_text()
            )
            self.assertIn(
                f"images/{name}-uncertainty.png",
                (self.rendered / "report.html").read_text(),
            )

    def test_render_decodes_ids_consistently_across_dictionary_orderings(self):
        self.produce()
        first_data = bundle.read_json(self.source / "images/biomes.json")
        self.dictionary.reverse()
        reordered_source = self.root / "reordered preview"
        reordered_render = self.root / "reordered render"
        self.produce(reordered_source)
        with (
            patch.object(process, "gradle") as child,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(0, cli.main(self.render_arguments()))
            self.assertEqual(
                0,
                cli.main(
                    [
                        "render",
                        str(reordered_source),
                        "--output",
                        str(reordered_render),
                        "--layers",
                        "biomes",
                        "--map-details",
                        "all",
                    ]
                ),
            )
            child.assert_not_called()
        reordered = bundle.read_json(reordered_render / "images/biomes.json")
        self.assertNotEqual(first_data["dictionary"], reordered["dictionary"])
        self.assertEqual(first_data["swatches"], reordered["swatches"])
        self.assertEqual(
            (self.rendered / "images/biomes.png").read_bytes(),
            (reordered_render / "images/biomes.png").read_bytes(),
        )

    def test_missing_plane_fails_before_output_creation_or_producer_launch(self):
        self.produce(layers="none")
        with (
            patch.object(process, "gradle") as child,
            patch.object(preview, "render_layers") as renderer,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(1, cli.main(self.render_arguments()))
            child.assert_not_called()
            renderer.assert_not_called()
        self.assertIn("retained biomeId", errors.getvalue())
        self.assertFalse(self.rendered.exists())

    def test_corrupt_bundle_fails_before_output_creation_or_producer_launch(self):
        _, tile = self.produce()
        plane = tile.planes["biomeId"].path
        plane.write_bytes(plane.read_bytes()[:-1])
        with (
            patch.object(process, "gradle") as child,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(1, cli.main(self.render_arguments()))
            child.assert_not_called()
        self.assertIn("SHA-256 mismatch", errors.getvalue())
        self.assertFalse(self.rendered.exists())

    def test_output_collision_preserves_existing_files_and_parent(self):
        self.produce()
        before = self.tree_hashes(self.source)
        self.rendered.mkdir()
        sentinel = self.rendered / "existing.txt"
        sentinel.write_text("retained evidence", encoding="utf-8")
        with (
            patch.object(process, "gradle") as child,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(1, cli.main(self.render_arguments()))
            child.assert_not_called()
        self.assertIn("must be a new directory", errors.getvalue())
        self.assertEqual("retained evidence", sentinel.read_text())
        self.assertEqual([sentinel], list(self.rendered.iterdir()))
        self.assertEqual(before, self.tree_hashes(self.source))

    def test_parent_mutation_during_render_prevents_complete_publication(self):
        self.produce()
        original = preview.render_layers

        def change_parent(tile, output, layers, **options):
            rendered = original(tile, output, layers, **options)
            path = self.source / "preview.json"
            path.write_bytes(path.read_bytes() + b"\n")
            return rendered

        with (
            patch.object(process, "gradle") as child,
            patch.object(preview, "render_layers", side_effect=change_parent),
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(1, cli.main(self.render_arguments()))
            child.assert_not_called()
        self.assertIn("Parent preview changed", errors.getvalue())
        self.assertFalse((self.rendered / "render.json").exists())
        self.assertEqual(
            "failed", bundle.read_json(self.rendered / "status.json")["status"]
        )


if __name__ == "__main__":
    unittest.main()
