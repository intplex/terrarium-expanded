"""Offline before/after acceptance with independently verifiable numeric rows."""

import contextlib
import gzip
import io
import struct
import tempfile
import unittest
from collections import Counter
from copy import deepcopy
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

SCRIPT_ROOT = Path(__file__).parents[1]


BOUNDS = dict(minX=-2, minZ=-1, maxXExclusive=3, maxZExclusive=0)
BEFORE = {
    "terrainY": [10, 20, 30, 40, 50],
    "effectiveSolidTopY": [10, 20, 30, 40, 50],
    "columnValid": [1, 1, 1, 1, 1],
    "oceanMask": [0, 1, 0, 0, 0],
    "waterBodyKind": [0, 0, 1, 0, 0],
    "inlandWaterInterior": [0, 0, 1, 0, 0],
    "inlandWaterY": [0, 0, 35, 0, 0],
    "inlandWaterYValid": [2, 2, 1, 2, 2],
    "mappedWaterSurfaceY": [0, 62, 35, 0, 0],
    "mappedWaterSurfaceYValid": [2, 1, 1, 2, 2],
}
AFTER = {
    **deepcopy(BEFORE),
    "terrainY": [8, 20, 31, 45, 999],
    "effectiveSolidTopY": [8, 20, 31, 45, 999],
    "columnValid": [1, 1, 1, 1, 0],
    "oceanMask": [0, 0, 0, 0, 0],
    "waterBodyKind": [1, 0, 1, 0, 0],
    "inlandWaterInterior": [1, 0, 1, 0, 0],
    "inlandWaterY": [15, 0, 38, 0, 0],
    "inlandWaterYValid": [1, 2, 1, 2, 0],
    "mappedWaterSurfaceY": [15, 0, 38, 0, 0],
    "mappedWaterSurfaceYValid": [1, 2, 1, 2, 0],
    "waterDataComplete": [1, 1, 1, 0, 0],
    "sourceWaterPixelKnown": [1, 1, 1, 0, 0],
}
BIOMES = [
    "minecraft:plains",
    "minecraft:ocean",
    "minecraft:forest",
    "minecraft:plains",
    "minecraft:forest",
]


def write_plane(root, receipt, name, values):
    """Write known row-major bytes, preserving the production receipt schema."""
    metadata = receipt["fields"][name]
    size, packing = bundle.TYPES[metadata["type"]]
    path = root / "tiles/0000/attempt-1" / (name + ".bin.gz")
    payload = b"".join(struct.pack(packing, value) for value in values)
    path.write_bytes(gzip.compress(payload, mtime=0))
    metadata.update(
        reference(root, path),
        shape=[receipt["grid"]["height"], receipt["grid"]["width"]],
        decodedLength=len(values) * size,
    )


