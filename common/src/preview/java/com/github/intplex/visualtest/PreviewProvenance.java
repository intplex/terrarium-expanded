package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.EarthSamplingFacade;
import com.github.intplex.earth.terrain.TerrainSampleProvenance;
import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import java.util.concurrent.CancellationException;

/** Read-only replay on a frozen grid. This cannot change or certify original snapshot decisions. */
final class PreviewProvenance {
    static final int MAX_SAMPLES = 4096;
    static final String POLICY = "retained-grid-stride-v1";
    private static final Gson JSON = new GsonBuilder().serializeNulls().create();

    @FunctionalInterface
    interface Sampler {
        TerrainSampleProvenance sample(int x, int z);
    }

    private PreviewProvenance() {}

    static boolean requested(JsonObject request) {
        if (!request.has("sourceProvenance")) {
            return false;
        }
        if (!request.get("sourceProvenance").isJsonPrimitive()
                || !request.getAsJsonPrimitive("sourceProvenance").isBoolean()) {
            throw new IllegalArgumentException("sourceProvenance must be a boolean");
        }
        return request.get("sourceProvenance").getAsBoolean();
    }

    static JsonObject validateSampling(JsonObject request, PreviewPlanes planes) {
        if (!requested(request)) {
            require(
                    !request.has("provenanceSampling"),
                    "Unrequested provenance must not carry a replay grid");
            return null;
        }
        require(
                request.has("provenanceSampling")
                        && request.get("provenanceSampling").isJsonObject(),
                "Source provenance requires its frozen plan-wide retained grid");
        JsonObject sampling = request.getAsJsonObject("provenanceSampling");
        require(
                POLICY.equals(sampling.get("policy").getAsString()),
                "Unsupported provenance grid policy");
        require(
                PreviewPlanes.exactInt(sampling, "maxSamples") == MAX_SAMPLES,
                "Replay cap must be 4096 across the plan");
        require(
                PreviewPlanes.exactInt(sampling, "width") == planes.width
                        && PreviewPlanes.exactInt(sampling, "height") == planes.height,
                "Replay parent dimensions differ from retained grid");
        int strideU = Math.ceilDiv(planes.width, 64);
        int strideV = Math.ceilDiv(planes.height, 64);
        require(
                PreviewPlanes.exactInt(sampling, "strideU") == strideU
                        && PreviewPlanes.exactInt(sampling, "strideV") == strideV,
                "Replay strides differ from frozen selection policy");
        JsonArray points = sampling.getAsJsonArray("points");
        int count = Math.ceilDiv(planes.width, strideU) * Math.ceilDiv(planes.height, strideV);
        require(
                points != null && points.size() == count && count <= MAX_SAMPLES,
                "Replay points exceed cap or omit frozen coordinates");
        int next = 0;
        for (int v = 0; v < planes.height; v += strideV) {
            for (int u = 0; u < planes.width; u += strideU) {
                JsonObject point = points.get(next++).getAsJsonObject();
                require(
                        PreviewPlanes.exactInt(point, "sampleIndex") == v * planes.width + u
                                && PreviewPlanes.exactInt(point, "u") == u
                                && PreviewPlanes.exactInt(point, "v") == v
                                && PreviewPlanes.exactInt(point, "x") == planes.sampleX(u)
                                && PreviewPlanes.exactInt(point, "z") == planes.sampleZ(v),
                        "Replay point differs from its retained parent coordinate");
            }
        }
        return sampling.deepCopy();
    }

    static JsonObject replay(String id, JsonObject sampling) {
        var caches = EarthSamplingFacade.LocalTileCaches.hotPathCaches();
        return replay(
                id,
                sampling,
                (x, z) -> EarthSamplingFacade.replayPreviewTerrainSample(x, z, caches));
    }

    static JsonObject replay(String id, JsonObject sampling, Sampler sampler) {
        long started = System.nanoTime();
        JsonObject result = PreviewBundleWriter.record("preview-source-provenance", id);
        result.addProperty("phase", TerrainSampleProvenance.PREVIEW_PHASE);
        result.addProperty("algorithmStage", "pre-snapshot-refinement");
        result.addProperty(
                "interpretation",
                "Additional production sampling replay; does not observe the original generation decisions. Replay Y precedes snapshot refinement even though execution follows retained sampling.");
        result.add("sampling", sampling.deepCopy());
        JsonArray observations = new JsonArray();
        int failed = 0;
        for (var element : sampling.getAsJsonArray("points")) {
            if (Thread.currentThread().isInterrupted()) {
                throw new CancellationException("Preview provenance cancelled");
            }
            JsonObject observation = element.getAsJsonObject().deepCopy();
            try {
                int x = PreviewPlanes.exactInt(observation, "x");
                int z = PreviewPlanes.exactInt(observation, "z");
                TerrainSampleProvenance provenance = sampler.sample(x, z);
                require(
                        provenance != null
                                && provenance.x() == x
                                && provenance.z() == z
                                && TerrainSampleProvenance.PREVIEW_PHASE.equals(provenance.phase()),
                        "Replay result does not match its parent coordinate/phase");
                observation.addProperty("status", "complete");
                observation.add("provenance", JSON.toJsonTree(provenance));
            } catch (CancellationException cancelled) {
                throw cancelled;
            } catch (RuntimeException failure) {
                failed++;
                observation.addProperty("status", "failed");
                observation.addProperty("error", failure.toString());
            }
            observations.add(observation);
        }
        result.add("observations", observations);
        result.addProperty(
                "status",
                failed == 0 ? "complete" : failed == observations.size() ? "failed" : "partial");
        result.addProperty("plannedSamples", observations.size());
        result.addProperty("completeSamples", observations.size() - failed);
        result.addProperty("failedSamples", failed);
        result.addProperty("wallTimeSeconds", (System.nanoTime() - started) / 1_000_000_000.0);
        return result;
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
