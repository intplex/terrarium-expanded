"""A disposable closed-server evidence fixture with no Minecraft process."""

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import visualtest.previews.bundle as bundle
import visualtest.verification.inputs as verification_inputs
import visualtest.verification.runner as verification
import visualtest.verification.runtime.policy as verification_runtime_policy
import visualtest.verification.runtime.single as verification_runtime_single
from visualtest.maps.raster_png import rgba_png
from visualtest.runtime.paths import PROJECT_ROOT
from visualtest.tests.test_preview import effective_fixture, write_json


class VerificationFixture(unittest.TestCase):
    """Reusable synthetic producer and invocation boundary for probe tests."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="verification lifecycle ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "checkout"
        self.project.mkdir()
        shutil.copyfile(
            PROJECT_ROOT / "gradle.properties", self.project / "gradle.properties"
        )
        self.source = self.root / "parent"
        self.source.mkdir()
        write_json(
            self.source / "preview.json",
            {"schemaVersion": 1, "kind": "preview", "id": "parent-preview"},
        )
        self.output = self.root / "verification"
        self.eula = self.root / "already accepted eula.txt"
        self.eula.write_text("# Existing acceptance\neula=true\n", encoding="utf-8")
        self.bounds = dict(minX=-5, minZ=-3, maxXExclusive=5, maxZExclusive=4)
        self.preset = bundle.read_json(
            PROJECT_ROOT
            / "common/src/main/resources/data/terrarium_expanded/worldgen/world_preset/earth.json"
        )
        self.settings = effective_fixture()
        source = self.preset["dimensions"]["minecraft:overworld"]["generator"][
            "biome_source"
        ]
        for name in source:
            if name in self.settings:
                source[name] = deepcopy(self.settings[name])
        source["max_mountain_y"] = self.settings["requested_max_mountain_y"]
        source["biome_integration"] = self.settings["requested_biome_integration"]
        self.profile_options = {
            name: deepcopy(value) for name, value in source.items() if name != "type"
        }
        self.scenario = dict(
            schemaVersion=1,
            id="derived-verification",
            seed="9007199254740993",
            settings={
                "worldPreset": "terrarium_expanded:earth",
                "presetFile": "resolved-preset.json",
            },
            serverProperties={"generate-structures": True},
            additionalDatapacks=[],
            region={
                "blockBounds": self.bounds,
                "haloChunks": 2,
                "requestOrder": "sequential",
            },
            data={"mode": "online-cache"},
            captures=[],
            expectations=[],
        )
        self.prepared = dict(
            parent=dict(
                id="parent-preview",
                kind="preview",
                path=str(self.source),
                indexSha256=bundle.digest(self.source / "preview.json"),
            ),
            blockBounds=self.bounds,
            haloChunks=2,
            settings=self.settings,
            scenario=self.scenario,
            preset=self.preset,
            presetBytes=(json.dumps(self.preset) + "\n").encode("utf-8"),
            inputHashes={"scenario": "a" * 64, "preset": "b" * 64},
            changes=[{"path": "captures", "before": "original requests", "after": []}],
            runtimeInputs=[],
            sourceIdentity={
                "status": "unavailable",
                "reason": "synthetic lifecycle only",
            },
            cost=dict(scoredColumns=70, interiorChunks=4, requestedChunks=36),
        )
        self.registry = {
            name: verification_runtime_policy.ProbeSpec(name, test_only=True)
            for name in ("synthetic", "synthetic-two")
        }
        self.launched = []

    def write_run(
        self, scenario_path, request_path, run_id, *, mutate=None, exit_code=0
    ):
        """A complete closed producer, written to the real owned-run boundary."""
        run = self.project / "build/visual-tests" / run_id
        run.mkdir(parents=True, exist_ok=False)
        self.launched.append(run)
        request = bundle.read_json(request_path)
        identity = dict(
            schemaVersion=1,
            runId=run_id,
            requestedBackend="server",
            resolvedBackend="server",
        )
        chunks = [
            dict(
                x=x,
                z=z,
                complete=True,
                generation_failed=False,
                status="minecraft:full",
            )
            for z in range(-3, 3)
            for x in range(-3, 3)
        ]
        receipt = dict(
            schemaVersion=1,
            kind="minecraft-verification-observations",
            id=request["id"],
            runId=run_id,
            requestSha256=bundle.digest(request_path),
            status="complete",
            phase=verification_runtime_policy.PHASE,
            tick=143,
            gameTime=721,
            blockBounds=self.bounds,
            haloChunks=2,
            footprint=dict(
                requested_chunk_count=36,
                completed_chunk_count=36,
                complete=True,
                chunks=chunks,
            ),
            ticketsHeld=True,
            probes={
                name: dict(
                    status="complete",
                    phase=verification_runtime_policy.PHASE,
                    tick=143,
                    gameTime=721,
                    evidence={"synthetic": True},
                )
                for name in request["probes"]
            },
        )
        receipt["resources"] = []
        for resource, value in (
            (
                "/data/minecraft/dimension_type/overworld.json",
                {"min_y": -64, "height": 384},
            ),
            (
                "/data/terrarium_expanded/worldgen/noise_settings/earth_overworld.json",
                {"sea_level": 63, "noise": {"min_y": -64, "height": 384}},
            ),
        ):
            relative = "verification/resources/" + resource.lstrip("/")
            resource_path = run / relative
            write_json(resource_path, value)
            receipt["resources"].append(
                dict(
                    resource=resource,
                    path=relative,
                    sha256=bundle.digest(resource_path),
                    bytes=resource_path.stat().st_size,
                )
            )
        configuration = dict(
            requestSha256=bundle.digest(request_path),
            files=[
                {**item, "bytes": (request_path.parent / item["path"]).stat().st_size}
                for item in request.get("runtimeConfiguration", [])
            ],
        )
        image = run / "images/surface.png"
        image.parent.mkdir()
        image.write_bytes(rgba_png(10, 7, b"\x01\x02\x03\xff" * 70))
        render = dict(
            status="complete",
            preRenderSaveCompleted=True,
            renderCompleted=True,
            bounds=deepcopy(self.bounds),
            raster=dict(
                path="images/surface.png",
                complete=True,
                width=10,
                height=7,
                coveredColumns=70,
                sha256=bundle.digest(image),
            ),
        )
        preset_path = run / "configuration/resolved-earth-preset.json"
        write_json(preset_path, self.preset)
        manifest = dict(
            **identity,
            status="passed",
            requestedSeed=self.scenario["seed"],
            scenarioSha256=bundle.digest(scenario_path),
            serverProperties=self.scenario["serverProperties"],
            resolvedPresetSha256=bundle.digest(preset_path),
            liveSaveCompleted=True,
            serverClosedNormally=True,
            ticketsReleased=True,
            artifacts=[],
            squaremap=render,
            world=dict(
                actual_seed=self.scenario["seed"],
                dimension_min_y=self.settings["min_y"],
                dimension_height=self.settings["height"],
                resolved_max_mountain_y=self.settings["max_mountain_y"],
                biome_integration=self.settings["requested_biome_integration"],
                resolved_biome_integration=self.settings["biome_integration"],
                generate_structures=self.settings["generate_structures"],
                profile_options=deepcopy(self.profile_options),
                resolved_preset=self.preset,
            ),
        )
        documents = {
            "verification-observations": receipt,
            "manifest": manifest,
            "results": dict(**identity, status="passed", assertions=[]),
            "launch-status": dict(
                schemaVersion=1,
                run_id=run_id,
                requestedBackend="server",
                resolvedBackend="server",
                status="success",
            ),
            "launch": dict(
                schemaVersion=1,
                run_id=run_id,
                requestedBackend="server",
                resolvedBackend="server",
                verificationRuntimeConfiguration=configuration,
            ),
            "shutdown": dict(**identity, status="stopped"),
            "saved-settings": dict(
                **identity,
                verified=True,
                savedWorld={
                    "saved_seed": self.scenario["seed"],
                    "generate_structures": self.settings["generate_structures"],
                    "profile_options": deepcopy(self.profile_options),
                },
            ),
        }
        if mutate:
            mutate(documents)
        for name, document in documents.items():
            write_json(run / (name + ".json"), document)
        write_json(run / "configuration/squaremap/render.json", render)
        shutil.copyfile(scenario_path, run / "scenario.json")
        shutil.copyfile(request_path, run / "verification-request.json")
        return exit_code, run

    def execute(
        self,
        *,
        probes=("synthetic",),
        mutate=None,
        exit_code=0,
        prepared=None,
        prepare_calls=None,
        registry=None,
        launcher=None,
        **options,
    ):
        with (
            patch.object(
                verification_inputs,
                "prepare_verification_inputs",
                return_value=prepared or self.prepared,
                side_effect=prepare_calls,
            ),
            patch.object(
                verification_runtime_single,
                "code_identity",
                return_value={
                    "status": "unavailable",
                    "reason": "synthetic lifecycle only",
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return verification.execute_verification(
                self.project,
                self.source,
                self.output,
                self.bounds,
                probes=probes,
                eula=self.eula,
                launch=launcher
                or (
                    lambda *arguments: self.write_run(
                        *arguments, mutate=mutate, exit_code=exit_code
                    )
                ),
                registry=registry or self.registry,
                **options,
            )

    def index(self):
        return bundle.read_json(self.output / "verification.json")
