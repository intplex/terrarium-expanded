"""Cave verification wiring and durable evidence, without launching Minecraft."""

import contextlib
import gzip
import io
import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.commands.entrypoint as cli
import visualtest.previews.bundle as bundle
import visualtest.verification.caves.paths as cave_analysis_paths
import visualtest.verification.caves.policy as cave_analysis_policy
import visualtest.verification.caves.search as cave_analysis_search
import visualtest.verification.caves.volume as cave_analysis_volume
import visualtest.verification.runner as verification
import visualtest.verification.runtime.policy as verification_runtime_policy
from visualtest.analysis.results import load_result_source
from visualtest.runtime import process
from visualtest.tests.support.verification import VerificationFixture
from visualtest.tests.test_preview import write_json


class CaveCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="cave verification cli ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.arguments = [
            "verify",
            str(self.root / "parent preview"),
            "--block-bounds",
            "-5",
            "-3",
            "5",
            "4",
            "--output",
            str(self.root / "evidence"),
        ]

    def test_caves_alone_request_one_read_only_snapshot_without_fluid_ticks(self):
        with (
            patch.object(
                verification, "execute_verification", return_value=0
            ) as execute,
            patch.object(process, "gradle", return_value=0) as gradle,
        ):
            self.assertEqual(0, cli.main([*self.arguments, "--caves"]))
            options = execute.call_args.kwargs
            self.assertEqual(["caves"], options["probes"])
            self.assertEqual(0, options["fluid_ticks"])
            self.assertEqual(2, options["halo_chunks"])
            scenario = self.root / "scenario.json"
            request = self.root / "verification-request.json"
            _, owned_run = options["launch"](scenario, request, "verify-test-primary")
        gradle.assert_called_once()
        self.assertEqual([":fabric:regionReview"], gradle.call_args.args[1])
        properties = gradle.call_args.args[2]
        self.assertEqual("server", properties["visualTestBackend"])
        self.assertEqual("false", properties["visualTestScreenshots"])
        self.assertEqual("true", properties["visualTestMapOnly"])
        self.assertEqual(str(request), properties["visualTestVerificationRequest"])
        self.assertEqual("verify-test-primary", owned_run.name)
        self.assertFalse(any("fluid" in key.lower() for key in properties))
        self.assertFalse(any("cave" in key.lower() for key in properties))

    def test_absent_flag_never_launches(self):
        for options in ([],):
            with (
                self.subTest(options=options),
                patch.object(verification, "execute_verification") as execute,
                patch.object(process, "gradle") as gradle,
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                try:
                    code = cli.main([*self.arguments, *options])
                except SystemExit as error:
                    code = error.code
                self.assertNotEqual(0, code)
                execute.assert_not_called()
                gradle.assert_not_called()


class CaveVerificationTests(VerificationFixture):
    # Select helpers instead of inheriting unrelated lifecycle tests.

    def cave_producer(self, *arguments, mutate_volume=None, mutate_evidence=None):
        """Closed-server fixture with an actual compressed, fully observed volume."""
        code, run = self.write_run(*arguments)
        request = bundle.read_json(arguments[1])
        halo = request["haloChunks"]
        bounds = request["blockBounds"]
        observed = dict(
            minX=(bounds["minX"] // 16 - halo) * 16,
            minZ=(bounds["minZ"] // 16 - halo) * 16,
            maxXExclusive=((bounds["maxXExclusive"] - 1) // 16 + halo + 1) * 16,
            maxZExclusive=((bounds["maxZExclusive"] - 1) // 16 + halo + 1) * 16,
        )
        min_y = self.settings["min_y"]
        max_y = min_y + self.settings["height"]
        volume = dict(
            schemaVersion=1,
            kind="cave-volume-v1",
            policyVersion="cave-volume-v1",
            tick=143,
            gameTime=721,
            blockBounds=bounds,
            observedBounds=observed,
            haloChunks=halo,
            minY=min_y,
            maxYExclusive=max_y,
            palette=[
                dict(
                    blockId="minecraft:stone",
                    state="minecraft:stone",
                    category="solid",
                    fluidId="minecraft:empty",
                    source=False,
                    amount=0,
                    collision="full",
                )
            ],
            columns=[
                dict(
                    x=x,
                    z=z,
                    terrainY=20,
                    effectiveSolidTopY=20,
                    mappedWaterSurfaceY=None,
                    oceanMask=False,
                    inlandWaterInterior=False,
                    waterBodyKind="NONE",
                    inlandWaterY=None,
                    permittedWaterCeilingY=20,
                    waterDataComplete=True,
                    runs=[[min_y, max_y, 0]],
                )
                for z in range(observed["minZ"], observed["maxZExclusive"])
                for x in range(observed["minX"], observed["maxXExclusive"])
            ],
        )
        if mutate_volume:
            mutate_volume(volume)
        decoded = (json.dumps(volume, separators=(",", ":")) + "\n").encode("utf-8")
        volume_path = run / "verification/caves/volume.json.gz"
        volume_path.parent.mkdir(parents=True)
        volume_path.write_bytes(gzip.compress(decoded, mtime=0))
        evidence = {
            key: value
            for key, value in volume.items()
            if key not in ("palette", "columns", "kind")
        }
        evidence.update(
            kind="cave-volume-evidence",
            voxelCount=len(volume["columns"]) * (max_y - min_y),
            columnCount=len(volume["columns"]),
            volume=dict(
                path="verification/caves/volume.json.gz",
                sha256=bundle.digest(volume_path),
                bytes=volume_path.stat().st_size,
                decodedBytes=len(decoded),
            ),
        )
        if mutate_evidence:
            mutate_evidence(evidence)
        receipt_path = run / "verification-observations.json"
        receipt = bundle.read_json(receipt_path)
        receipt["probes"]["caves"]["evidence"] = evidence
        write_json(receipt_path, receipt)
        return code, run

    def execute_caves(self, **options):
        return self.execute(
            probes=("caves",),
            registry=verification_runtime_policy.PROBES,
            launcher=options.pop("launcher", self.cave_producer),
            **options,
        )

    def test_oversized_cave_volume_rejects_before_generation_and_output_creation(self):
        prepared = deepcopy(self.prepared)
        prepared["blockBounds"] = dict(
            minX=-256, minZ=-256, maxXExclusive=256, maxZExclusive=256
        )
        prepared["scenario"]["region"]["blockBounds"] = prepared["blockBounds"]
        prepared["cost"] = dict(
            scoredColumns=512 * 512, interiorChunks=32 * 32, requestedChunks=36 * 36
        )
        with self.assertRaisesRegex(
            ValueError, "(?i)cave|voxel|volume|budget"
        ) as error:
            self.execute(
                probes=("caves",),
                registry=verification_runtime_policy.PROBES,
                prepared=prepared,
            )
        self.assertIn("smaller", str(error.exception).lower())
        self.assertEqual([], self.launched)
        self.assertFalse(self.output.exists())

    def test_non_cave_observer_omits_volume_and_cave_processing(self):
        self.assertEqual(0, self.execute())
        request = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertEqual(["synthetic"], request["probes"])
        self.assertNotIn("caves", request)
        self.assertEqual({"status": "not-requested"}, self.index()["probes"]["caves"])
        self.assertFalse((self.output / "probes/caves").exists())
        self.assertFalse(
            any("cave" in path.name for path in self.launched[0].rglob("*"))
        )

    def test_empty_candidates_publish_evidence_at_one_tick_and_preserve_preset(self):
        original_preset = self.prepared["presetBytes"]
        self.assertEqual(0, self.execute_caves())
        index = self.index()
        self.assertEqual("complete", index["status"])
        self.assertEqual(1, len(self.launched))
        self.assertEqual(0, index["cost"]["tickBudget"])
        self.assertEqual(
            original_preset,
            (self.output / "inputs/resolved-preset.json").read_bytes(),
        )
        request = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertEqual(["caves"], request["probes"])
        self.assertEqual(0, request["fluidTicks"])
        self.assertNotIn("testOnly", request)
        self.assertIn("caves", request)
        result = bundle.read_json(self.output / "probes/caves/result.json")
        self.assertEqual("complete", result["status"])
        self.assertEqual({"tick": 143, "gameTime": 721}, result["clock"])
        self.assertEqual("empty-candidates", result["outcome"])
        self.assertEqual(70, result["counts"]["interiorColumns"])
        retained = self.output / "worlds" / index["worlds"][0]["id"]
        volume_path = retained / "verification/caves/volume.json.gz"
        self.assertEqual(
            (self.launched[0] / "verification/caves/volume.json.gz").read_bytes(),
            volume_path.read_bytes(),
        )
        shutil.rmtree(self.launched[0])
        for reference in index["worlds"][0]["artifacts"]:
            bundle.verify_reference(self.output, reference)

    def test_tampered_volume_hash_retains_original_and_fails_probe(self):
        def tamper(*arguments):
            code, run = self.cave_producer(*arguments)
            volume_path = run / "verification/caves/volume.json.gz"
            volume_path.write_bytes(volume_path.read_bytes() + b"changed after capture")
            return code, run

        self.assertNotEqual(0, self.execute_caves(launcher=tamper))
        index = self.index()
        self.assertEqual("failed", index["status"])
        self.assertEqual("failed", index["probes"]["caves"]["status"])
        self.assertTrue(index["failures"])
        retained = self.output / "worlds" / index["worlds"][0]["id"]
        self.assertEqual(
            (self.launched[0] / "verification/caves/volume.json.gz").read_bytes(),
            (retained / "verification/caves/volume.json.gz").read_bytes(),
        )

    def test_observation_preserves_disabled_caves_and_inland_water_options(self):
        source = self.preset["dimensions"]["minecraft:overworld"]["generator"][
            "biome_source"
        ]
        for profile in (self.settings, self.profile_options, source):
            profile["generation"]["caves"] = False
            profile["inland_water"]["enabled"] = False
        self.prepared["presetBytes"] = (json.dumps(self.preset) + "\n").encode("utf-8")
        self.assertEqual(0, self.execute_caves())
        staged = bundle.read_json(self.output / "inputs/resolved-preset.json")
        active = staged["dimensions"]["minecraft:overworld"]["generator"][
            "biome_source"
        ]
        self.assertFalse(active["generation"]["caves"])
        self.assertFalse(active["inland_water"]["enabled"])
        self.assertEqual(self.prepared["changes"], self.index()["changes"])

    def test_successful_observer_without_volume_cannot_publish_empty_scientific_result(
        self,
    ):
        self.assertNotEqual(0, self.execute_caves(launcher=self.write_run))
        self.assertEqual("failed", self.index()["probes"]["caves"]["status"])
        result = bundle.read_json(self.output / "probes/caves/result.json")
        self.assertEqual("failed", result["status"])
        self.assertTrue(self.index()["failures"])

    def test_incomplete_geometry_keeps_completed_lifecycle_and_inspectable_values(self):
        def uncertain_column(volume):
            column = next(
                item
                for item in volume["columns"]
                if item["x"] == -3 and item["z"] == -1
            )
            column.update(
                waterDataComplete=False,
                mappedWaterSurfaceY=23,
                inlandWaterY=23,
                waterBodyKind="LAKE",
                permittedWaterCeilingY=23,
            )

        self.assertNotEqual(
            0,
            self.execute_caves(
                launcher=lambda *arguments: self.cave_producer(
                    *arguments, mutate_volume=uncertain_column
                )
            ),
        )
        index = self.index()
        self.assertEqual("failed", index["status"])
        self.assertEqual("partial", index["probes"]["caves"]["status"])
        self.assertEqual("complete", index["components"]["worldLifecycle"])
        self.assertEqual("failed", index["components"]["measurements"])
        result = bundle.read_json(self.output / "probes/caves/result.json")
        self.assertEqual("partial", result["status"])
        self.assertEqual("incomplete-search", result["outcome"])
        self.assertIn(
            "ambiguous-collision-or-mapped-policy",
            result["search"]["incompleteReasons"],
        )
        observed = load_result_source(self.output, "caves").cell(2, 2)
        self.assertEqual("observed", observed["status"])
        self.assertEqual("uncertain", observed["fields"]["bedStatus"])
        self.assertFalse(observed["fields"]["routeObserved"])
        self.assertEqual(23, observed["fields"]["mappedWaterSurfaceY"])
        self.assertEqual({"tick": 143, "gameTime": 721}, observed["clock"])
        for reference in observed["evidence"]:
            bundle.verify_reference(self.output, reference)

    def test_wrong_tick_missing_column_or_halo_reject_even_with_valid_volume_hash(self):
        for change in (
            lambda volume: volume.update(tick=144),
            lambda volume: volume["columns"].pop(),
            lambda volume: volume.update(haloChunks=1),
            lambda volume: volume["columns"][1].update(x=volume["columns"][0]["x"]),
        ):
            with self.subTest(change=change):
                self.assertNotEqual(
                    0,
                    self.execute_caves(
                        launcher=lambda *arguments: self.cave_producer(
                            *arguments, mutate_volume=change
                        )
                    ),
                )
                self.assertEqual("failed", self.index()["status"])
                self.assertEqual("failed", self.index()["probes"]["caves"]["status"])
                shutil.rmtree(self.output)


class CaveIndependentGeometryTests(unittest.TestCase):
    def volume(self, *, disconnected=False):
        """One mapped shaft, with fully retained solid neighbors and a closed floor."""

        bounds = dict(minX=-2, minZ=-1, maxXExclusive=2, maxZExclusive=1)
        observed = cave_analysis_policy.preflight(bounds, 0, -1, 12)["observedBounds"]
        cells = {y: 2 for y in range(0, 6)}
        cells[6] = 1
        cells[7] = 2
        if disconnected:
            # This upper source is separated from the lower water by solid Y=8.
            # Capping its head must not teleport the source across that barrier.
            cells.update({7: 1, 9: 1, 10: 1, 11: 2})
        columns = []
        for z in range(observed["minZ"], observed["maxZExclusive"]):
            for x in range(observed["minX"], observed["maxXExclusive"]):
                selected = x == -1 and z == 0
                codes = [cells.get(y, 0) if selected else 0 for y in range(-1, 12)]
                runs = []
                for y, code in zip(range(-1, 12), codes):
                    if runs and runs[-1][2] == code:
                        runs[-1][1] = y + 1
                    else:
                        runs.append([y, y + 1, code])
                columns.append(
                    dict(
                        x=x,
                        z=z,
                        terrainY=1,
                        effectiveSolidTopY=1,
                        mappedWaterSurfaceY=6 if selected else None,
                        oceanMask=False,
                        inlandWaterInterior=selected,
                        waterBodyKind="LAKE" if selected else "NONE",
                        inlandWaterY=6 if selected else None,
                        permittedWaterCeilingY=6 if selected else 1,
                        waterDataComplete=True,
                        runs=runs,
                    )
                )
        return cave_analysis_volume.decode_volume(
            dict(
                schemaVersion=1,
                kind="cave-volume-v1",
                policyVersion="cave-volume-v1",
                tick=143,
                gameTime=721,
                blockBounds=bounds,
                observedBounds=observed,
                haloChunks=0,
                minY=-1,
                maxYExclusive=12,
                palette=[
                    dict(
                        blockId="minecraft:stone",
                        state="minecraft:stone",
                        category="solid",
                        fluidId="minecraft:empty",
                        source=False,
                        amount=0,
                        collision="full",
                    ),
                    dict(
                        blockId="minecraft:water",
                        state="minecraft:water[level=0]",
                        category="plain-water",
                        fluidId="minecraft:water",
                        source=True,
                        amount=8,
                        collision="empty",
                    ),
                    dict(
                        blockId="minecraft:air",
                        state="minecraft:air",
                        category="air",
                        fluidId="minecraft:empty",
                        source=False,
                        amount=0,
                        collision="empty",
                    ),
                ],
                columns=columns,
            )
        )

    def test_capped_surface_head_cannot_seed_a_disconnected_lower_water_pocket(self):
        result, paths = cave_analysis_search.analyze_volume(
            self.volume(disconnected=True)
        )
        self.assertEqual([], paths)
        self.assertEqual(0, result["counts"]["surfaceSources"])
        self.assertEqual("no-route-observed-within-bounds", result["outcome"])

    def test_path_replay_checks_bed_against_retained_mapped_elevation(self):
        volume = self.volume()
        _, paths = cave_analysis_search.analyze_volume(volume)
        self.assertEqual(1, len(paths))
        self.assertTrue(cave_analysis_paths.replay_path(volume, paths[0]))
        changed = deepcopy(paths[0])
        changed["bed"]["y"] = 2
        with self.assertRaisesRegex(ValueError, "(?i)bed"):
            cave_analysis_paths.replay_path(volume, changed)

    def test_alternative_upper_prefix_can_reach_bed_before_lower_cavity(self):
        from array import array

        volume = self.volume()
        volume.cells = array("H", [0]) * len(volume.cells)
        for column in volume.columns:
            column.update(
                effectiveSolidTopY=10,
                terrainY=10,
                permittedWaterCeilingY=10,
                mappedWaterSurfaceY=None,
                inlandWaterY=None,
                inlandWaterInterior=False,
                waterBodyKind="NONE",
            )
        source = (0, 6, 0)
        # A shorter source-to-bed path goes through the lower cavity first.
        # The independent upper branch supplies a valid route through the bed.
        short = [
            source,
            (-1, 6, 0),
            (-2, 6, 0),
            (-2, 5, 0),
            (-2, 4, 0),
            (-2, 3, 0),
            (-2, 2, 0),
            (-1, 2, 0),
            (0, 2, 0),
            (0, 3, 0),
        ]
        upper = [
            source,
            (1, 6, 0),
            (2, 6, 0),
            (3, 6, 0),
            (4, 6, 0),
            (4, 5, 0),
            (4, 4, 0),
            (4, 3, 0),
            (3, 3, 0),
            (2, 3, 0),
            (1, 3, 0),
            (0, 3, 0),
            (0, 2, 0),
        ]
        for coordinate in set(short + upper + [(0, 7, 0)]):
            volume.cells[volume.index(*coordinate)] = 2
        source_index = volume.index(*source)
        volume.cells[source_index] = 1
        volume.column(source_index).update(
            effectiveSolidTopY=3,
            terrainY=3,
            permittedWaterCeilingY=6,
            mappedWaterSurfaceY=6,
            inlandWaterY=6,
            inlandWaterInterior=True,
            waterBodyKind="LAKE",
        )
        result, paths = cave_analysis_search.analyze_volume(volume)
        self.assertEqual("routes-observed", result["outcome"])
        self.assertEqual(1, len(paths))
        self.assertTrue(cave_analysis_paths.replay_path(volume, paths[0]))

    def test_source_head_equal_to_neighbor_bed_allows_lateral_entry(self):
        from array import array

        volume = self.volume()
        volume.cells = array("H", [0]) * len(volume.cells)
        for column in volume.columns:
            column.update(
                terrainY=8,
                effectiveSolidTopY=8,
                permittedWaterCeilingY=8,
                mappedWaterSurfaceY=None,
                inlandWaterY=None,
                inlandWaterInterior=False,
                waterBodyKind="NONE",
            )
        source = (-1, 4, 0)
        for coordinate in ((-1, 5, 0), (0, 4, 0), (0, 3, 0)):
            volume.cells[volume.index(*coordinate)] = 2
        source_index = volume.index(*source)
        volume.cells[source_index] = 1
        volume.column(source_index).update(
            terrainY=2,
            effectiveSolidTopY=2,
            permittedWaterCeilingY=6,
            mappedWaterSurfaceY=6,
            inlandWaterY=6,
            waterBodyKind="LAKE",
        )
        volume.column(volume.index(0, 4, 0)).update(
            terrainY=4,
            effectiveSolidTopY=4,
            permittedWaterCeilingY=6,
            mappedWaterSurfaceY=6,
            inlandWaterY=6,
            waterBodyKind="LAKE",
        )
        result, paths = cave_analysis_search.analyze_volume(volume)
        self.assertEqual("routes-observed", result["outcome"])
        self.assertEqual(1, len(paths))
        self.assertEqual(4, paths[0]["source"]["initialHeadY"])
        self.assertEqual(4, paths[0]["bed"]["y"])
        self.assertTrue(cave_analysis_paths.replay_path(volume, paths[0]))


if __name__ == "__main__":
    unittest.main()
