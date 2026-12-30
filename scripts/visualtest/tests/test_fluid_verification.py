"""Timed fluid dispatch and retained endpoint evidence without a game process."""

import gzip
import json
import shutil
import unittest
from copy import deepcopy

import visualtest.previews.bundle as bundle
import visualtest.verification.runtime.policy as verification_runtime_policy
from visualtest.analysis.results import load_result_source
from visualtest.tests.support.verification import VerificationFixture
from visualtest.tests.test_preview import write_json
from visualtest.verification.runtime.paths import _reference as evidence_reference


def install_fluid_evidence(
    run, request, settings, *, mutate_evidence=None, mutate_final=None
):
    """Install immutable two-endpoint observations in a closed producer fixture."""
    receipt_path = run / "verification-observations.json"
    receipt = bundle.read_json(receipt_path)
    bounds = request["blockBounds"]
    minimum = settings["min_y"]
    maximum = minimum + settings["height"]
    count = (bounds["maxXExclusive"] - bounds["minX"]) * (
        bounds["maxZExclusive"] - bounds["minZ"]
    )
    delta = request["fluidTicks"]
    header = dict(
        schemaVersion=1,
        policyVersion="fluid-updates-v1",
        phase=verification_runtime_policy.PHASE,
        tick=receipt["tick"],
        gameTime=receipt["gameTime"],
        blockBounds=deepcopy(bounds),
        haloChunks=request["haloChunks"],
        minY=minimum,
        maxYExclusive=maximum,
        columnCount=count,
        voxelCount=count * (maximum - minimum),
    )

    def interval(low, high, *, wet=False, waterlogged=False):
        return dict(
            minY=low,
            maxYExclusive=high,
            fluidId="minecraft:water" if wet else None,
            blockId=(
                "minecraft:oak_slab"
                if waterlogged
                else "minecraft:water"
                if wet
                else "minecraft:air"
            ),
            source=wet,
            amount=8 if wet else 0,
            waterlogged=waterlogged,
            falling=False if wet else None,
        )

    columns = [
        dict(
            x=x,
            z=z,
            mappedWaterSurfaceY=1,
            waterDataComplete=True,
            intervals=[interval(minimum, 0), interval(0, 1), interval(1, maximum)],
        )
        for z in range(bounds["minZ"], bounds["maxZExclusive"])
        for x in range(bounds["minX"], bounds["maxXExclusive"])
    ]
    columns[0]["intervals"][1] = interval(0, 1, wet=True)
    initial = dict(header, kind="fluid-update-columns-v1", columns=columns)
    final = deepcopy(initial)
    final.update(tick=header["tick"] + delta, gameTime=header["gameTime"] + delta)
    final["columns"][0]["intervals"][1] = interval(0, 1)
    final["columns"][1]["intervals"][1] = interval(0, 1, wet=True, waterlogged=True)
    if mutate_final:
        mutate_final(final)
    references = {}
    for name, document in (("initial", initial), ("final", final)):
        relative = "verification/fluid-updates/" + name + ".json.gz"
        path = run / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        decoded = json.dumps(document, separators=(",", ":")).encode("utf-8")
        path.write_bytes(gzip.compress(decoded, mtime=0))
        references[name] = dict(
            path=relative,
            sha256=bundle.digest(path),
            bytes=path.stat().st_size,
            decodedBytes=len(decoded),
        )
    evidence = dict(
        header,
        kind="fluid-updates-evidence",
        requestedTickDelta=delta,
        actualTickDelta=delta,
        initialTick=header["tick"],
        finalTick=header["tick"] + delta,
        initialGameTime=header["gameTime"],
        finalGameTime=header["gameTime"] + delta,
        snapshots=references,
        coverage=dict(
            chunks=[
                dict(
                    x=row["x"],
                    z=row["z"],
                    complete=True,
                    fullThroughout=True,
                    blockTickingThroughout=True,
                    observedTicks=delta + 1,
                    interruptedTicks=[],
                )
                for row in receipt["footprint"]["chunks"]
            ]
        ),
    )
    if mutate_evidence:
        mutate_evidence(evidence)
    receipt["probes"]["fluid-updates"]["evidence"] = evidence
    write_json(receipt_path, receipt)
    return evidence


