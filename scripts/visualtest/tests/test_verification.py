"""Retained measurements, input staging and closed-server lifecycle checks."""

import shutil
from copy import deepcopy
from pathlib import Path

import visualtest.previews.bundle as bundle
import visualtest.verification.runtime.policy as verification_runtime_policy
from visualtest.analysis.results import load_result_source
from visualtest.maps.raster_png import rgba_png
from visualtest.runtime.paths import PROJECT_ROOT
from visualtest.tests.support.verification import VerificationFixture
from visualtest.tests.test_preview import write_json


class VerificationLifecycleTests(VerificationFixture):
    def test_requested_observers_share_one_world_and_common_tick(self):
        self.assertEqual(0, self.execute(probes=("synthetic", "synthetic-two")))
        index = self.index()
        self.assertEqual("complete", index["status"])
        self.assertEqual(1, len(self.launched))
        self.assertEqual(1, index["cost"]["expectedWorldCount"])
        self.assertEqual(36, index["cost"]["requestedChunks"])
        self.assertEqual(70, index["cost"]["scoredColumns"])
        for name in verification_runtime_policy.PROBE_IDS:
            self.assertEqual({"status": "not-requested"}, index["probes"][name])
            self.assertFalse((self.output / "probes" / name).exists())
        for name in ("synthetic", "synthetic-two"):
            record = bundle.read_json(self.output / "probes" / name / "result.json")
            self.assertEqual("complete", record["status"])
            self.assertEqual({"tick": 143, "gameTime": 721}, record["clock"])
            self.assertEqual(index["worlds"][0]["id"], record["worldId"])
            self.assertEqual([], record["observations"])
            self.assertEqual(0, record["counts"]["valid"])
        staged = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertTrue(staged["testOnly"])
        self.assertEqual(0, staged["fluidTicks"])
        self.assertTrue((self.output / "report.html").is_file())

    def test_missing_full_chunk_fails_without_invented_probe_results(self):
        self.assertNotEqual(
            0,
            self.execute(
                mutate=lambda documents: documents["verification-observations"][
                    "footprint"
                ]["chunks"].pop()
            ),
        )
        index = self.index()
        self.assertEqual("failed", index["status"])
        self.assertTrue(any("FULL" in failure for failure in index["failures"]))
        result = bundle.read_json(self.output / "probes/synthetic/result.json")
        self.assertEqual("failed", result["status"])
        self.assertEqual([], result["observations"])
        self.assertEqual(0, result["counts"]["valid"])
        self.assertEqual(1, len(index["worlds"]))

    def test_observer_failure_retains_error_and_original_producer_receipts(self):
        def fail(documents):
            receipt = documents["verification-observations"]
            receipt["status"] = "failed"
            receipt["probes"]["synthetic"].update(
                status="failed", error="injected observer exception"
            )

        self.assertNotEqual(0, self.execute(mutate=fail))
        index = self.index()
        self.assertEqual("failed", index["probes"]["synthetic"]["status"])
        result = bundle.read_json(self.output / "probes/synthetic/result.json")
        self.assertEqual("injected observer exception", result["error"])
        self.assertEqual([], result["observations"])
        retained = self.output / "worlds" / index["worlds"][0]["id"]
        self.assertEqual(
            (self.launched[0] / "results.json").read_bytes(),
            (retained / "results.json").read_bytes(),
        )
        self.assertEqual(
            (self.launched[0] / "launch-status.json").read_bytes(),
            (retained / "launch-status.json").read_bytes(),
        )

    def test_later_shutdown_failure_keeps_completed_measurement_and_failure(self):
        def fail(documents):
            documents["shutdown"]["status"] = "requested"
            documents["launch-status"]["status"] = "failed"
            documents["manifest"]["serverClosedNormally"] = False

        self.assertEqual(17, self.execute(mutate=fail, exit_code=17))
        index = self.index()
        self.assertEqual("failed", index["status"])
        self.assertEqual("complete", index["probes"]["synthetic"]["status"])
        self.assertEqual("failed", index["components"]["worldLifecycle"])
        self.assertTrue(index["failures"])

    def test_incomplete_observer_evidence_and_unrequested_observer_are_failures(self):
        for mutate in (
            lambda documents: documents["verification-observations"]["probes"][
                "synthetic"
            ].pop("evidence"),
            lambda documents: documents["verification-observations"]["probes"].update(
                unrequested={"status": "complete"}
            ),
        ):
            with self.subTest(mutate=mutate):
                self.assertNotEqual(0, self.execute(mutate=mutate))
                self.assertEqual("failed", self.index()["status"])
                shutil.rmtree(self.output)

    def test_observation_identity_phase_tickets_and_clock_are_verified(self):
        mutations = (
            lambda receipt: receipt.update(schemaVersion=True),
            lambda receipt: receipt.update(schemaVersion=1.0),
            lambda receipt: receipt.update(requestSha256="0" * 64),
            lambda receipt: receipt.update(phase="after-map"),
            lambda receipt: receipt.update(ticketsHeld=False),
            lambda receipt: receipt["probes"]["synthetic"].update(tick=144),
            lambda receipt: receipt["footprint"]["chunks"][0].update(
                generation_failed=True
            ),
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                self.assertNotEqual(
                    0,
                    self.execute(
                        mutate=lambda documents: mutation(
                            documents["verification-observations"]
                        )
                    ),
                )
                self.assertEqual("failed", self.index()["status"])
                shutil.rmtree(self.output)

    def test_retained_evidence_survives_disposable_runtime_removal(self):
        self.assertEqual(0, self.execute())
        index = self.index()
        artifacts = index["worlds"][0]["artifacts"]
        self.assertTrue(artifacts)
        shutil.rmtree(self.launched[0])
        for reference in artifacts:
            bundle.verify_reference(self.output, reference)
        self.assertTrue((self.output / "report.html").is_file())
        source = load_result_source(self.output, "synthetic")
        self.assertEqual("complete", source.probe_status["status"])
        self.assertEqual(0, source.coverage["validSamples"])
        self.assertEqual(70, source.coverage["missingSamples"])
        self.assertEqual("missing", source.cell(0, 0)["status"])

    def test_no_eula_or_exceeded_probe_budget_never_reaches_launcher(self):
        self.eula.write_text("eula=false\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "EULA"):
            self.execute()
        self.eula.write_text("eula=true\n", encoding="utf-8")
        registry = {
            "synthetic": verification_runtime_policy.ProbeSpec(
                "synthetic", max_columns=69, test_only=True
            )
        }
        with self.assertRaisesRegex(ValueError, "budget"):
            self.execute(registry=registry)
        self.assertEqual([], self.launched)
        self.assertFalse(self.output.exists())

    def test_parent_index_path_cannot_hide_output_inside_parent_bundle(self):
        index_path = self.source / "preview.json"
        original = index_path.read_bytes()
        self.output = self.source / "nested verification"
        self.source = index_path
        with self.assertRaisesRegex(ValueError, "separate|parent"):
            self.execute()
        self.assertEqual([], self.launched)
        self.assertFalse(self.output.exists())
        self.assertEqual(original, index_path.read_bytes())

    def test_active_and_persisted_dimension_profile_and_structure_must_match(self):
        mutations = (
            (("manifest", "world", "dimension_min_y"), 0),
            (("manifest", "world", "dimension_height"), 256),
            (("manifest", "world", "resolved_max_mountain_y"), 320),
            (("manifest", "world", "biome_integration"), "auto"),
            (("manifest", "world", "resolved_biome_integration"), "auto"),
            (("manifest", "world", "generate_structures"), False),
            (("manifest", "world", "profile_options", "generation", "caves"), False),
            (("saved-settings", "savedWorld", "generate_structures"), False),
            (("saved-settings", "savedWorld", "profile_options", "zoom"), 9),
        )
        for keys, value in mutations:

            def mutate(documents):
                target = documents
                for key in keys[:-1]:
                    target = target[key]
                target[keys[-1]] = value

            with self.subTest(keys=keys):
                try:
                    self.assertNotEqual(0, self.execute(mutate=mutate))
                    index = self.index()
                    self.assertEqual("failed", index["status"])
                    self.assertEqual("complete", index["probes"]["synthetic"]["status"])
                    self.assertTrue(index["failures"])
                finally:
                    if self.output.exists():
                        shutil.rmtree(self.output)

    def test_runtime_configuration_stages_exact_bytes_and_omits_mutable_cache(self):
        config = self.root / "retained configuration.properties"
        config.write_bytes(b"source-mode=retained\n")
        cache = self.root / "later cache copy.bin"
        cache.write_bytes(b"mutable cache after preview")
        original = self.root / "original input inventory.json"
        original.write_bytes(b'{"record":"original bytes"}')
        prepared = deepcopy(self.prepared)
        prepared["runtimeInputs"] = [
            dict(
                source=config,
                path="config/terrarium-expanded.properties",
                sha256=bundle.digest(config),
            ),
            dict(source=cache, path="cache/tiles/0/0.bin", sha256=bundle.digest(cache)),
        ]
        prepared["retainedInputs"] = [
            dict(
                source=original,
                path="original/inventory.json",
                sha256=bundle.digest(original),
            )
        ]
        self.assertEqual(0, self.execute(prepared=prepared))
        request = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertEqual(
            [
                {
                    "path": "config/terrarium-expanded.properties",
                    "destination": "config/terrarium-expanded.properties",
                    "sha256": bundle.digest(config),
                }
            ],
            request["runtimeConfiguration"],
        )
        self.assertEqual(
            config.read_bytes(),
            (self.output / "inputs/config/terrarium-expanded.properties").read_bytes(),
        )
        self.assertEqual(
            original.read_bytes(),
            (self.output / "inputs/original/inventory.json").read_bytes(),
        )
        self.assertFalse((self.output / "inputs/cache").exists())
        for reference in self.index()["inputArtifacts"]:
            bundle.verify_reference(self.output, reference)

    def test_long_retained_input_and_runtime_paths_keep_logical_hashed_references(self):
        # Java writes these paths even when the ordinary Windows Python I/O
        # APIs still enforce MAX_PATH. Exercise actual staging and retention.
        relative = Path("original")
        for index in range(5):
            relative /= f"retained-input-segment-{index}-" + "x" * 48
        source = self.root / "source bytes" / relative / "inventory.json"
        self.assertGreater(len(str(source)), 320)
        self.addCleanup(shutil.rmtree, bundle.filesystem_path(self.root), True)
        source_io = bundle.filesystem_path(source)
        source_io.parent.mkdir(parents=True)
        source_io.write_bytes(b'{"retained":"long path original bytes"}\n')
        prepared = deepcopy(self.prepared)
        prepared["retainedInputs"] = [
            dict(
                source=source,
                path=(relative / "inventory.json").as_posix(),
                sha256=bundle.digest(source),
            )
        ]
        runtime_relative = (
            Path("configuration") / relative / "extra-runtime-record.json"
        )

        def launcher(*arguments):
            code, run = self.write_run(*arguments)
            runtime_path = bundle.filesystem_path(run / runtime_relative)
            runtime_path.parent.mkdir(parents=True)
            runtime_path.write_bytes(b'{"phase":"synthetic closed runtime"}\n')
            manifest = bundle.read_json(run / "manifest.json")
            manifest["artifacts"].append(
                dict(
                    path=runtime_relative.as_posix(),
                    complete=True,
                    sha256=bundle.digest(runtime_path),
                    bytes=runtime_path.stat().st_size,
                )
            )
            write_json(run / "manifest.json", manifest)
            return code, run

        self.assertEqual(0, self.execute(prepared=prepared, launcher=launcher))
        staged = self.output / "inputs" / relative / "inventory.json"
        self.assertGreater(len(str(staged)), 320)
        self.assertEqual(
            source_io.read_bytes(), bundle.filesystem_path(staged).read_bytes()
        )
        index = self.index()
        references = index["inputArtifacts"] + index["worlds"][0]["artifacts"]
        self.assertTrue(
            any(
                runtime_relative.as_posix() in reference["path"]
                for reference in references
            )
        )
        for reference in references:
            self.assertFalse(reference["path"].startswith("\\\\?\\"))
            bundle.verify_reference(self.output, reference)

    def test_failed_input_staging_publishes_failure_without_launch(self):
        config = self.root / "changed input.properties"
        config.write_bytes(b"changed after prepare\n")
        prepared = deepcopy(self.prepared)
        prepared["runtimeInputs"] = [
            dict(
                source=config,
                path="config/terrarium-expanded.properties",
                sha256="0" * 64,
            )
        ]
        self.assertNotEqual(0, self.execute(prepared=prepared))
        index = self.index()
        self.assertEqual("failed", index["status"])
        self.assertTrue(any("staging" in failure for failure in index["failures"]))
        self.assertEqual("failed", index["probes"]["synthetic"]["status"])
        self.assertTrue((self.output / "report.html").is_file())
        self.assertEqual([], self.launched)

    def test_configuration_installation_receipt_must_match_request_and_exact_bytes(
        self,
    ):
        config = self.root / "original runtime configuration.properties"
        config.write_bytes(b"configuration=exact bytes\n")
        prepared = deepcopy(self.prepared)
        prepared["runtimeInputs"] = [
            dict(
                source=config,
                path="config/terrarium-expanded.properties",
                sha256=bundle.digest(config),
            )
        ]
        mutations = (
            lambda launch: launch.pop("verificationRuntimeConfiguration"),
            lambda launch: launch["verificationRuntimeConfiguration"].update(
                requestSha256="0" * 64
            ),
            lambda launch: launch["verificationRuntimeConfiguration"].update(files=[]),
            lambda launch: launch["verificationRuntimeConfiguration"]["files"][
                0
            ].update(destination="config/wrong.properties"),
            lambda launch: launch["verificationRuntimeConfiguration"]["files"][
                0
            ].update(sha256="f" * 64),
            lambda launch: launch["verificationRuntimeConfiguration"]["files"][
                0
            ].update(bytes=0),
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                try:
                    self.assertNotEqual(
                        0,
                        self.execute(
                            prepared=prepared,
                            mutate=lambda documents: mutation(documents["launch"]),
                        ),
                    )
                    self.assertEqual("failed", self.index()["status"])
                    self.assertEqual(
                        "complete", self.index()["probes"]["synthetic"]["status"]
                    )
                finally:
                    if self.output.exists():
                        shutil.rmtree(self.output)

    def test_runtime_resource_references_require_exact_paths_hashes_and_lengths(self):
        mutations = (
            lambda receipt: receipt.pop("resources"),
            lambda receipt: receipt["resources"].pop(),
            lambda receipt: receipt["resources"][0].update(
                path="verification/resources/other.json"
            ),
            lambda receipt: receipt["resources"][0].update(sha256="f" * 64),
            lambda receipt: receipt["resources"][0].update(bytes=0),
            lambda receipt: receipt["resources"][0].update(
                resource="/data/unknown.json"
            ),
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                try:
                    self.assertNotEqual(
                        0,
                        self.execute(
                            mutate=lambda documents: mutation(
                                documents["verification-observations"]
                            )
                        ),
                    )
                    self.assertEqual("failed", self.index()["status"])
                    self.assertTrue(self.index()["failures"])
                finally:
                    if self.output.exists():
                        shutil.rmtree(self.output)

    def test_runtime_resource_bytes_tampered_after_receipt_cannot_pass(self):
        def launcher(*arguments):
            code, run = self.write_run(*arguments)
            resource = (
                run
                / "verification/resources/data/minecraft/dimension_type/overworld.json"
            )
            resource.write_bytes(b'{"min_y":0,"height":256}')
            return code, run

        self.assertNotEqual(0, self.execute(launcher=launcher))
        self.assertEqual("failed", self.index()["status"])
        self.assertTrue(self.index()["failures"])

    def test_incomplete_empty_or_transparent_squaremap_cannot_pass_without_artifact_list(
        self,
    ):
        for mode in ("incomplete", "empty", "transparent"):

            def launcher(*arguments):
                code, run = self.write_run(*arguments)
                manifest = bundle.read_json(run / "manifest.json")
                render = manifest["squaremap"]
                image = run / "images/surface.png"
                if mode == "incomplete":
                    render["renderCompleted"] = False
                else:
                    image.write_bytes(
                        b""
                        if mode == "empty"
                        else rgba_png(10, 7, b"\x01\x02\x03\x80" * 70)
                    )
                    render["raster"]["sha256"] = bundle.digest(image)
                self.assertEqual([], manifest["artifacts"])
                write_json(run / "manifest.json", manifest)
                write_json(run / "configuration/squaremap/render.json", render)
                return code, run

            with self.subTest(mode=mode):
                try:
                    self.assertNotEqual(0, self.execute(launcher=launcher))
                    self.assertEqual("failed", self.index()["status"])
                    self.assertEqual(
                        "complete", self.index()["probes"]["synthetic"]["status"]
                    )
                finally:
                    if self.output.exists():
                        shutil.rmtree(self.output)

    def test_changed_runtime_resource_identity_is_descriptive_when_settings_match(self):
        prepared = deepcopy(self.prepared)
        prepared["inputHashes"]["profiles"] = [
            {
                "resources": {
                    "/data/minecraft/dimension_type/overworld.json": "a" * 64,
                    "/data/terrarium_expanded/worldgen/noise_settings/earth_overworld.json": "b"
                    * 64,
                }
            }
        ]
        self.assertEqual(0, self.execute(prepared=prepared))
        index = self.index()
        self.assertEqual("complete", index["status"])
        self.assertFalse(index["sourceObservations"]["equalityEstablished"])
        self.assertEqual(2, len(index["registryResourceComparison"]))
        self.assertEqual(
            {"different"},
            {record["status"] for record in index["registryResourceComparison"]},
        )

    def test_unsupported_profile_and_output_collision_never_launch(self):
        properties = self.project / "gradle.properties"
        properties.write_text(
            properties.read_text(encoding="utf-8").replace(
                "minecraft_version=1.21.11", "minecraft_version=1.21.1"
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            self.execute()
        shutil.copyfile(PROJECT_ROOT / "gradle.properties", properties)
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "new directory"):
            self.execute()
        self.assertEqual([], self.launched)

    def test_parent_changes_before_launch_and_after_observation_remain_failures(self):
        for after_observation in (False, True):
            changed = deepcopy(self.prepared)
            changed["parent"]["indexSha256"] = "f" * 64
            calls = (
                [self.prepared, self.prepared, changed]
                if after_observation
                else [self.prepared, changed]
            )
            with self.subTest(after_observation=after_observation):
                self.assertNotEqual(0, self.execute(prepare_calls=calls))
                index = self.index()
                self.assertEqual("failed", index["status"])
                self.assertTrue(
                    any("changed" in failure for failure in index["failures"])
                )
                self.assertEqual(int(after_observation), len(self.launched))
                self.assertEqual(
                    "complete" if after_observation else "failed",
                    index["probes"]["synthetic"]["status"],
                )
                shutil.rmtree(self.output)

    def test_launcher_exception_and_foreign_runtime_never_become_success(self):
        def crash(*arguments):
            raise RuntimeError("injected launcher failure")

        self.assertNotEqual(0, self.execute(launcher=crash))
        self.assertEqual("failed", self.index()["status"])
        self.assertIn("injected launcher failure", self.index()["failures"])
        shutil.rmtree(self.output)
        foreign = self.root / "existing player save"
        foreign.mkdir()
        marker = foreign / "do-not-touch.txt"
        marker.write_text("player data", encoding="utf-8")
        self.assertNotEqual(0, self.execute(launcher=lambda *arguments: (0, foreign)))
        self.assertEqual("player data", marker.read_text(encoding="utf-8"))
        self.assertEqual("failed", self.index()["status"])
        self.assertFalse((self.output / "worlds").exists())
        self.assertEqual([], self.launched)

    def test_incomplete_or_tampered_declared_artifact_fails(self):
        for path, digest in (
            ("images/missing.png", "a" * 64),
            ("images/surface.png", "0" * 64),
        ):
            with self.subTest(path=path):
                self.assertNotEqual(
                    0,
                    self.execute(
                        mutate=lambda documents: documents["manifest"].update(
                            artifacts=[
                                {
                                    "path": path,
                                    "complete": True,
                                    "sha256": digest,
                                    "bytes": 1,
                                }
                            ]
                        )
                    ),
                )
                self.assertEqual("failed", self.index()["status"])
                shutil.rmtree(self.output)

    def test_unsupported_paired_control_and_tick_budget_never_launch(self):
        registry = {
            "synthetic": verification_runtime_policy.ProbeSpec("synthetic", worlds=2)
        }
        with self.assertRaisesRegex(ValueError, "Unsupported verification world count"):
            self.execute(probes=("synthetic",), registry=registry)
        registry = {
            "fluid-updates": verification_runtime_policy.ProbeSpec(
                "fluid-updates", max_ticks=20
            )
        }
        with self.assertRaisesRegex(ValueError, "tick budget"):
            self.execute(probes=("fluid-updates",), registry=registry, fluid_ticks=21)
        self.assertEqual([], self.launched)
        self.assertFalse(self.output.exists())
