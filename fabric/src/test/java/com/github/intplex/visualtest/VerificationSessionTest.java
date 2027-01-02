package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

class VerificationSessionTest {
    @TempDir Path temporary;
    private final RegionBounds bounds =
            new RegionBounds(-17, -1, 1, 17, 1, 10, -8, 8, "block-bounds");

    @Test
    void requestsMustNameInstalledProbesAndCannotDuplicateThem() {
        assertThrows(
                IllegalArgumentException.class,
                () -> prepare(request(), List.of(VerificationSession.synthetic())));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        prepare(
                                request("water-placement"),
                                List.of(VerificationSession.synthetic())));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        prepare(
                                request("synthetic", "synthetic"),
                                List.of(VerificationSession.synthetic())));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        prepare(
                                request("synthetic"),
                                List.of(
                                        VerificationSession.synthetic(),
                                        VerificationSession.synthetic())));
    }

    @Test
    void syntheticObserversCannotBeSelectedAsScientificMeasurements() {
        JsonObject request = request("synthetic");
        request.remove("testOnly");
        var failure =
                assertThrows(
                        IllegalArgumentException.class,
                        () -> prepare(request, List.of(VerificationSession.synthetic())));
        assertTrue(failure.getMessage().contains("private lifecycle"));
    }

    @Test
    void boundsHaloAndTickBudgetMustMatchTheGeneratedScenario() {
        JsonObject wrongBounds = request("synthetic");
        wrongBounds.getAsJsonObject("blockBounds").addProperty("minX", -16);
        assertThrows(
                IllegalArgumentException.class,
                () -> prepare(wrongBounds, List.of(VerificationSession.synthetic())));
        JsonObject wrongHalo = request("synthetic");
        wrongHalo.addProperty("haloChunks", 2);
        assertThrows(
                IllegalArgumentException.class,
                () -> prepare(wrongHalo, List.of(VerificationSession.synthetic())));
        JsonObject ticks = request("synthetic");
        ticks.addProperty("fluidTicks", 1);
        assertThrows(
                IllegalArgumentException.class,
                () -> prepare(ticks, List.of(VerificationSession.synthetic())));
    }

    @Test
    void requestedObserversShareOneImmutableInitialPhaseAndUnrequestedObserversDoNotRun() {
        AtomicInteger unrequested = new AtomicInteger();
        var ignored =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "unrequested";
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        unrequested.incrementAndGet();
                        return new JsonObject();
                    }
                };
        JsonObject request = request("synthetic-one", "synthetic-two");
        var session =
                prepare(
                        request,
                        List.of(
                                VerificationSession.synthetic("synthetic-one"),
                                ignored,
                                VerificationSession.synthetic("synthetic-two")));
        request.getAsJsonObject("blockBounds").addProperty("minX", 200);
        JsonObject result = session.capture(context(true));
        assertEquals("complete", result.get("status").getAsString());
        assertEquals(-17, result.getAsJsonObject("blockBounds").get("minX").getAsInt());
        assertEquals(0, unrequested.get());
        assertEquals(2, result.getAsJsonObject("probes").size());
        for (String id : List.of("synthetic-one", "synthetic-two")) {
            JsonObject probe = result.getAsJsonObject("probes").getAsJsonObject(id);
            assertEquals(VerificationSession.PHASE, probe.get("phase").getAsString());
            assertEquals(123, probe.get("tick").getAsInt());
            assertEquals(456L, probe.get("gameTime").getAsLong());
        }
    }

    @Test
    void observerExceptionsRemainFailedWhileOtherRequestedObservationsAreRetained() {
        var session =
                prepare(
                        request("synthetic-exception", "synthetic"),
                        List.of(
                                VerificationSession.synthetic("synthetic-exception"),
                                VerificationSession.synthetic()));
        JsonObject result = session.capture(context(true));
        assertEquals("failed", result.get("status").getAsString());
        JsonObject probes = result.getAsJsonObject("probes");
        assertEquals(
                "failed",
                probes.getAsJsonObject("synthetic-exception").get("status").getAsString());
        assertTrue(
                probes.getAsJsonObject("synthetic-exception")
                        .get("error")
                        .getAsString()
                        .contains("Injected"));
        assertEquals("complete", probes.getAsJsonObject("synthetic").get("status").getAsString());
    }

    @Test
    void aMissingFullChunkIsAnObservationFailureWithNoNegativeScientificResult() {
        var session = prepare(request("synthetic"), List.of(VerificationSession.synthetic()));
        JsonObject result = session.capture(context(false));
        assertEquals("failed", result.get("status").getAsString());
        JsonObject outcome = result.getAsJsonObject("probes").getAsJsonObject("synthetic");
        assertFalse(outcome.has("evidence"));
        assertTrue(outcome.get("error").getAsString().contains("non-FULL"));
    }

    @Test
    void nullObservationsFailAndMutableProbeCopiesCannotAlterLaterReaders() {
        var changing =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "changing";
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        context.footprint().addProperty("complete", false);
                        context.region().addProperty("halo_chunks", 99);
                        return null;
                    }
                };
        JsonObject result =
                prepare(
                                request("changing", "synthetic"),
                                List.of(changing, VerificationSession.synthetic()))
                        .capture(context(true));
        assertEquals("failed", result.get("status").getAsString());
        assertEquals(
                "complete",
                result.getAsJsonObject("probes")
                        .getAsJsonObject("synthetic")
                        .get("status")
                        .getAsString());
        assertTrue(result.getAsJsonObject("footprint").get("complete").getAsBoolean());
    }

    @Test
    void aSessionCanOnlyBeArmedOnce() {
        var session = prepare(request("synthetic"), List.of(VerificationSession.synthetic()));
        session.arm();
        assertThrows(IllegalArgumentException.class, session::arm);
    }

    @Test
    void anUnrequestedCaveProbeDoesNotAllocateOrReadWorldState() {
        JsonObject request = request("synthetic");
        // There is deliberately no cave preflight and no server in this context.
        var session =
                prepare(
                        request,
                        List.of(new CaveDrainageProbe(request), VerificationSession.synthetic()));
        JsonObject result = session.capture(context(true));
        session.writeProbes(result);
        assertEquals("complete", result.get("status").getAsString());
        assertFalse(result.getAsJsonObject("probes").has("caves"));
        assertFalse(java.nio.file.Files.exists(temporary.resolve("verification/caves")));
    }

    @Test
    void anUnrequestedAquiferProbeDoesNotInstallSourcesOrScheduleAnObservation() {
        JsonObject request = request("synthetic");
        var session =
                prepare(
                        request,
                        List.of(new AquiferProbe(request, null), VerificationSession.synthetic()));
        JsonObject result = session.capture(context(true));
        session.writeProbes(result);
        assertEquals("complete", result.get("status").getAsString());
        assertFalse(result.getAsJsonObject("probes").has("aquifers"));
        assertFalse(com.github.intplex.earth.terrain.SourceInputObservation.enabled());
        assertFalse(java.nio.file.Files.exists(temporary.resolve("verification/aquifers")));
    }

    @Test
    void anUnrequestedFluidProbeHasNoPlanValidationWorldReadOrSecondSnapshot() {
        JsonObject request = request("synthetic");
        var session =
                prepare(
                        request,
                        List.of(new FluidUpdatesProbe(request), VerificationSession.synthetic()));
        assertEquals(0, session.extraTicks());
        JsonObject result = session.capture(context(true));
        session.writeProbes(result);
        assertEquals("complete", result.get("status").getAsString());
        assertFalse(result.getAsJsonObject("probes").has("fluid-updates"));
        assertFalse(java.nio.file.Files.exists(temporary.resolve("verification/fluid-updates")));
    }

    @Test
    void anUnrequestedWaterPlacementProbeHasNoPlanValidationOrSourceObservation() {
        JsonObject request = request("synthetic");
        var session =
                prepare(
                        request,
                        List.of(
                                new WaterPlacementProbe(request, null),
                                VerificationSession.synthetic()));
        assertEquals(0, session.extraTicks());
        JsonObject result = session.capture(context(true));
        session.writeProbes(result);
        assertEquals("complete", result.get("status").getAsString());
        assertFalse(result.getAsJsonObject("probes").has("water-placement"));
        assertFalse(com.github.intplex.earth.terrain.SourceInputObservation.enabled());
        assertFalse(Files.exists(temporary.resolve("verification/water-placement")));
    }

    @Test
    void waterPlacementAloneHasOneInitialObservationAndNoTimedEndpoint() {
        AtomicInteger observations = new AtomicInteger();
        var water =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "water-placement";
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        observations.incrementAndGet();
                        return new JsonObject();
                    }
                };
        var session = prepare(request("water-placement"), List.of(water));
        assertEquals(0, session.extraTicks());
        JsonObject result = session.capture(context(true));
        session.writeProbes(result);
        assertEquals(1, observations.get());
        assertEquals(1, result.getAsJsonObject("probes").size());
        assertFalse(result.getAsJsonObject("probes").has("fluid-updates"));
    }

    @Test
    void everyGenerationFreezeHookRunsBeforeAnyInitialCapture() {
        AtomicInteger hooks = new AtomicInteger();
        var first =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "first";
                    }

                    @Override
                    public void beforeCapture(VerificationSession.Context context) {
                        hooks.incrementAndGet();
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        assertEquals(2, hooks.get());
                        return new JsonObject();
                    }
                };
        var second =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "second";
                    }

                    @Override
                    public void beforeCapture(VerificationSession.Context context) {
                        hooks.incrementAndGet();
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        assertEquals(2, hooks.get());
                        return new JsonObject();
                    }
                };
        assertEquals(
                "complete",
                prepare(request("first", "second"), List.of(first, second))
                        .capture(context(true))
                        .get("status")
                        .getAsString());
    }

    @Test
    void aquiferCaptureAlwaysPrecedesOtherProbesRegardlessOfSelectionOrder() {
        List<String> captures = new java.util.ArrayList<>();
        var other =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "other";
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        captures.add(id());
                        return new JsonObject();
                    }
                };
        var aquifers =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "aquifers";
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        captures.add(id());
                        return new JsonObject();
                    }
                };
        JsonObject result =
                prepare(request("other", "aquifers"), List.of(other, aquifers))
                        .capture(context(true));
        assertEquals("complete", result.get("status").getAsString());
        assertEquals(List.of("aquifers", "other"), captures);
    }

    @Test
    void failedFreezeHooksRetainCommonClocksAndDoNotEraseOtherObservations() {
        AtomicInteger captures = new AtomicInteger();
        var failing =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "failure";
                    }

                    @Override
                    public void beforeCapture(VerificationSession.Context context) {
                        throw new IllegalStateException("freeze failed");
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        captures.incrementAndGet();
                        return new JsonObject();
                    }
                };
        JsonObject result =
                prepare(
                                request("failure", "synthetic"),
                                List.of(failing, VerificationSession.synthetic()))
                        .capture(context(true));
        assertEquals("failed", result.get("status").getAsString());
        assertEquals(0, captures.get());
        JsonObject failed = result.getAsJsonObject("probes").getAsJsonObject("failure");
        assertEquals("failed", failed.get("status").getAsString());
        assertEquals(VerificationSession.PHASE, failed.get("phase").getAsString());
        assertEquals(123, failed.get("tick").getAsInt());
        assertEquals(456L, failed.get("gameTime").getAsLong());
        assertTrue(failed.get("error").getAsString().contains("freeze failed"));
        assertEquals(
                "complete",
                result.getAsJsonObject("probes")
                        .getAsJsonObject("synthetic")
                        .get("status")
                        .getAsString());
    }

    @Test
    void encodersRunOnlyAfterAllInitialObservationsAndRetainFailures() {
        AtomicInteger captures = new AtomicInteger();
        var first =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "first";
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        captures.incrementAndGet();
                        return new JsonObject();
                    }

                    @Override
                    public JsonObject write(Path run, JsonObject captured) {
                        assertEquals(2, captures.get());
                        throw new IllegalStateException("Injected encoder failure");
                    }
                };
        var second =
                new VerificationSession.Probe() {
                    @Override
                    public String id() {
                        return "second";
                    }

                    @Override
                    public JsonObject capture(VerificationSession.Context context) {
                        captures.incrementAndGet();
                        return new JsonObject();
                    }

                    @Override
                    public JsonObject write(Path run, JsonObject captured) {
                        captured.addProperty("encoded", true);
                        return captured;
                    }
                };
        var session = prepare(request("first", "second"), List.of(first, second));
        JsonObject result = session.capture(context(true));
        assertEquals("complete", result.get("status").getAsString());
        session.writeProbes(result);
        assertEquals("failed", result.get("status").getAsString());
        assertTrue(
                result.getAsJsonObject("probes")
                        .getAsJsonObject("first")
                        .get("error")
                        .getAsString()
                        .contains("encoder failure"));
        assertTrue(
                result.getAsJsonObject("probes")
                        .getAsJsonObject("second")
                        .getAsJsonObject("evidence")
                        .get("encoded")
                        .getAsBoolean());
    }

    @Test
    void resourceReadFailureRetainsEverySuccessfulInitialProbeObservation() {
        var session =
                prepare(
                        request("synthetic-one", "synthetic-two"),
                        List.of(
                                VerificationSession.synthetic("synthetic-one"),
                                VerificationSession.synthetic("synthetic-two")));
        JsonObject result =
                session.captureWithResources(
                        context(true),
                        () -> {
                            throw new java.io.IOException("Injected missing active resource");
                        });
        assertEquals("failed", result.get("status").getAsString());
        assertTrue(
                result.get("resourceFailure")
                        .getAsString()
                        .contains("Injected missing active resource"));
        assertTrue(result.getAsJsonArray("resources").isEmpty());
        assertEquals(123, result.get("tick").getAsInt());
        for (String id : List.of("synthetic-one", "synthetic-two")) {
            JsonObject outcome = result.getAsJsonObject("probes").getAsJsonObject(id);
            assertEquals("complete", outcome.get("status").getAsString());
            assertTrue(outcome.getAsJsonObject("evidence").get("full").getAsBoolean());
        }
    }

    private VerificationSession.Context context(boolean full) {
        JsonObject footprint = new JsonObject();
        footprint.addProperty("complete", full);
        footprint.addProperty("requested_chunk_count", bounds.requestedChunkCount());
        footprint.addProperty(
                "completed_chunk_count", bounds.requestedChunkCount() - (full ? 0 : 1));
        return new VerificationSession.Context(
                null, temporary, bounds.toJson(), footprint, 123, 456L);
    }

    private JsonObject request(String... ids) {
        JsonObject request = new JsonObject();
        request.addProperty("schemaVersion", 1);
        request.addProperty("kind", "minecraft-verification-request");
        request.addProperty("id", "verify-test");
        JsonObject selected = new JsonObject();
        for (String key : List.of("minX", "minZ", "maxXExclusive", "maxZExclusive")) {
            selected.add(key, bounds.toJson().getAsJsonObject("interior").get(key));
        }
        request.add("blockBounds", selected);
        request.addProperty("haloChunks", 1);
        request.addProperty("testOnly", true);
        JsonArray probes = new JsonArray();
        for (String id : ids) {
            probes.add(id);
        }
        request.add("probes", probes);
        return request;
    }

    private VerificationSession prepare(
            JsonObject request, List<VerificationSession.Probe> probes) {
        return VerificationSession.prepare(
                temporary, request, "run-test", "a".repeat(64), bounds, probes);
    }
}