class FluidVerificationTests(VerificationFixture):
    def producer(
        self, *arguments, mutate_evidence=None, mutate_final=None, mutate_receipt=None
    ):
        code, run = self.write_run(*arguments)
        request = bundle.read_json(arguments[1])
        install_fluid_evidence(
            run,
            request,
            self.settings,
            mutate_evidence=mutate_evidence,
            mutate_final=mutate_final,
        )
        if mutate_receipt:
            path = run / "verification-observations.json"
            receipt = bundle.read_json(path)
            mutate_receipt(receipt)
            write_json(path, receipt)
        return code, run

    def execute_fluids(self, ticks=1, **options):
        return self.execute(
            probes=("fluid-updates",),
            fluid_ticks=ticks,
            registry=verification_runtime_policy.PROBES,
            launcher=options.pop("launcher", self.producer),
            **options,
        )

    def result(self):
        return bundle.read_json(self.output / "probes/fluid-updates/result.json")

    def test_one_tick_single_world_publishes_exact_two_endpoint_evidence(self):
        self.assertEqual(0, self.execute_fluids())
        index = self.index()
        self.assertEqual("complete", index["status"])
        self.assertEqual(1, len(self.launched))
        self.assertEqual(1, index["cost"]["tickBudget"])
        request = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertEqual(["fluid-updates"], request["probes"])
        self.assertEqual(1, request["fluidTicks"])
        self.assertIn("fluidUpdates", request)
        self.assertEqual(70, request["fluidUpdates"]["columnCount"])
        result = self.result()
        self.assertEqual("complete", result["status"])
        self.assertEqual(1, result["requestedTickDelta"])
        self.assertEqual(1, result["actualTickDelta"])
        for name in (
            "initial.json.gz",
            "final.json.gz",
            "result.json",
            "changes.json.gz",
            "changes.csv.gz",
            "wet-cell-change.png",
            "wet-cell-change.json",
            "report.html",
        ):
            self.assertTrue((self.output / "probes/fluid-updates" / name).is_file())
        self.assertEqual(1, result["transitions"]["newlyWet"])
        self.assertEqual(1, result["transitions"]["newlyDry"])
        self.assertEqual(1, result["transitions"]["waterlogged"])
        for endpoint in ("initial", "final"):
            original = (
                self.launched[0]
                / "verification/fluid-updates"
                / (endpoint + ".json.gz")
            )
            retained = self.output / "probes/fluid-updates" / (endpoint + ".json.gz")
            self.assertEqual(original.read_bytes(), retained.read_bytes())
        for reference in result["evidence"]:
            bundle.verify_reference(self.output, reference)
        self.assertTrue(self.launched[0].is_relative_to(self.project))
        shutil.rmtree(self.launched[0])
        observed = load_result_source(self.output, probe="fluid-updates").cell(0, 0)
        self.assertEqual("observed", observed["status"])
        self.assertEqual(-1, observed["fields"]["wetCellDelta"])
        self.assertEqual(
            dict(startTick=143, endTick=144, startGameTime=721, endGameTime=722),
            observed["clock"],
        )

    def test_absent_flag_has_no_interval_budget_or_second_capture(self):
        self.assertEqual(0, self.execute())
        request = bundle.read_json(self.output / "inputs/verification-request.json")
        self.assertEqual(0, request["fluidTicks"])
        self.assertNotIn("fluidUpdates", request)
        self.assertEqual(0, self.index()["cost"]["tickBudget"])
        self.assertEqual(
            {"status": "not-requested"}, self.index()["probes"]["fluid-updates"]
        )
        self.assertFalse((self.output / "probes/fluid-updates").exists())
        self.assertFalse((self.launched[0] / "verification/fluid-updates").exists())

    def test_invalid_tick_requests_never_create_output_or_world(self):
        for value in (0, -1, 1.5, True, 1201, 1 << 63):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.execute_fluids(ticks=value)
        self.assertEqual([], self.launched)
        self.assertFalse(self.output.exists())

    def test_pair_memory_budget_rejects_before_output_or_world(self):
        prepared = deepcopy(self.prepared)
        prepared["blockBounds"] = dict(
            minX=0, minZ=0, maxXExclusive=64, maxZExclusive=64
        )
        prepared["cost"]["scoredColumns"] = 4096
        with self.assertRaisesRegex(ValueError, "budget|smaller"):
            self.execute_fluids(prepared=prepared)
        self.assertEqual([], self.launched)
        self.assertFalse(self.output.exists())

    def test_missing_snapshot_and_wrong_interval_fail_durably(self):
        for mutation in (
            lambda evidence: evidence["snapshots"].pop("final"),
            lambda evidence: evidence.update(actualTickDelta=2),
            lambda evidence: evidence.update(finalTick=evidence["finalTick"] + 1),
        ):
            with self.subTest(mutation=mutation):
                try:
                    self.assertNotEqual(
                        0,
                        self.execute_fluids(
                            launcher=lambda *args: self.producer(
                                *args, mutate_evidence=mutation
                            )
                        ),
                    )
                    self.assertEqual("failed", self.index()["status"])
                    self.assertEqual("failed", self.result()["status"])
                    self.assertTrue(self.index()["failures"])
                finally:
                    if self.output.exists():
                        shutil.rmtree(self.output)

    def test_missing_endpoint_file_retains_failed_measurement(self):
        def launcher(*arguments):
            code, run = self.producer(*arguments)
            (run / "verification/fluid-updates/final.json.gz").unlink()
            return code, run

        self.assertNotEqual(0, self.execute_fluids(launcher=launcher))
        self.assertEqual("failed", self.result()["status"])
        retained = self.output / "worlds" / self.index()["worlds"][0]["id"]
        self.assertTrue(
            (retained / "verification/fluid-updates/initial.json.gz").is_file()
        )

    def test_endpoint_clock_disagreement_and_missing_callbacks_fail(self):
        def missed_callback(evidence):
            evidence["coverage"]["chunks"][0]["observedTicks"] -= 1

        for options in (
            dict(
                mutate_final=lambda endpoint: endpoint.update(
                    gameTime=endpoint["gameTime"] + 1
                )
            ),
            dict(mutate_evidence=missed_callback),
        ):
            with self.subTest(options=options):
                try:
                    self.assertNotEqual(
                        0,
                        self.execute_fluids(
                            launcher=lambda *args: self.producer(*args, **options)
                        ),
                    )
                    self.assertEqual("failed", self.result()["status"])
                finally:
                    if self.output.exists():
                        shutil.rmtree(self.output)

    def test_lost_ticking_eligibility_keeps_affected_claims_partial(self):
        def lost_eligibility(evidence):
            chunk = next(
                row
                for row in evidence["coverage"]["chunks"]
                if (row["x"], row["z"]) == (0, 0)
            )
            chunk.update(
                complete=False, blockTickingThroughout=False, interruptedTicks=[144]
            )

        self.assertNotEqual(
            0,
            self.execute_fluids(
                ticks=3,
                launcher=lambda *args: self.producer(
                    *args,
                    mutate_evidence=lost_eligibility,
                    mutate_receipt=lambda receipt: receipt["probes"][
                        "fluid-updates"
                    ].update(status="partial"),
                ),
            ),
        )
        self.assertEqual("partial", self.result()["status"])
        self.assertEqual("partial", self.index()["probes"]["fluid-updates"]["status"])
        self.assertTrue(
            (self.output / "probes/fluid-updates/initial.json.gz").is_file()
        )
        self.assertTrue((self.output / "probes/fluid-updates/final.json.gz").is_file())

    def test_shutdown_mid_window_preserves_failed_probe_and_initial_snapshot(self):
        def launcher(*arguments):
            code, run = self.producer(*arguments)
            path = run / "verification-observations.json"
            receipt = bundle.read_json(path)
            receipt["status"] = "failed"
            receipt["probes"]["fluid-updates"].update(
                status="failed", error="Server stopped during fluid window"
            )
            write_json(path, receipt)
            (run / "verification/fluid-updates/final.json.gz").unlink()
            return 23, run

        self.assertEqual(23, self.execute_fluids(launcher=launcher))
        self.assertEqual("failed", self.index()["status"])
        self.assertEqual("failed", self.result()["status"])
        self.assertIn("stopped", self.result()["error"])
        retained = self.output / "worlds" / self.index()["worlds"][0]["id"]
        self.assertTrue(
            (retained / "verification/fluid-updates/initial.json.gz").is_file()
        )
        self.assertFalse(
            (retained / "verification/fluid-updates/final.json.gz").exists()
        )

    def test_paired_publication_rebases_snapshots_maps_changes_and_inspection(self):
        from visualtest.verification.runtime.pair_publication import (
            _publish_primary_probe,
        )

        attempt = self.output / "attempts/primary"
        directory = attempt / "probes/fluid-updates"
        directory.mkdir(parents=True)
        references = {}
        for name in (
            "initial.json.gz",
            "final.json.gz",
            "changes.json.gz",
            "wet-cell-change.json",
        ):
            path = directory / name
            path.write_bytes((name + " retained test evidence").encode("utf-8"))
            references[name] = evidence_reference(attempt, path)
        links = list(references.values())
        primary_result = dict(
            schemaVersion=1,
            kind="terrain-probe-result",
            id="fluid-primary:fluid-updates",
            probe="fluid-updates",
            status="complete",
            worldId="fluid-primary",
            phase=verification_runtime_policy.PHASE,
            blockBounds=self.bounds,
            fields=dict(wetCellDelta=dict(units="voxels")),
            snapshots={
                "initial": references["initial.json.gz"],
                "final": references["final.json.gz"],
            },
            changes=references["changes.json.gz"],
            map=references["wet-cell-change.json"],
            evidence=links,
            observations=[
                dict(
                    x=self.bounds["minX"],
                    z=self.bounds["minZ"],
                    worldId="fluid-primary",
                    recordType="fluid-interval",
                    phase=verification_runtime_policy.PHASE,
                    clock=dict(
                        startTick=143, endTick=144, startGameTime=721, endGameTime=722
                    ),
                    values=dict(wetCellDelta=-1),
                    evidence=links,
                )
            ],
        )
        result_path = directory / "result.json"
        write_json(result_path, primary_result)
        original_bytes = result_path.read_bytes()
        record = dict(
            status="complete",
            result=evidence_reference(attempt, result_path),
            evidence=links,
        )
        published = _publish_primary_probe(
            self.output, attempt, "fluid-updates", record
        )
        result = bundle.read_json(
            bundle.verify_reference(self.output, published["result"])
        )
        for reference in [
            *result["snapshots"].values(),
            result["changes"],
            result["map"],
            *result["evidence"],
            *result["observations"][0]["evidence"],
            *published["evidence"],
        ]:
            self.assertTrue(reference["path"].startswith("attempts/primary/"))
            bundle.verify_reference(self.output, reference)
        self.assertEqual(original_bytes, result_path.read_bytes())
        write_json(
            self.output / "verification.json",
            dict(
                schemaVersion=1,
                kind="terrain-verification",
                id="paired-fluid",
                status="complete",
                parent=self.prepared["parent"],
                blockBounds=self.bounds,
                worlds=[dict(id="fluid-primary")],
                probes={"fluid-updates": published},
            ),
        )
        observed = load_result_source(self.output, probe="fluid-updates").cell(0, 0)
        self.assertEqual("observed", observed["status"])
        self.assertEqual(-1, observed["fields"]["wetCellDelta"])
        self.assertEqual(143, observed["clock"]["startTick"])
        self.assertEqual(144, observed["clock"]["endTick"])


if __name__ == "__main__":
    unittest.main()
