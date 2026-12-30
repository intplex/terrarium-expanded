"""Paired lifecycle acceptance with retained synthetic worlds and real readers."""

import gzip
import json
import shutil
import unittest
from copy import deepcopy

import visualtest.previews.bundle as bundle
import visualtest.tests.test_cave_verification as cave_fixtures
import visualtest.tests.test_vegetation as vegetation_fixtures
import visualtest.verification.aquifer.identity as aquifer_analysis_identity
import visualtest.verification.aquifer.policy as aquifer_analysis_policy
import visualtest.verification.runtime.policy as verification_runtime_policy
from visualtest.analysis.results import load_result_source
from visualtest.tests.support.verification import VerificationFixture
from visualtest.tests.test_preview import write_json
from visualtest.tests.test_structures_verification import install_structure_evidence
from visualtest.verification.runtime.input_profiles import (
    pack_tree_digest,
)
from visualtest.verification.runtime.pair_capture import (
    _canonical_pack_order,
)


def inventory():
    return dict(
        schemaVersion=1,
        kind="source-input-inventory",
        id="generation",
        phase="generation",
        scope="conservative-batch",
        identityPolicy="sha256-of-exact-decoder-input-bytes-v1",
        recordCount=1,
        stableBatchIdentity=True,
        changedKeys=0,
        missingKeys=0,
        records=[
            dict(
                id="input-0",
                dataset="height",
                provider="https://example.org/height",
                zoom=10,
                resource="0/0",
                observations=2,
                versions=[dict(sha256="a" * 64, bytes=123)],
                changedBytes=False,
                outcomes=["decoded"],
                origins=["disk"],
            )
        ],
    )


