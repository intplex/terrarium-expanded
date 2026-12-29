"""Regional image seams, explicit holes and physical sample ownership."""

import contextlib
import gzip
import io
import json
import struct
import tempfile
import unittest
from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import visualtest.previews.bundle as bundle
import visualtest.previews.regional as regional
from visualtest.maps.preview_layers import LAYER_NAMES, render_regional_layers
from visualtest.maps.relief import ReliefRaster
from visualtest.surveys.plan import plan_document_digest
from visualtest.tests.support.regional import complete_task
from visualtest.tests.test_preview import reference, write_json


def bounds(x0, z0, x1, z1):
    return dict(minX=x0, minZ=z0, maxXExclusive=x1, maxZExclusive=z1)


class RegionalRenderTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bounds = bounds(-21, -19, 39, 45)
        self.owners = [
            bounds(x0, z0, x1, z1)
            for z0, z1 in ((-19, 13), (13, 45))
            for x0, x1 in ((-21, 11), (11, 39))
        ]
        self.scenario = self.root / "scenario.json"
        write_json(
            self.scenario,
            {"seed": "9007199254740993", "settings": {"base": "server-earth"}},
        )

    def tile(self, name, owner, spacing, reverse=False):
        # Independent coordinate enumeration selects physical owners before
        # constructing a reader object, including spacing larger than tiles.
        axes = [
            [
                min(self.bounds[hi] - 1, p + spacing // 2)
                for p in range(self.bounds[lo], self.bounds[hi], spacing)
            ]
            for lo, hi in (("minX", "maxXExclusive"), ("minZ", "maxZExclusive"))
        ]
        selected = [
            [i for i, p in enumerate(axis) if owner[lo] <= p < owner[hi]]
            for axis, lo, hi in zip(
                axes, ("minX", "minZ"), ("maxXExclusive", "maxZExclusive")
            )
        ]
        if not all(selected):
            return None
        root = self.root / name
        root.mkdir(parents=True)
        window = dict(
            minColumn=selected[0][0],
            maxColumnExclusive=selected[0][-1] + 1,
            minRow=selected[1][0],
            maxRowExclusive=selected[1][-1] + 1,
        )
        global_grid = dict(
            blockBounds=self.bounds,
            width=len(axes[0]),
            height=len(axes[1]),
            blocksPerPixel=spacing,
        )
        request = dict(
            schemaVersion=1,
            kind="preview-request",
            id=name.replace("/", "-"),
            output=str(root),
            scenario=str(self.scenario),
            scenarioSha256=bundle.digest(self.scenario),
            codeIdentity={"status": "unavailable"},
            layers=[],
            sourceProvenance=False,
            blocksPerPixel=spacing,
            blockBounds=owner,
            globalGrid=global_grid,
            sampleWindow=window,
        )
        write_json(root / "request.json", request)
        complete_task(root / "request.json")
        result, tile = bundle.verify_worker_result(root, request)
        receipt = deepcopy(tile.receipt)
        points = list(tile.sample_coordinates())
        dictionary = ["minecraft:desert", "minecraft:plains"]
        if reverse:
            dictionary.reverse()
        ids = [
            "minecraft:plains" if (x // 4 + z // 4) % 2 else "minecraft:desert"
            for x, z in points
        ]
        for name, primitive, values, extra in (
            (
                "biomeId",
                "uint32",
                [dictionary.index(identifier) for identifier in ids],
                dict(
                    units="registry-id-index",
                    validity="biomeIdValid",
                    dictionary=dictionary,
                ),
            ),
            (
                "biomeIdValid",
                "uint8",
                [1] * len(points),
                dict(
                    units="validity-code",
                    role="validity",
                    codes={"0": "unobserved", "1": "valid", "2": "inapplicable"},
                ),
            ),
        ):
            size, packing = bundle.TYPES[primitive]
            path = root / (name + ".bin.gz")
            path.write_bytes(
                gzip.compress(
                    b"".join(struct.pack(packing, value) for value in values), mtime=0
                )
            )
            receipt["fields"][name] = dict(
                reference(root, path),
                type=primitive,
                shape=[receipt["grid"]["height"], receipt["grid"]["width"]],
                decodedLength=size * len(points),
                **extra,
            )
        receipt["biomeSampling"] = dict(
            label="Surface biome source",
            policy="surface-only-quart-v1",
            quartCoordinates="floorDiv(sampleX,4), floorDiv(sampleZ,4)",
            sourceBlockCoordinates="QuartPos.toBlock(quartX), QuartPos.toBlock(quartZ)",
            quartY=0,
            undergroundDelegate=False,
        )
        path = root / result["tile"]["path"]
        write_json(path, receipt)
        verified = bundle.verify_tile(root, reference(root, path))
        return bundle.VerifiedTile(
            verified.receipt, verified.planes, tile.settings, tile.quality
        )

    def tiles(self, spacing, name="split"):
        return [
            tile
            for i, owner in enumerate(self.owners)
            if (tile := self.tile(f"{name}/{i}", owner, spacing, reverse=bool(i % 2)))
            is not None
        ]

    def test_completed_image_seams_match_one_scene_and_reversed_order(self):
        for spacing in (1, 4, 16, 32, 64):
            with self.subTest(spacing=spacing):
                full = self.tile(f"single-{spacing}", self.bounds, spacing)
                tiles = self.tiles(spacing, f"split-{spacing}")
                expected = ReliefRaster.from_tiles([full], self.bounds)
                actual = ReliefRaster.from_tiles(list(reversed(tiles)), self.bounds)
                self.assertEqual(expected, actual)
                single_out = self.root / f"single-maps-{spacing}"
                split_out = self.root / f"split-maps-{spacing}"
                render_regional_layers([full], single_out, LAYER_NAMES, self.bounds)
                render_regional_layers(
                    list(reversed(tiles)), split_out, LAYER_NAMES, self.bounds
                )
                for image in single_out.glob("*.png"):
                    self.assertEqual(
                        image.read_bytes(),
                        (split_out / image.name).read_bytes(),
                        image.name,
                    )

    def test_partial_map_keeps_holes_and_repairs_seam_on_resume(self):
        tiles = self.tiles(4)
        partial = self.root / "partial"
        rendered = render_regional_layers(
            tiles[:1],
            partial,
            ("topography", "hillshade", "biomes", "quality"),
            self.bounds,
        )
        observed = tiles[0].receipt["statistics"]["validSamples"]
        self.assertEqual(observed, rendered["topography"].coverage["validSamples"])
        self.assertEqual(240 - observed, rendered["biomes"].coverage["missingSamples"])
        data = bundle.read_json(partial / "hillshade.json")
        self.assertEqual(self.bounds, data["blockBounds"])
        self.assertIsNone(data["values"]["hillshade"][7])
        self.assertGreater(
            rendered["quality"].coverage["categorySampleCounts"]["pending"], 0
        )
        resumed = self.root / "resumed"
        render_regional_layers(tiles, resumed, ("hillshade",), self.bounds)
        complete = bundle.read_json(resumed / "hillshade.json")
        self.assertIsNotNone(complete["values"]["hillshade"][7])

    def test_owner_cannot_restart_grid_or_claim_a_neighbour_sample(self):
        tile = self.tiles(4)[1]
        self.assertEqual((13, -17), next(tile.sample_coordinates()))
        receipt = deepcopy(tile.receipt)
        receipt["sampleWindow"]["minColumn"] -= 1
        with self.assertRaisesRegex(ValueError, "physical owner"):
            bundle.tile_grid(receipt)
        receipt = deepcopy(tile.receipt)
        receipt["grid"]["anchorX"] = receipt["blockBounds"]["minX"]
        with self.assertRaisesRegex(ValueError, "coordinate metadata"):
            bundle.tile_grid(receipt)

    def test_empty_region_has_no_invented_map(self):
        self.assertEqual(
            {},
            render_regional_layers([], self.root / "empty", LAYER_NAMES, self.bounds),
        )
        self.assertFalse((self.root / "empty").exists())

    def published_region(self):
        tiles = self.tiles(4)
        planned, references = [], []
        for i, tile in enumerate(tiles):
            attempt = self.root / "split" / str(i)
            request = bundle.read_json(attempt / "request.json")
            request["layers"] = ["biomes"]
            write_json(attempt / "request.json", request)
            result = bundle.read_json(attempt / "worker-result.json")
            result["tile"] = reference(attempt, attempt / result["tile"]["path"])
            result["components"]["surfaceBiomes"] = "complete"
            inventory_path = attempt / result["inputs"]["inventory"]["path"]
            inventory = bundle.read_json(inventory_path)
            inventory["surfaceBiomes"] = dict(
                registrySha256="a" * 64, resolvedMappingsSha256="b" * 64
            )
            write_json(inventory_path, inventory)
            result["inputs"]["inventory"] = reference(attempt, inventory_path)
            write_json(attempt / "worker-result.json", result)
            planned.append(
                dict(
                    id=f"tile-{i}",
                    bounds=tile.receipt["blockBounds"],
                    sampleWindow=tile.receipt["sampleWindow"],
                )
            )
            references.append(
                dict(
                    id=f"tile-{i}",
                    request=reference(self.root, attempt / "request.json"),
                    workerResult=reference(self.root, attempt / "worker-result.json"),
                )
            )
        grid = tiles[0].receipt["globalGrid"]
        planned_preset = self.root / "planned-preset.json"
        write_json(planned_preset, {"profile": "archived planning input"})
        plan = dict(
            schemaVersion=1,
            kind="preview-regional-plan",
            id="regional-fixture",
            blockBounds=self.bounds,
            globalGrid=grid,
            grid=grid,
            seed="9007199254740993",
            blocksPerPixel=4,
            layers=["biomes"],
            codeIdentity={"status": "unavailable"},
            sourceProvenance=False,
            scenario=reference(self.root, self.scenario),
            originalScenario=reference(self.root, self.scenario),
            resources=[reference(self.root, planned_preset)],
            tiles=planned,
        )
        plan["planDigest"] = plan_document_digest(plan)
        write_json(self.root / "plan.json", plan)
        samples = grid["width"] * grid["height"]
        index = dict(
            schemaVersion=1,
            kind="preview-regional",
            id=plan["id"],
            status="complete",
            plan=reference(self.root, self.root / "plan.json"),
            blockBounds=self.bounds,
            globalGrid=grid,
            grid=grid,
            seed=plan["seed"],
            tiles=references,
            tileOutcomes={tile["id"]: "complete" for tile in planned},
            coverage=dict(
                plannedTiles=len(tiles),
                completeTiles=len(tiles),
                failedTiles=0,
                interruptedTiles=0,
                plannedSamples=samples,
                completedSamples=samples,
                validSamples=samples,
                missingSamples=0,
                complete=True,
            ),
            components=dict(sampling="complete", rendering="not-requested"),
        )
        write_json(self.root / "preview.json", index)
        return index, plan

    def partial_region(self):
        index, plan = self.published_region()
        index["tiles"] = index["tiles"][:1]
        index["status"] = "partial"
        index["components"]["sampling"] = "partial"
        index["tileOutcomes"] = {
            tile["id"]: "complete" if i == 0 else "pending"
            for i, tile in enumerate(plan["tiles"])
        }
        window = plan["tiles"][0]["sampleWindow"]
        count = (window["maxColumnExclusive"] - window["minColumn"]) * (
            window["maxRowExclusive"] - window["minRow"]
        )
        index["coverage"].update(
            completeTiles=1,
            completedSamples=count,
            validSamples=count,
            missingSamples=index["coverage"]["plannedSamples"] - count,
            complete=False,
        )
        write_json(self.root / "preview.json", index)
        return index

    def test_offline_render_completes_with_partial_sampling_and_live_report_links(self):
        index = self.partial_region()
        output = self.root / "offline rendered view"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                0, regional.execute_regional_render(self.root, output, "biomes")
            )
        result = bundle.read_json(output / "render.json")
        self.assertEqual("complete", result["status"])
        self.assertEqual("complete", result["components"]["rendering"])
        self.assertEqual("partial", result["components"]["sampling"])
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(index["coverage"], result["coverage"])
        self.assertFalse(result["worldCreated"])
        self.assertNotIn("plan", result)
        self.assertNotIn("tiles", result)

        class LinkCollector(HTMLParser):
            links = []

            def handle_starttag(self, tag, attributes):
                self.links.extend(
                    value for key, value in attributes if key in ("href", "src")
                )

        links = LinkCollector()
        links.feed((output / "report.html").read_text(encoding="utf-8"))
        self.assertIn("render.json", links.links)
        self.assertNotIn("preview.json", links.links)
        for link in links.links:
            self.assertTrue((output / unquote(link)).resolve().is_file(), link)

    def test_offline_render_reverifies_parent_dependencies_after_rendering(self):
        self.partial_region()
        output = self.root / "changed-parent-render"

        def render_then_change_parent(*args, **kwargs):
            result = render_regional_layers(*args, **kwargs)
            self.scenario.write_bytes(b"changed after numbers were read")
            return result

        with patch(
            "visualtest.maps.preview_layers.render_regional_layers",
            side_effect=render_then_change_parent,
        ):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                regional.execute_regional_render(self.root, output, "biomes")
        self.assertFalse((output / "render.json").exists())

    def test_regional_reader_checks_payloads_receipts_and_coverage(self):
        index, _ = self.published_region()
        verified_index, tiles = bundle.read_regional_preview(self.root)
        self.assertEqual(index, verified_index)
        self.assertEqual(4, len(tiles))
        index["coverage"]["validSamples"] -= 1
        write_json(self.root / "preview.json", index)
        with self.assertRaisesRegex(ValueError, "validSamples"):
            bundle.read_regional_preview(self.root)
        index["coverage"]["validSamples"] += 1
        write_json(self.root / "preview.json", index)
        tiles[0].planes["terrainY"].path.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            bundle.read_regional_preview(self.root)

    def test_reader_verifies_archived_planning_resources_and_original_scenario(self):
        _, plan = self.published_region()
        for reference_record in (plan["originalScenario"], *plan["resources"]):
            with self.subTest(path=reference_record["path"]):
                path = self.root / reference_record["path"]
                original = path.read_bytes()
                path.write_bytes(b"changed archived planning input")
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    bundle.read_regional_preview(self.root)
                path.write_bytes(original)
        bundle.read_regional_preview(self.root)

    def test_reader_rejects_different_resolved_presets_with_same_effective_settings(
        self,
    ):
        index, _ = self.published_region()
        attempt = self.root / "split/3"
        result = bundle.read_json(attempt / "worker-result.json")
        preset = attempt / result["inputs"]["preset"]["path"]
        write_json(preset, {"fixture": "different resolved preset"})
        result["inputs"]["preset"] = reference(attempt, preset)
        write_json(attempt / "worker-result.json", result)
        index["tiles"][3]["workerResult"] = reference(
            self.root, attempt / "worker-result.json"
        )
        write_json(self.root / "preview.json", index)
        with self.assertRaisesRegex(ValueError, "incompatible runtime or resource"):
            bundle.read_regional_preview(self.root)

    def set_source_version(
        self,
        index,
        tile_number,
        source_hash,
        *,
        dataset="terrain",
        provider="https://example.test",
        zoom=8,
        resource="same-tile",
    ):
        attempt = self.root / "split" / str(tile_number)
        result_path = attempt / "worker-result.json"
        result = bundle.read_json(result_path)
        tile_path = attempt / result["tile"]["path"]
        tile = bundle.read_json(tile_path)
        quality_path = attempt / tile["sourceQuality"]["path"]
        quality = bundle.read_json(quality_path)
        generation_path = attempt / quality["inventory"]["generation"]["path"]
        generation = bundle.read_json(generation_path)
        generation["inventory"].update(
            recordCount=1,
            stableBatchIdentity=True,
            records=[
                dict(
                    id="source",
                    dataset=dataset,
                    provider=provider,
                    zoom=zoom,
                    resource=resource,
                    observations=1,
                    versions=[dict(sha256=source_hash, bytes=100)],
                    changedBytes=False,
                    outcomes=["decoded"],
                    origins=["memory"],
                )
            ],
        )
        write_json(generation_path, generation)
        quality["inventory"]["generation"] = reference(attempt, generation_path)
        write_json(quality_path, quality)
        tile["sourceQuality"] = reference(attempt, quality_path)
        write_json(tile_path, tile)
        inventory_path = attempt / result["inputs"]["inventory"]["path"]
        inventory = bundle.read_json(inventory_path)
        inventory["sourceQuality"] = tile["sourceQuality"]
        write_json(inventory_path, inventory)
        result["tile"] = reference(attempt, tile_path)
        result["inputs"]["inventory"] = reference(attempt, inventory_path)
        write_json(result_path, result)
        index["tiles"][tile_number]["workerResult"] = reference(self.root, result_path)
        write_json(self.root / "preview.json", index)

    def test_regional_reader_rejects_mixed_observed_source_versions(self):
        index, _ = self.published_region()
        self.set_source_version(index, 0, "a" * 64)
        self.set_source_version(index, 1, "a" * 64)
        bundle.read_regional_preview(self.root)
        self.set_source_version(index, 1, "b" * 64)
        with self.assertRaisesRegex(ValueError, "mixed consumed source"):
            bundle.read_regional_preview(self.root)

    def test_derived_rule_cache_versions_do_not_block_region_reader_or_public_query(
        self,
    ):
        from visualtest.commands.entrypoint import main

        index, _ = self.published_region()
        descriptor = dict(
            dataset="recovery-registry-cache",
            provider="local-file:",
            zoom=-1,
            resource="registry-resolved-cache",
        )
        self.set_source_version(index, 0, "a" * 64, **descriptor)
        self.set_source_version(index, 1, "b" * 64, **descriptor)
        self.assertEqual(4, len(bundle.read_regional_preview(self.root)[1]))
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            code = main(
                [
                    "inspect",
                    str(self.root),
                    "--at",
                    "-19",
                    "-17",
                    "--fields",
                    "terrainY,oceanMask",
                ]
            )
        self.assertEqual(0, code, stdout.getvalue())
        self.assertEqual("observed", json.loads(stdout.getvalue())["status"])

    def test_real_terrain_coast_water_and_rules_versions_still_block_queries(self):
        from visualtest.commands.entrypoint import main

        index, _ = self.published_region()
        for dataset in (
            "terrarium",
            "osm-coastline-mask",
            "surface-water",
            "recovery-rules",
        ):
            with self.subTest(dataset=dataset):
                self.set_source_version(index, 0, "a" * 64, dataset=dataset)
                self.set_source_version(index, 1, "b" * 64, dataset=dataset)
                with self.assertRaisesRegex(ValueError, "mixed consumed source"):
                    bundle.read_regional_preview(self.root)
                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    self.assertEqual(
                        1, main(["inspect", str(self.root), "--at", "-19", "-17"])
                    )

    def test_regional_reader_rejects_duplicate_owners_and_changed_effective_profile(
        self,
    ):
        index, plan = self.published_region()
        attempt = self.root / "split/3"
        result = bundle.read_json(attempt / "worker-result.json")
        settings_path = attempt / result["inputs"]["effectiveSettings"]["path"]
        settings = bundle.read_json(settings_path)
        settings["settings"]["sea_level"] += 1
        write_json(settings_path, settings)
        result["inputs"]["effectiveSettings"] = reference(attempt, settings_path)
        write_json(attempt / "worker-result.json", result)
        index["tiles"][3]["workerResult"] = reference(
            self.root, attempt / "worker-result.json"
        )
        write_json(self.root / "preview.json", index)
        with self.assertRaisesRegex(ValueError, "different effective profiles"):
            bundle.read_regional_preview(self.root)
        plan["tiles"][3].update(
            bounds=plan["tiles"][0]["bounds"],
            sampleWindow=plan["tiles"][0]["sampleWindow"],
        )
        plan["planDigest"] = plan_document_digest(plan)
        write_json(self.root / "plan.json", plan)
        index["plan"] = reference(self.root, self.root / "plan.json")
        write_json(self.root / "preview.json", index)
        with self.assertRaisesRegex(ValueError, "multiple owners"):
            bundle.read_regional_preview(self.root)


if __name__ == "__main__":
    unittest.main()
