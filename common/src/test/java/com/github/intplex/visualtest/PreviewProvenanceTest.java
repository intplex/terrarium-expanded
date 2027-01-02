package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.github.intplex.earth.terrain.TerrainSampleProvenance;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

class PreviewProvenanceTest {
    @Test
    void frozenParentGridBoundsReplayAndRejectsChangedCoordinatesOrAdditionalPoints() {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(-251, -127, 261, 385), 1);
        JsonObject request = request(planes);
        JsonObject sampling = PreviewProvenance.validateSampling(request, planes);
        assertEquals(4096, sampling.getAsJsonArray("points").size());
        assertEquals(
                -251,
                sampling.getAsJsonArray("points").get(0).getAsJsonObject().get("x").getAsInt());
        JsonObject changed = request.deepCopy();
        changed.getAsJsonObject("provenanceSampling")
                .getAsJsonArray("points")
                .get(0)
                .getAsJsonObject()
                .addProperty("x", -250);
        assertThrows(
                IllegalArgumentException.class,
                () -> PreviewProvenance.validateSampling(changed, planes));
        JsonObject extra = request.deepCopy();
        extra.getAsJsonObject("provenanceSampling").getAsJsonArray("points").add(new JsonObject());
        assertThrows(
                IllegalArgumentException.class,
                () -> PreviewProvenance.validateSampling(extra, planes));
    }

    @Test
    void disabledReplayRejectsAHiddenReplayGridAndAcceptsNoSelection() {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(-5, -3, 5, 4), 4);
        JsonObject request = new JsonObject();
        assertNull(PreviewProvenance.validateSampling(request, planes));
        request.addProperty("sourceProvenance", false);
        assertNull(PreviewProvenance.validateSampling(request, planes));
        request.add("provenanceSampling", request(planes).get("provenanceSampling"));
        assertThrows(
                IllegalArgumentException.class,
                () -> PreviewProvenance.validateSampling(request, planes));
    }

    @Test
    void
            scenarioDerivedReplayBoundsMustMatchProductionProjectionWhileExplicitBoundsCanSelectAnArea() {
        var scenario = new PreviewPlanes.Bounds(-128, -256, 128, 0);
        var explicit = new PreviewPlanes.Bounds(-5, -3, 5, 4);
        JsonObject request = new JsonObject();
        request.addProperty("sourceProvenance", true);
        request.addProperty("replayBoundsSource", "scenario-region");
        PreviewWorker.validateReplayBounds(request, scenario, scenario);
        assertThrows(
                IllegalArgumentException.class,
                () -> PreviewWorker.validateReplayBounds(request, explicit, scenario));
        request.addProperty("replayBoundsSource", "explicit-block-bounds");
        PreviewWorker.validateReplayBounds(request, explicit, scenario);
    }

    @Test
    void replayRetainsSuccessfulDecisionsAndLeavesFailedCoordinatesUnclassified() {
        PreviewPlanes planes = new PreviewPlanes(new PreviewPlanes.Bounds(-5, -3, 5, 4), 4);
        JsonObject sampling = PreviewProvenance.validateSampling(request(planes), planes);
        AtomicInteger called = new AtomicInteger();
        JsonObject result =
                PreviewProvenance.replay(
                        "fixture",
                        sampling,
                        (x, z) -> {
                            called.incrementAndGet();
                            if (x == 1) {
                                throw new IllegalStateException("Fixture source missing");
                            }
                            return new TerrainSampleProvenance(
                                    x,
                                    z,
                                    10,
                                    TerrainSampleProvenance.PREVIEW_PHASE,
                                    true,
                                    123.0,
                                    123.0,
                                    100,
                                    false,
                                    false,
                                    true,
                                    null,
                                    null,
                                    null,
                                    1,
                                    2,
                                    false,
                                    null,
                                    List.of(),
                                    new TerrainSampleProvenance.RecoveryDecision(
                                            "positive-input-preserved", 9, 123.0),
                                    new TerrainSampleProvenance.RecoveryDecision(
                                            "not-eligible", null, null));
                        });
        assertEquals(6, called.get());
        assertEquals("partial", result.get("status").getAsString());
        assertEquals(4, result.get("completeSamples").getAsInt());
        assertEquals(2, result.get("failedSamples").getAsInt());
        assertEquals("pre-snapshot-refinement", result.get("algorithmStage").getAsString());
        assertFalse(
                result.getAsJsonArray("observations").get(1).getAsJsonObject().has("provenance"));
        assertEquals(sampling, result.getAsJsonObject("sampling"));
        assertArrayEquals(new int[6], planes.integers.get("terrainY"));
    }

    static JsonObject request(PreviewPlanes planes) {
        JsonObject request = new JsonObject();
        request.addProperty("sourceProvenance", true);
        JsonObject sampling = new JsonObject();
        sampling.addProperty("policy", PreviewProvenance.POLICY);
        sampling.addProperty("maxSamples", PreviewProvenance.MAX_SAMPLES);
        sampling.addProperty("width", planes.width);
        sampling.addProperty("height", planes.height);
        int strideU = Math.ceilDiv(planes.width, 64);
        int strideV = Math.ceilDiv(planes.height, 64);
        sampling.addProperty("strideU", strideU);
        sampling.addProperty("strideV", strideV);
        JsonArray points = new JsonArray();
        for (int v = 0; v < planes.height; v += strideV) {
            for (int u = 0; u < planes.width; u += strideU) {
                JsonObject point = new JsonObject();
                point.addProperty("sampleIndex", v * planes.width + u);
                point.addProperty("u", u);
                point.addProperty("v", v);
                point.addProperty("x", planes.sampleX(u));
                point.addProperty("z", planes.sampleZ(v));
                points.add(point);
            }
        }
        sampling.add("points", points);
        request.add("provenanceSampling", sampling);
        return request;
    }
}