def fixture_worker(
    request_path, values, *, biomes=None, reverse_dictionary=False, zoom=10
):
    request = bundle.read_json(request_path)
    root = Path(request["output"])
    receipt, tile_reference = make_fixture(root, request)
    receipt.update(
        blockBounds=BOUNDS,
        grid=dict(
            width=5,
            height=1,
            blocksPerPixel=1,
            anchorX=-2,
            anchorZ=-1,
            sampleRule="clamped-cell-centre-v1",
            rowOrder="z-south-x-east",
        ),
    )
    for name, field in receipt["fields"].items():
        data = values.get(name)
        if data is None:
            data = [1] * 5 if field["type"] == "uint8" else [0] * 5
        write_plane(root, receipt, name, data)
    valid = values["columnValid"]
    count = sum(valid)
    receipt["statistics"] = dict(
        plannedSamples=5,
        validSamples=count,
        missingSamples=5 - count,
        degradedSamples=sum(
            valid[i] == 1
            and (
                values.get("waterDataComplete", [1] * 5)[i] == 0
                or values.get("sourceWaterPixelKnown", [1] * 5)[i] == 0
            )
            for i in range(5)
        ),
        waterDataCompleteSamples=sum(
            valid[i] == 1 and values.get("waterDataComplete", [1] * 5)[i] == 1
            for i in range(5)
        ),
        inlandWaterEnabledSamples=count,
        **{
            name: {
                "min": min(value for value, code in zip(values[name], valid) if code),
                "max": max(value for value, code in zip(values[name], valid) if code),
            }
            for name in ("terrainY", "effectiveSolidTopY")
        },
    )
    result_path = root / "worker-result.json"
    result = bundle.read_json(result_path)
    settings_path = root / result["inputs"]["effectiveSettings"]["path"]
    settings = bundle.read_json(settings_path)
    settings["settings"].update(
        zoom=zoom, seed=bundle.read_json(Path(request["scenario"]))["seed"]
    )
    write_json(settings_path, settings)
    result["inputs"]["effectiveSettings"] = reference(root, settings_path)
    if biomes is not None:
        dictionary = sorted(set(biomes), reverse=reverse_dictionary)
        receipt["fields"]["biomeId"] = dict(
            type="uint32",
            units="registry-id-index",
            validity="biomeIdValid",
            dictionary=dictionary,
        )
        receipt["fields"]["biomeIdValid"] = dict(
            type="uint8",
            units="validity-code",
            role="validity",
            codes={"0": "unobserved", "1": "valid", "2": "inapplicable"},
        )
        write_plane(
            root, receipt, "biomeId", [dictionary.index(name) for name in biomes]
        )
        write_plane(root, receipt, "biomeIdValid", valid)
        receipt["biomeSampling"] = dict(
            label="Surface biome source",
            policy="surface-only-quart-v1",
            quartCoordinates="floorDiv(sampleX,4), floorDiv(sampleZ,4)",
            sourceBlockCoordinates="QuartPos.toBlock(quartX), QuartPos.toBlock(quartZ)",
            quartY=0,
            undergroundDelegate=False,
        )
        receipt["statistics"].update(
            biomeValidSamples=count,
            biomeMissingSamples=5 - count,
            biomeSampleCounts=dict(
                Counter(name for name, code in zip(biomes, valid) if code)
            ),
            biomeQuartCellsSampled=len(
                {(i - 2) // 4 for i, code in enumerate(valid) if code}
            ),
        )
        inventory_path = root / result["inputs"]["inventory"]["path"]
        inventory = bundle.read_json(inventory_path)
        inventory["surfaceBiomes"] = dict(
            registrySha256="a" * 64, resolvedMappingsSha256="b" * 64
        )
        write_json(inventory_path, inventory)
        result["inputs"]["inventory"] = reference(root, inventory_path)
        result.setdefault("components", {})["surfaceBiomes"] = "complete"
    tile_path = root / tile_reference["path"]
    write_json(tile_path, receipt)
    result.update(tile=reference(root, tile_path), statistics=receipt["statistics"])
    write_json(result_path, result)
    return 0


class PreviewCompareTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.scenario = self.root / "scenario.json"
        write_json(self.scenario, {"schemaVersion": 1, "seed": "9007199254740993"})

    def produce(
        self, name, values, *, biomes=BIOMES, reverse_dictionary=False, zoom=10
    ):
        output = self.root / name
        with (
            patch.object(
                preview,
                "code_identity",
                return_value={"status": "unavailable", "reason": "offline fixture"},
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            result = preview.execute_preview(
                output,
                scenario=self.scenario,
                project=SCRIPT_ROOT.parents[1],
                bounds=BOUNDS,
                spacing=1,
                layers="none" if biomes is None else "biomes",
                map_details="none",
                runner=lambda path: fixture_worker(
                    path,
                    values,
                    biomes=biomes,
                    reverse_dictionary=reverse_dictionary,
                    zoom=zoom,
                ),
            )
        self.assertEqual(0, result)
        bundle.read_preview(output)
        return output

    def hashes(self, root):
        return {
            path.relative_to(root).as_posix(): bundle.digest(path)
            for path in root.rglob("*")
            if path.is_file()
        }

    def compare(self, before, after, name="comparison with spaces", *flags):
        output = self.root / name
        with (
            patch.object(process, "gradle") as gradle,
            patch.object(preview, "execute_preview") as producer,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            code = cli.main(
                ["compare", str(before), str(after), "--output", str(output), *flags]
            )
        gradle.assert_not_called()
        producer.assert_not_called()
        return code, output, errors.getvalue()

    def test_hand_computable_signed_heights_exclude_missing_and_preserve_parents(self):
        before = self.produce("before", BEFORE)
        after = self.produce("after", AFTER, reverse_dictionary=True)
        frozen = (self.hashes(before), self.hashes(after))
        code, output, errors = self.compare(before, after)
        self.assertEqual(0, code, errors)
        comparison = bundle.read_json(output / "comparison.json")
        self.assertEqual("descriptive", comparison["classification"])
        self.assertFalse(comparison["worldCreated"])
        for name in ("terrainY", "effectiveSolidTopY"):
            field = comparison["fields"][name]
            self.assertEqual(5, field["plannedSamples"])
            self.assertEqual(4, field["validPairs"])
            self.assertEqual(3, field["changedSamples"])
            self.assertEqual(1, field["unchangedSamples"])
            self.assertEqual(1, field["excludedSamples"])
            self.assertEqual(0.75, field["changeFraction"])
            self.assertEqual(1, field["signedMean"])
            self.assertEqual(2, field["meanAbsoluteChange"])
            self.assertEqual(
                {"p50": 1, "p90": 5, "p95": 5, "p99": 5},
                field["absolutePercentiles"],
            )
            self.assertEqual(-2, field["minimum"]["value"])
            self.assertEqual(5, field["maximum"]["value"])
            self.assertEqual(1, field["coverage"]["lost"])
            region = comparison["regions"][name][0]
            self.assertEqual(2, region["samples"])
            self.assertEqual([[0, 2, 4]], region["rowSpans"])
            self.assertEqual((1, -1), (region["peak"]["x"], region["peak"]["z"]))
        self.assertEqual(0, comparison["fields"]["biomeId"]["changedSamples"])
        planes = bundle.read_json(
            bundle.verify_reference(output, comparison["products"]["planes"])
        )
        terrain = planes["fields"]["terrainY"]
        self.assertEqual("int64", terrain["primitive"])
        decoded = gzip.decompress(bundle.verify_reference(output, terrain).read_bytes())
        self.assertEqual((-2, 0, 1, 5, 0), struct.unpack("<5q", decoded))
        mask = gzip.decompress(
            bundle.verify_reference(output, terrain["validity"]).read_bytes()
        )
        self.assertEqual(bytes([1, 1, 1, 1, 0]), mask)
        self.assertEqual(frozen, (self.hashes(before), self.hashes(after)))
        self.assertTrue((output / "report.html").is_file())

    def test_reverse_flips_numeric_signs_water_and_ocean_directions(self):
        before = self.produce("before", BEFORE)
        after = self.produce("after", AFTER)
        component_ids = []
        for left, right, name, sign in (
            (before, after, "forward", 1),
            (after, before, "reverse", -1),
        ):
            with self.subTest(name=name):
                code, output, errors = self.compare(left, right, name)
                self.assertEqual(0, code, errors)
                result = bundle.read_json(output / "comparison.json")
                self.assertEqual(sign, result["fields"]["terrainY"]["signedMean"])
                heads = result["fields"]["mappedWaterSurfaceY"]
                self.assertEqual(1, heads["validPairs"])
                self.assertEqual(sign * 3, heads["signedMean"])
                self.assertEqual(1, result["fields"]["waterPresence"]["newWater"])
                self.assertEqual(1, result["fields"]["waterPresence"]["lostWater"])
                ocean = result["fields"]["oceanMask"]
                self.assertEqual(1 if sign == 1 else 0, ocean["lostOcean"])
                self.assertEqual(0 if sign == 1 else 1, ocean["newOcean"])
                self.assertIn(
                    {
                        "before": "ocean" if sign == 1 else "land",
                        "after": "land" if sign == 1 else "ocean",
                        "count": 1,
                    },
                    ocean["transitions"],
                )
                coverage = result["fields"]["terrainY"]["coverage"]
                self.assertEqual(1 if sign == 1 else 0, coverage["lost"])
                self.assertEqual(0 if sign == 1 else 1, coverage["recovered"])
                component_ids.append(
                    [region["id"] for region in result["regions"]["terrainY"]]
                )
        self.assertEqual(component_ids[0], component_ids[1])

    def test_missing_optional_biome_layer_keeps_height_comparison(self):
        before = self.produce("before", BEFORE, biomes=None)
        after = self.produce("after", AFTER)
        code, output, errors = self.compare(before, after)
        self.assertEqual(0, code, errors)
        result = bundle.read_json(output / "comparison.json")
        self.assertEqual(4, result["fields"]["terrainY"]["validPairs"])
        self.assertTrue(
            "biomeId" not in result["fields"]
            or result["fields"]["biomeId"]["validPairs"] == 0
        )

    def test_unverified_strict_comparison_retains_explanation_and_parent_bytes(self):
        before = self.produce("before", BEFORE)
        after = self.produce("after", AFTER)
        frozen = (self.hashes(before), self.hashes(after))
        code, output, errors = self.compare(
            before, after, "strict", "--require-controlled"
        )
        self.assertEqual(2, code, errors)
        result = bundle.read_json(output / "comparison.json")
        self.assertEqual("descriptive", result["classification"])
        self.assertEqual(frozen, (self.hashes(before), self.hashes(after)))

    def test_invalid_plane_and_existing_output_fail_without_parent_mutation(self):
        before = self.produce("before", BEFORE)
        after = self.produce("after", AFTER)
        self.root.joinpath("existing").mkdir()
        sentinel = self.root / "existing/keep.txt"
        sentinel.write_text("retain me", encoding="utf-8")
        code, _, _ = self.compare(before, after, "existing")
        self.assertEqual(1, code)
        self.assertEqual("retain me", sentinel.read_text(encoding="utf-8"))
        path = after / "tiles/0000/attempt-1/terrainY.bin.gz"
        path.write_bytes(path.read_bytes()[:-2])
        frozen = (self.hashes(before), self.hashes(after))
        code, output, errors = self.compare(before, after, "invalid")
        self.assertEqual(1, code, errors)
        self.assertEqual(frozen, (self.hashes(before), self.hashes(after)))

    def test_zoom_mismatch_retains_blocking_fields_without_aligned_products(self):
        before = self.produce("before", BEFORE, zoom=10)
        after = self.produce("after", AFTER, zoom=11)
        frozen = (self.hashes(before), self.hashes(after))
        code, output, errors = self.compare(before, after)
        self.assertEqual(2, code, errors)
        result = bundle.read_json(output / "comparison.json")
        self.assertEqual("incompatible", result["classification"])
        self.assertTrue(result.get("differences") or result.get("compatibility"))
        self.assertFalse(list(output.rglob("*.bin.gz")))
        self.assertEqual(frozen, (self.hashes(before), self.hashes(after)))

    def test_dictionary_reorder_and_palette_only_changes_have_zero_numeric_changes(
        self,
    ):
        before = self.produce("before", BEFORE)
        after = self.produce("after", BEFORE, reverse_dictionary=True)
        index_path = after / "preview.json"
        index = bundle.read_json(index_path)
        index["layers"]["biomes"]["legend"]["paletteVersion"] = "fixture-palette-only"
        write_json(index_path, index)
        code, output, errors = self.compare(before, after)
        self.assertEqual(0, code, errors)
        result = bundle.read_json(output / "comparison.json")
        for name in ("terrainY", "effectiveSolidTopY", "biomeId", "oceanMask"):
            self.assertEqual(0, result["fields"][name]["changedSamples"], name)

    def test_changed_region_joins_different_regional_partitions_across_seams(self):
        import visualtest.previews.regional as regional
        from visualtest.previews.regional import identity as regional_identity
        from visualtest.tests.support.regional import complete_task

        scenario = bundle.read_json(
            SCRIPT_ROOT.parents[1]
            / "fabric/src/gametest/resources/scenarios/gibraltar-z10-vanilla.json"
        )
        region_bounds = dict(minX=-16, minZ=-1, maxXExclusive=16, maxZExclusive=1)
        scenario["region"] = dict(blockBounds=region_bounds)
        write_json(self.scenario, scenario)

        def runner(path):
            request = bundle.read_json(path)
            for task in request["tasks"]:
                task_path = Path(task["request"])
                # The watcher may read a completed receipt immediately. Build
                # changed fixture bytes before publishing their final receipt.
                changed = "after" in str(task_path)
                result_name = (
                    "fixture-staged-result.json" if changed else "worker-result.json"
                )
                task_request = complete_task(task_path, result_name=result_name)
                if "after" not in str(task_path):
                    continue
                root = Path(task_request["output"])
                result_path = root / result_name
                result = bundle.read_json(result_path)
                tile_path = root / result["tile"]["path"]
                receipt = bundle.read_json(tile_path)
                tile = bundle.verify_tile(root, result["tile"])
                for name in ("terrainY", "effectiveSolidTopY"):
                    values = [
                        value + (3 if x in (-1, 0) else 0)
                        for value, (x, z) in zip(
                            tile.planes[name].iter_values(), tile.sample_coordinates()
                        )
                    ]
                    write_plane(root, receipt, name, values)
                    receipt["statistics"][name] = dict(min=min(values), max=max(values))
                write_json(tile_path, receipt)
                result.update(
                    tile=reference(root, tile_path), statistics=receipt["statistics"]
                )
                preview.atomic_json(root / "worker-result.json", result)
            return 0

        for name, tile_blocks in (("before", 32), ("after", 16)):
            with (
                patch.object(
                    regional_identity,
                    "code_identity",
                    return_value={"status": "complete", "sourceTreeSha256": "a" * 64},
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                regional.plan_regional_preview(
                    self.root / name,
                    scenario=self.scenario,
                    project=SCRIPT_ROOT.parents[1],
                    tile_blocks=tile_blocks,
                    spacing=1,
                    layers="none",
                )
                self.assertEqual(
                    0,
                    regional.execute_regional_preview(
                        self.root / name,
                        project=SCRIPT_ROOT.parents[1],
                        runner=runner,
                        max_tiles=64,
                    ),
                )
        code, output, errors = self.compare(self.root / "before", self.root / "after")
        self.assertEqual(0, code, errors)
        result = bundle.read_json(output / "comparison.json")
        self.assertEqual(64, result["fields"]["terrainY"]["validPairs"])
        self.assertEqual(4, result["fields"]["terrainY"]["changedSamples"])
        regions = result["regions"]["terrainY"]
        self.assertEqual(1, len(regions))
        self.assertEqual(4, regions[0]["samples"])
        self.assertEqual([15, 0, 2, 2], regions[0]["sampleWindow"])
        self.assertEqual([[0, 15, 17], [1, 15, 17]], regions[0]["rowSpans"])


def build_fixture(directory: Path) -> Path:
    """Retain the bounded five-sample acceptance case for offline review/CI."""
    directory.mkdir(parents=True, exist_ok=False)
    fixture = PreviewCompareTests()
    fixture.root = directory
    fixture.scenario = directory / "scenario.json"
    write_json(fixture.scenario, {"schemaVersion": 1, "seed": "9007199254740993"})
    before = fixture.produce("before", BEFORE)
    after = fixture.produce("after", AFTER, reverse_dictionary=True)
    parents = (fixture.hashes(before), fixture.hashes(after))
    code, output, errors = fixture.compare(before, after)
    fixture.assertEqual(0, code, errors)
    fixture.assertEqual(parents, (fixture.hashes(before), fixture.hashes(after)))
    return output


if __name__ == "__main__":
    unittest.main()
