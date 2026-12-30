"""Structure probe selection and durable closed-server publication fixtures."""

import unittest
from copy import deepcopy
from unittest.mock import patch

import visualtest.commands.entrypoint as cli
import visualtest.previews.bundle as bundle
import visualtest.verification.runner as verification
import visualtest.verification.runtime.policy as verification_policy
from visualtest.runtime import process
from visualtest.tests.support.verification import VerificationFixture
from visualtest.tests.test_preview import write_json


def install_structure_evidence(run, request, *, starts=None, mutate_generation=None):
    """Install the Java structures protocol into an existing closed-run fixture."""
    receipt_path = run / "verification-observations.json"
    receipt = bundle.read_json(receipt_path)
    bounds = request["blockBounds"]
    halo = request["haloChunks"]
    footprint = dict(
        minX=(bounds["minX"] // 16 - halo) * 16,
        minZ=(bounds["minZ"] // 16 - halo) * 16,
        maxXExclusive=((bounds["maxXExclusive"] - 1) // 16 + halo + 1) * 16,
        maxZExclusive=((bounds["maxZExclusive"] - 1) // 16 + halo + 1) * 16,
        chunkCount=receipt["footprint"]["requested_chunk_count"],
    )
    if starts is None:
        starts = [
            dict(id="minecraft:monument", startChunkX=cx, startChunkZ=0, bounds=box)
            for cx, box in (
                (
                    0,
                    dict(
                        minX=0,
                        minY=40,
                        minZ=0,
                        maxXInclusive=4,
                        maxYInclusive=60,
                        maxZInclusive=3,
                    ),
                ),
                (
                    1,
                    dict(
                        minX=16,
                        minY=40,
                        minZ=0,
                        maxXInclusive=22,
                        maxYInclusive=60,
                        maxZInclusive=3,
                    ),
                ),
                (
                    -1,
                    dict(
                        minX=-6,
                        minY=40,
                        minZ=0,
                        maxXInclusive=-1,
                        maxYInclusive=60,
                        maxZInclusive=3,
                    ),
                ),
            )
        ]
    starts = deepcopy(starts)
    for start in starts:
        x, z = start["startChunkX"] * 16, start["startChunkZ"] * 16
        box = start["bounds"]
        start["startInsideInterior"] = (
            bounds["minX"] <= x < bounds["maxXExclusive"]
            and bounds["minZ"] <= z < bounds["maxZExclusive"]
        )
        start["intersectsInterior"] = (
            box["maxXInclusive"] >= bounds["minX"]
            and box["minX"] < bounds["maxXExclusive"]
            and box["maxZInclusive"] >= bounds["minZ"]
            and box["minZ"] < bounds["maxZExclusive"]
        )
    switches = deepcopy(request["structures"])
    generation = dict(
        requested=deepcopy(switches),
        actual=deepcopy(switches),
        settingsMatch=True,
        disabled=not switches["generateStructures"],
        structurePolicy=[
            dict(id=name, requestedAllowed=allowed, actualAllowed=allowed)
            for name, allowed in (
                ("minecraft:monument", True),
                ("minecraft:village_plains", switches["villages"]),
            )
        ],
        unexpectedStartCount=sum(
            not switches["generateStructures"]
            or (
                s["id"].split(":", 1)[1].startswith("village_")
                and not switches["villages"]
            )
            for s in starts
        ),
    )
    if mutate_generation:
        mutate_generation(generation)
    header = dict(
        schemaVersion=1,
        policyVersion="structures-v1",
        phase=verification_policy.PHASE,
        tick=receipt["tick"],
        gameTime=receipt["gameTime"],
        blockBounds=deepcopy(bounds),
        surveyedFootprint=footprint,
        generation=generation,
    )
    records = dict(
        header,
        starts=starts,
        scope="Valid unique starts in completed interior and declared halo chunks.",
        eligibilityContext="Surface tags do not establish full-radius eligibility.",
    )
    write_json(run / "data/structures.json", records)
    configuration = dict(
        schemaVersion=1,
        snapshotTick=receipt["tick"],
        structure={
            "type": "minecraft:ocean_monument",
            "biomes": "#minecraft:has_structure/ocean_monument",
        },
        structureSet={
            "structures": [{"structure": "minecraft:monument", "weight": 1}],
            "placement": {
                "type": "minecraft:random_spread",
                "spacing": 32,
                "separation": 5,
                "salt": 10387313,
            },
        },
        resolvedMonumentBiomes=["minecraft:deep_ocean"],
        resolvedOceanBiomes=["minecraft:deep_ocean"],
        resourceStack=[],
        eligibilityLimit="Surface tags are descriptive, not full-radius eligibility.",
    )
    write_json(run / "configuration/vanilla-monument.json", configuration)

    def reference(relative):
        path = run / relative
        return dict(
            path=relative, sha256=bundle.digest(path), bytes=path.stat().st_size
        )

    evidence = dict(
        header,
        kind="structures-evidence",
        uniqueStartCount=len(starts),
        startRecords=reference("data/structures.json"),
        monumentConfiguration=reference("configuration/vanilla-monument.json"),
    )
    receipt["probes"]["structures"]["evidence"] = evidence
    write_json(receipt_path, receipt)
    return evidence


class StructuresVerificationTests(VerificationFixture):
    def producer(self, *arguments, starts=None, mutate_generation=None):
        code, run = self.write_run(*arguments)
        request = bundle.read_json(arguments[1])
        install_structure_evidence(
            run, request, starts=starts, mutate_generation=mutate_generation
        )
        return code, run

    def execute_structures(self, **options):
        return self.execute(
            probes=("structures",),
            registry=verification_policy.PROBES,
            launcher=options.pop("launcher", self.producer),
            **options,
        )

    def result(self):
        return bundle.read_json(self.output / "probes/structures/result.json")

    def test_standalone_cli_preserves_generation_and_uses_headless_map_lifecycle(self):
        arguments = [
            "verify",
            str(self.source),
            "--block-bounds",
            "-5",
            "-3",
            "5",
            "4",
            "--output",
            str(self.output),
        ]
        for flags, selected in (
            (["--structures"], ["structures"]),
            (["--caves", "--structures"], ["caves", "structures"]),
        ):
            with (
                self.subTest(flags=flags),
                patch.object(
                    verification, "execute_verification", return_value=0
                ) as execute,
                patch.object(process, "gradle", return_value=0) as gradle,
            ):
                self.assertEqual(0, cli.main([*arguments, *flags]))
                options = execute.call_args.kwargs
                self.assertEqual(selected, options["probes"])
                self.assertEqual(0, options["fluid_ticks"])
                _, run = options["launch"](
                    self.root / "scenario.json",
                    self.root / "request.json",
                    "verify-test-primary",
                )
            properties = gradle.call_args.args[2]
            self.assertEqual("server", properties["visualTestBackend"])
            self.assertEqual("true", properties["visualTestMapOnly"])
            self.assertEqual("false", properties["visualTestScreenshots"])
            self.assertNotIn("visualTestStructures", properties)
            self.assertEqual("verify-test-primary", run.name)

    def test_closed_run_retains_raw_starts_and_publishes_hashed_observations(self):
        original_preset = self.prepared["presetBytes"]
        self.assertEqual(0, self.execute_structures(), self.index().get("failures"))
        index = self.index()
        self.assertEqual("complete", index["status"])
        self.assertEqual(1, len(self.launched))
        self.assertEqual(
            original_preset, (self.output / "inputs/resolved-preset.json").read_bytes()
        )
        request = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertEqual(["structures"], request["probes"])
        self.assertEqual(
            dict(generateStructures=True, villages=True), request["structures"]
        )
        self.assertNotIn("vegetation", request)
        result = self.result()
        self.assertEqual("complete", result["status"])
        self.assertEqual(70, result["scoredAreaColumns"])
        self.assertEqual(36, result["surveyedFootprint"]["chunkCount"])
        self.assertEqual({"tick": 143, "gameTime": 721}, result["clock"])
        self.assertTrue(result["observations"])
        for reference in (
            result["startRecords"],
            result["monumentConfiguration"],
            *result["maps"],
            *result["evidence"],
        ):
            bundle.verify_reference(self.output, reference)
        for row in result["observations"]:
            for reference in row["evidence"]:
                bundle.verify_reference(self.output, reference)
        retained = (
            self.output / "worlds" / index["worlds"][0]["id"] / "data/structures.json"
        )
        self.assertEqual(
            (self.launched[0] / "data/structures.json").read_bytes(),
            retained.read_bytes(),
        )
        self.assertFalse((self.launched[0] / "data/columns.json.gz").exists())
        self.assertEqual({"status": "not-requested"}, index["probes"]["vegetation"])

    def test_omitting_flag_creates_no_structure_request_or_probe_output(self):
        self.assertEqual(0, self.execute())
        request = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertNotIn("structures", request)
        self.assertEqual(
            {"status": "not-requested"}, self.index()["probes"]["structures"]
        )
        self.assertFalse((self.output / "probes/structures").exists())
        self.assertFalse((self.launched[0] / "data/structures.json").exists())

    def test_settings_mismatch_fails_with_observed_starts_preserved(self):
        def mismatch(generation):
            generation["actual"]["generateStructures"] = False
            generation.update(
                settingsMatch=False, disabled=True, unexpectedStartCount=3
            )

        self.assertEqual(
            1,
            self.execute_structures(
                launcher=lambda *args: self.producer(*args, mutate_generation=mismatch)
            ),
        )
        self.assertEqual("failed", self.index()["status"])
        result = self.result()
        self.assertEqual("failed", result["status"])
        self.assertFalse(result["generation"]["settingsMatch"])
        self.assertTrue(result["observations"])
        self.assertEqual(3, result["generation"]["unexpectedStartCount"])
        bundle.verify_reference(self.output, result["startRecords"])

    def test_disabled_and_enabled_empty_censuses_keep_distinct_switches(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                self.output = self.root / ("enabled" if enabled else "disabled")
                self.settings["generate_structures"] = enabled
                self.scenario["serverProperties"]["generate-structures"] = enabled
                self.assertEqual(
                    0,
                    self.execute_structures(
                        launcher=lambda *args: self.producer(*args, starts=[])
                    ),
                )
                result = self.result()
                self.assertEqual(not enabled, result["generation"]["disabled"])
                self.assertEqual(
                    enabled, result["generation"]["actual"]["generateStructures"]
                )
                self.assertEqual([], result["observations"])
                self.assertEqual("complete", result["status"])


if __name__ == "__main__":
    unittest.main()