class PairedAquiferLifecycleTests(unittest.TestCase):
    def test_generated_common_pack_alias_requires_verified_runtime_resources(self):
        name = "generated_random"
        order = ["vanilla", name, "file/server-earth"]
        manifest = {
            "runtime": {
                "mods": [
                    {
                        "id": name,
                        "generated_terrarium_common_container": True,
                        "allowed": True,
                    }
                ],
                "contentFingerprints": [
                    {
                        "id": name,
                        "canonical_id": "terrarium-common-development",
                        "code_resources_sha256": "a" * 64,
                    }
                ],
            }
        }
        self.assertEqual(
            ["vanilla", "terrarium-common-development", "file/server-earth"],
            _canonical_pack_order(manifest, order),
        )
        manifest["runtime"]["mods"][0]["generated_terrarium_common_container"] = False
        self.assertEqual(order, _canonical_pack_order(manifest, order))
        manifest["runtime"]["mods"][0]["generated_terrarium_common_container"] = True
        manifest["runtime"]["contentFingerprints"][0].pop("code_resources_sha256")
        with self.assertRaisesRegex(ValueError, "lacks verified"):
            _canonical_pack_order(manifest, order)

    def setUp(self):
        self.fixture = VerificationFixture(methodName="runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.base_settings = deepcopy(self.fixture.settings)
        self.base_scenario = deepcopy(self.fixture.scenario)
        self.requests = []
        self.registry = dict(
            self.fixture.registry,
            aquifers=verification_runtime_policy.ProbeSpec(
                "aquifers", max_columns=16384, worlds=2
            ),
        )

    def launch(
        self, scenario_path, request_path, run_id, *, alter=None, fail_primary=False
    ):
        case = self.fixture
        request = bundle.read_json(request_path)
        role = "control" if run_id.endswith("-control") else "primary"
        if role == "control":
            # The second callback cannot execute until the first single-world
            # invocation has published all shutdown/retention outcomes.
            self.assertTrue(
                bundle.filesystem_path(
                    case.output / "attempts/primary/verification.json"
                ).is_file()
            )
        self.requests.append((role, deepcopy(request)))
        case.preset = bundle.read_json(scenario_path.parent / "resolved-preset.json")
        profile = case.preset["dimensions"]["minecraft:overworld"]["generator"][
            "biome_source"
        ]
        case.settings = deepcopy(self.base_settings)
        case.settings["generation"] = deepcopy(profile["generation"])
        case.profile_options = {
            name: deepcopy(value) for name, value in profile.items() if name != "type"
        }
        case.scenario = bundle.read_json(scenario_path)
        enabled = profile["generation"]["aquifers"]
        mode = aquifer_analysis_identity.effective_mode(case.preset)
        run = case.project / "build/visual-tests" / run_id

        def enrich(documents):
            metadata = dict(
                request["aquifers"],
                schemaVersion=1,
                kind="aquifer-fluid-evidence",
                policyVersion=aquifer_analysis_policy.POLICY_VERSION,
                phase=verification_runtime_policy.PHASE,
                tick=143,
                gameTime=721,
                haloChunks=2,
                effectiveMode=mode,
                timing=dict(extraProbeTicks=0, firstFluidTick=None),
            )
            columns = []
            lo, hi = metadata["minY"], metadata["maxYExclusive"]
            for z in range(case.bounds["minZ"], case.bounds["maxZExclusive"]):
                for x in range(case.bounds["minX"], case.bounds["maxXExclusive"]):
                    wet = (x, z) == (-5, -3) or enabled and (x, z) == (-4, -3)
                    spans = [
                        dict(aquifer_analysis_policy.DRY, minY=lo, maxYExclusive=hi)
                    ]
                    if wet:
                        spans = [
                            dict(
                                aquifer_analysis_policy.DRY, minY=lo, maxYExclusive=-2
                            ),
                            dict(
                                fluidId="minecraft:water",
                                blockId="minecraft:water",
                                source=True,
                                amount=8,
                                waterlogged=False,
                                minY=-2,
                                maxYExclusive=-1,
                            ),
                            dict(
                                aquifer_analysis_policy.DRY, minY=-1, maxYExclusive=hi
                            ),
                        ]
                    columns.append(
                        dict(
                            x=x,
                            z=z,
                            effectiveSolidTopY=0,
                            terrainY=0,
                            waterDataComplete=True,
                            intervals=spans,
                        )
                    )
            observation = dict(
                metadata, kind="aquifer-fluid-columns-v1", columns=columns
            )
            generation, model = inventory(), inventory()
            model["phase"] = model["id"] = "aquifer-model-reference"
            manifest, saved = documents["manifest"], documents["saved-settings"]
            manifest["world"]["aquifer_mode"] = saved["savedWorld"]["aquifer_mode"] = (
                mode
            )
            active_order = ["vanilla", "fabric", "file/server-earth"]
            manifest["world"]["loaded_packs"] = [dict(id=name) for name in active_order]
            saved["savedWorld"]["enabled_packs"] = active_order
            manifest["comparabilityIdentity"] = dict(
                runtime=[dict(id="earth", hashes=["c" * 64])],
                javaVersion="21",
                javaVendor="test",
                mappingRecoveryAssets={"identity": "d" * 64},
            )
            if alter:
                alter(role, documents, observation, generation, model)
            directory = run / "verification/aquifers"
            directory.mkdir(parents=True)
            path = directory / "columns.json.gz"
            data = json.dumps(observation, allow_nan=False).encode()
            path.write_bytes(gzip.compress(data))
            evidence = dict(
                metadata,
                columns=dict(
                    path="verification/aquifers/columns.json.gz",
                    sha256=bundle.digest(path),
                    bytes=path.stat().st_size,
                    decodedBytes=len(data),
                ),
            )
            for key, filename, source in (
                ("sourceInventory", "source-inventory.json", generation),
                ("modelSourceInventory", "model-source-inventory.json", model),
            ):
                source_path = directory / filename
                write_json(source_path, source)
                evidence[key] = dict(
                    path="verification/aquifers/" + filename,
                    sha256=bundle.digest(source_path),
                    bytes=source_path.stat().st_size,
                )
            documents["verification-observations"]["probes"]["aquifers"]["evidence"] = (
                evidence
            )
            pack = run / "configuration/datapack/server-earth"
            (pack / aquifer_analysis_policy.PRESET_PATH).parent.mkdir(parents=True)
            shutil.copyfile(
                run / "configuration/resolved-earth-preset.json",
                pack / aquifer_analysis_policy.PRESET_PATH,
            )
            write_json(
                pack / "pack.mcmeta",
                {"pack": {"description": "synthetic fixture", "pack_format": 48}},
            )
            sha = pack_tree_digest(pack)
            configuration = dict(
                packs=[
                    dict(
                        id="server-earth",
                        enabled_id="file/server-earth",
                        path="configuration/datapack/server-earth",
                        sha256=sha,
                    )
                ]
            )
            write_json(run / "configuration/source-identity.json", configuration)
            manifest["configurationSource"] = configuration
            manifest["installedWorldPacks"] = [dict(id="server-earth", sha256=sha)]
            if fail_primary and role == "primary":
                documents["launch-status"]["status"] = "failed"
                documents["shutdown"]["status"] = "requested"
                manifest["serverClosedNormally"] = False

        return case.write_run(
            bundle.filesystem_path(scenario_path),
            bundle.filesystem_path(request_path),
            run_id,
            mutate=enrich,
            exit_code=17 if fail_primary and role == "primary" else 0,
        )

    def execute(self, **options):
        return self.fixture.execute(
            probes=options.pop("probes", ("aquifers",)),
            registry=self.registry,
            launcher=lambda *args: self.launch(*args, **options),
        )

    def result(self):
        return bundle.read_json(self.fixture.output / "probes/aquifers/result.json")

    def test_deep_output_retains_and_compares_pack_contents(self):
        case = self.fixture
        case.output = (
            case.root
            / ("deep-" + "a" * 70)
            / ("deep-" + "b" * 70)
            / ("deep-" + "c" * 70)
            / "evidence"
        )
        self.assertGreater(len(str(case.output)), 260)

        def cleanup_deep_output():
            self.assertTrue(case.output.resolve().is_relative_to(case.root.resolve()))
            if bundle.filesystem_path(case.output).exists():
                shutil.rmtree(bundle.filesystem_path(case.output))

        self.addCleanup(cleanup_deep_output)
        self.assertEqual(0, self.execute(), case.index().get("failures"))
        self.assertTrue(self.result()["controlled"])
        self.assertEqual(2, len(case.launched))
        for world in case.index()["worlds"]:
            for reference in world["artifacts"]:
                bundle.verify_reference(case.output, reference)
        inspected = load_result_source(case.output, probe="aquifers")
        self.assertEqual(70, inspected.coverage["validSamples"])

    def test_paired_caves_publish_root_links_and_preserve_original_attempt(self):
        case = self.fixture
        registry = dict(
            self.registry, caves=verification_runtime_policy.PROBES["caves"]
        )
        original_paths = {}

        def mapped_candidate(volume):
            column = next(c for c in volume["columns"] if (c["x"], c["z"]) == (-5, -3))
            column.update(
                effectiveSolidTopY=0,
                terrainY=0,
                mappedWaterSurfaceY=2,
                permittedWaterCeilingY=2,
            )

        def launcher(*arguments):
            code, run = self.launch(*arguments)
            if arguments[2].endswith("-control"):
                path = case.output / "attempts/primary/probes/caves/paths.json"
                original_paths["bytes"] = bundle.filesystem_path(path).read_bytes()
                original_paths["sha256"] = bundle.digest(path)
                return code, run
            cave = cave_fixtures.CaveVerificationTests(methodName="runTest")
            cave.settings = case.settings
            cave.write_run = lambda *unused: (code, run)
            return cave.cave_producer(*arguments, mutate_volume=mapped_candidate)

        self.assertEqual(
            0,
            case.execute(
                probes=("caves", "aquifers"), registry=registry, launcher=launcher
            ),
            case.index().get("failures"),
        )
        index = case.index()
        self.assertEqual(["caves", "aquifers"], self.requests[0][1]["probes"])
        self.assertEqual(["aquifers"], self.requests[1][1]["probes"])
        root_paths = bundle.read_json(case.output / "probes/caves/paths.json")
        self.assertTrue(
            root_paths["volume"]["path"].startswith("attempts/primary/worlds/")
        )
        bundle.verify_reference(case.output, root_paths["volume"])
        record = bundle.read_json(
            bundle.verify_reference(case.output, index["probes"]["caves"]["result"])
        )
        self.assertEqual(
            "probes/caves/result.json", index["probes"]["caves"]["result"]["path"]
        )
        self.assertEqual(1, len(record["observations"]))
        for reference in record["evidence"]:
            bundle.verify_reference(case.output, reference)
        for observation in record["observations"]:
            for reference in observation["evidence"]:
                bundle.verify_reference(case.output, reference)
        inspected = load_result_source(case.output, probe="caves")
        self.assertEqual(1, inspected.coverage["validSamples"])
        path = case.output / "attempts/primary/probes/caves/paths.json"
        self.assertEqual(
            original_paths["bytes"], bundle.filesystem_path(path).read_bytes()
        )
        self.assertEqual(original_paths["sha256"], bundle.digest(path))
        original = bundle.read_json(path)
        self.assertTrue(original["volume"]["path"].startswith("worlds/"))
        bundle.verify_reference(case.output / "attempts/primary", original["volume"])

    def test_pair_is_sequential_and_only_primary_schedules_other_probes(self):
        self.assertEqual(
            0,
            self.execute(probes=("aquifers", "synthetic")),
            self.fixture.index().get("failures"),
        )
        index = self.fixture.index()
        self.assertEqual(2, len(self.fixture.launched))
        self.assertEqual(2, index["cost"]["expectedWorldCount"])
        self.assertEqual(["primary", "control"], [role for role, _ in self.requests])
        self.assertEqual(["aquifers", "synthetic"], self.requests[0][1]["probes"])
        self.assertEqual(["aquifers"], self.requests[1][1]["probes"])
        self.assertEqual("complete", index["probes"]["synthetic"]["status"])
        result = self.result()
        self.assertTrue(result["controlled"], result["comparisons"])
        self.assertEqual("enabled-minus-disabled", result["direction"])
        self.assertEqual(1, result["counts"]["totals"]["delta"]["water"])
        self.assertEqual(1, result["counts"]["unchangedWet"])
        self.assertEqual(70 * 384, sum(result["transitionCounts"].values()))
        for ref in result["evidence"]:
            bundle.verify_reference(self.fixture.output, ref)
        inspected = load_result_source(self.fixture.output, probe="aquifers")
        self.assertEqual(70, inspected.coverage["validSamples"])
        patch = bundle.read_json(self.fixture.output / "inputs/aquifer-patch.json")
        self.assertEqual(aquifer_analysis_policy.PATCH_PATH, patch["path"])

    def test_disabled_primary_keeps_enabled_minus_disabled_sign(self):
        case = self.fixture
        profile = case.prepared["preset"]["dimensions"]["minecraft:overworld"][
            "generator"
        ]["biome_source"]
        profile["generation"]["aquifers"] = False
        case.prepared["settings"]["generation"]["aquifers"] = False
        case.prepared["presetBytes"] = json.dumps(case.prepared["preset"]).encode()
        self.assertEqual(0, self.execute(), case.index().get("failures"))
        result = self.result()
        self.assertEqual("off", result["modes"]["primary"])
        self.assertEqual(1, result["counts"]["totals"]["delta"]["water"])
        self.assertEqual(1, result["counts"]["changed"])

    def test_paired_vegetation_rebases_columns_maps_and_coordinate_evidence(self):
        case = self.fixture
        registry = dict(
            self.registry, vegetation=verification_runtime_policy.PROBES["vegetation"]
        )
        original = {}

        def launcher(*arguments):
            code, run = self.launch(*arguments)
            if arguments[2].endswith("-control"):
                original["bytes"] = bundle.filesystem_path(
                    case.output / "attempts/primary/probes/vegetation/result.json"
                ).read_bytes()
                return code, run
            document = vegetation_fixtures.fixture(
                case.bounds,
                case.settings["min_y"],
                case.settings["min_y"] + case.settings["height"],
            )
            reference = vegetation_fixtures.encoded_fixture(
                run / "verification/vegetation/columns.json.gz", document
            )
            evidence = {
                key: value
                for key, value in document.items()
                if key not in ("columns", "kind")
            }
            evidence.update(kind="vegetation-evidence", columns=reference)
            receipt_path = run / "verification-observations.json"
            receipt = bundle.read_json(receipt_path)
            receipt["probes"]["vegetation"]["evidence"] = evidence
            write_json(receipt_path, receipt)
            return code, run

        self.assertEqual(
            0,
            case.execute(
                probes=("vegetation", "aquifers"),
                registry=registry,
                launcher=launcher,
            ),
            case.index().get("failures"),
        )
        self.assertEqual(["vegetation", "aquifers"], self.requests[0][1]["probes"])
        self.assertEqual(["aquifers"], self.requests[1][1]["probes"])
        record = bundle.read_json(
            bundle.verify_reference(
                case.output, case.index()["probes"]["vegetation"]["result"]
            )
        )
        self.assertTrue(
            record["columns"]["path"].startswith("attempts/primary/probes/vegetation/")
        )
        for reference in [record["columns"], *record["maps"], *record["evidence"]]:
            bundle.verify_reference(case.output, reference)
        self.assertEqual(4, len(record["maps"]))
        self.assertTrue(
            all(
                reference["path"].startswith("attempts/primary/probes/vegetation/")
                for reference in record["maps"]
            )
        )
        for row in record["observations"]:
            for reference in row["evidence"]:
                bundle.verify_reference(case.output, reference)
        inspected = load_result_source(case.output, probe="vegetation")
        self.assertEqual(70, inspected.coverage["validSamples"])
        first = inspected.cell(0, 0)
        self.assertEqual(6, first["fields"]["canopyHeight"])
        self.assertEqual(
            {"leaves", "woody", "flowers"}, set(first["details"]["categories"])
        )
        original_path = case.output / "attempts/primary/probes/vegetation/result.json"
        self.assertEqual(
            original["bytes"], bundle.filesystem_path(original_path).read_bytes()
        )
        primary = bundle.read_json(original_path)
        self.assertEqual(
            "probes/vegetation/columns.json.gz", primary["columns"]["path"]
        )

    def test_paired_structures_rebase_all_references_and_preserve_attempt(self):
        case = self.fixture
        registry = dict(
            self.registry, structures=verification_runtime_policy.PROBES["structures"]
        )
        original = {}

        def launcher(*arguments):
            code, run = self.launch(*arguments)
            if arguments[2].endswith("-control"):
                path = case.output / "attempts/primary/probes/structures/result.json"
                original["bytes"] = bundle.filesystem_path(path).read_bytes()
                return code, run
            request = bundle.read_json(arguments[1])
            install_structure_evidence(run, request)
            return code, run

        self.assertEqual(
            0,
            case.execute(
                probes=("structures", "aquifers"), registry=registry, launcher=launcher
            ),
            case.index().get("failures"),
        )
        self.assertEqual(["structures", "aquifers"], self.requests[0][1]["probes"])
        self.assertEqual(["aquifers"], self.requests[1][1]["probes"])
        self.assertNotIn("structures", self.requests[1][1])
        record = bundle.read_json(
            bundle.verify_reference(
                case.output, case.index()["probes"]["structures"]["result"]
            )
        )
        for key in ("startRecords", "monumentConfiguration"):
            self.assertTrue(
                record[key]["path"].startswith("attempts/primary/probes/structures/")
            )
        references = [
            record["startRecords"],
            record["monumentConfiguration"],
            *record["maps"],
            *record["evidence"],
            *case.index()["probes"]["structures"]["evidence"],
        ]
        self.assertTrue(record["maps"])
        self.assertTrue(record["observations"])
        for observation in record["observations"]:
            references.extend(observation["evidence"])
        for reference in references:
            self.assertTrue(reference["path"].startswith("attempts/primary/"))
            bundle.verify_reference(case.output, reference)
        original_path = case.output / "attempts/primary/probes/structures/result.json"
        self.assertEqual(
            original["bytes"], bundle.filesystem_path(original_path).read_bytes()
        )
        primary = bundle.read_json(original_path)
        self.assertEqual(
            "probes/structures/starts.json", primary["startRecords"]["path"]
        )
        for reference in [
            primary["startRecords"],
            primary["monumentConfiguration"],
            *primary["maps"],
            *primary["evidence"],
        ]:
            bundle.verify_reference(case.output / "attempts/primary", reference)

    def test_omitting_flag_never_schedules_control(self):
        case = self.fixture
        self.assertEqual(0, case.execute())
        self.assertEqual(1, len(case.launched))
        self.assertEqual(1, case.index()["cost"]["expectedWorldCount"])
        self.assertEqual(
            {"status": "not-requested"}, case.index()["probes"]["aquifers"]
        )
        self.assertFalse((case.output / "attempts/control").exists())

    def test_primary_failure_still_attempts_control_and_retains_both(self):
        self.assertNotEqual(0, self.execute(fail_primary=True))
        index = self.fixture.index()
        self.assertEqual(2, len(self.fixture.launched))
        self.assertEqual("failed", index["status"])
        self.assertEqual("failed", index["probes"]["aquifers"]["status"])
        self.assertEqual("complete", index["worlds"][1]["status"])
        for role in ("primary", "control"):
            attempt = bundle.read_json(
                self.fixture.output / "attempts" / role / "verification.json"
            )
            retained = (
                self.fixture.output
                / "attempts"
                / role
                / "worlds"
                / attempt["worlds"][0]["id"]
            )
            self.assertTrue((retained / "launch-status.json").is_file())
            self.assertTrue(
                (retained / "verification/aquifers/columns.json.gz").is_file()
            )
        self.assertFalse(self.result()["controlled"])

    def test_unmatched_consumed_source_prevents_controlled_conclusion(self):
        def alter(role, documents, observation, generation, model):
            if role == "control":
                generation["records"][0]["versions"][0]["sha256"] = "b" * 64

        self.assertNotEqual(0, self.execute(alter=alter))
        result = self.result()
        self.assertFalse(result["controlled"])
        self.assertEqual("partial", result["status"])
        self.assertEqual("uncontrolled-observation", result["outcome"])
        self.assertTrue(
            any(
                row["field"] == "sourceIdentity" and row["status"] == "mismatched"
                for row in result["comparisons"]["comparisons"]
            )
        )
        self.assertEqual(2, len(self.fixture.launched))

    def test_missing_interval_is_excluded_and_never_inferred_dry(self):
        def alter(role, documents, observation, generation, model):
            if role == "control":
                observation["columns"][1]["intervals"] = [
                    dict(aquifer_analysis_policy.DRY, minY=-64, maxYExclusive=-2),
                    dict(aquifer_analysis_policy.DRY, minY=-1, maxYExclusive=320),
                ]

        self.assertNotEqual(0, self.execute(alter=alter))
        result = self.result()
        self.assertEqual(1, result["counts"]["excluded"])
        self.assertEqual(0, result["counts"]["changed"])
        self.assertEqual("controlled-partial-observation", result["outcome"])

    def test_saved_seed_mismatch_preserves_attempts_and_fails_experiment(self):
        def alter(role, documents, observation, generation, model):
            if role == "control":
                documents["saved-settings"]["savedWorld"]["saved_seed"] = "1"

        self.assertNotEqual(0, self.execute(alter=alter))
        self.assertEqual(2, len(self.fixture.launched))
        self.assertEqual("failed", self.fixture.index()["status"])
        self.assertFalse(self.result()["controlled"])
        self.assertTrue(
            any("seed" in value for value in self.fixture.index()["failures"])
        )

    def test_live_profile_mismatch_fails_experiment(self):
        def alter(role, documents, observation, generation, model):
            if role == "control":
                documents["manifest"]["world"]["profile_options"]["generation"][
                    "caves"
                ] = False

        self.assertNotEqual(0, self.execute(alter=alter))
        self.assertEqual(2, len(self.fixture.launched))
        self.assertEqual("failed", self.fixture.index()["status"])
        self.assertFalse(self.result()["controlled"])


if __name__ == "__main__":
    unittest.main()
