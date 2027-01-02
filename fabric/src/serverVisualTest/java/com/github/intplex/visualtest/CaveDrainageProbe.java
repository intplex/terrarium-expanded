package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

import java.nio.file.Path;

/** Explicit, read-only full-height observation. Offline Python owns geometric path traversal. */
final class CaveDrainageProbe implements VerificationSession.Probe {
    private final JsonObject request;
    private WorldDiagnostics.CaveSnapshot snapshot;

    CaveDrainageProbe(JsonObject request) {
        this.request = request.deepCopy();
    }

    @Override
    public String id() {
        return "caves";
    }

    @Override
    public void beforeWorldLoad(Path run, JsonObject scenario, JsonObject preset) {
        validatePlan(request);
    }

    static void validatePlan(JsonObject request) {
        require(
                request.has("caves") && request.get("caves").isJsonObject(),
                "Cave request requires a preflight plan");
        JsonObject plan = request.getAsJsonObject("caves"),
                bounds = request.getAsJsonObject("blockBounds");
        require(
                WorldDiagnostics.caveBounds(bounds).equals(plan.getAsJsonObject("blockBounds")),
                "Cave preflight interior differs");
        int halo = WorldDiagnostics.caveInteger(request, "haloChunks");
        require(
                halo >= 0 && halo <= 8 && WorldDiagnostics.caveInteger(plan, "haloChunks") == halo,
                "Cave preflight halo differs");
        JsonObject observed = plan.getAsJsonObject("observedBounds");
        for (String axis : new String[] {"X", "Z"}) {
            long minimum =
                    Math.floorDiv(WorldDiagnostics.caveInteger(bounds, "min" + axis), 16) * 16L
                            - halo * 16L;
            long maximum =
                    (Math.floorDiv(
                                            WorldDiagnostics.caveInteger(
                                                            bounds, "max" + axis + "Exclusive")
                                                    - 1,
                                            16)
                                    + 1L
                                    + halo)
                            * 16;
            require(
                    WorldDiagnostics.caveInteger(observed, "min" + axis) == minimum
                            && WorldDiagnostics.caveInteger(observed, "max" + axis + "Exclusive")
                                    == maximum,
                    "Cave preflight observed bounds differ");
        }
        var costs =
                WorldDiagnostics.caveCosts(
                        observed,
                        WorldDiagnostics.caveInteger(plan, "minY"),
                        WorldDiagnostics.caveInteger(plan, "maxYExclusive"));
        requireLong(plan, "columnCount", costs.columns());
        requireLong(plan, "voxelCount", costs.voxels());
        requireLong(plan, "estimatedQueueBytes", costs.queueBytes());
        requireLong(plan, "estimatedDecodedBytes", costs.decodedBytes());
        JsonObject limits = plan.getAsJsonObject("limits");
        requireLong(limits, "maxVoxels", WorldDiagnostics.MAX_CAVE_VOXELS);
        requireLong(limits, "maxQueueBytes", WorldDiagnostics.MAX_CAVE_QUEUE_BYTES);
        requireLong(limits, "maxDecodedBytes", WorldDiagnostics.MAX_CAVE_DECODED_BYTES);
        requireLong(limits, "maxCompressedBytes", WorldDiagnostics.MAX_CAVE_COMPRESSED_BYTES);
    }

    @Override
    public JsonObject capture(VerificationSession.Context context) {
        require(snapshot == null, "Cave volume was already captured");
        validatePlan(request);
        JsonObject plan = request.getAsJsonObject("caves");
        var level = context.server().overworld();
        require(
                WorldDiagnostics.caveInteger(plan, "minY") == level.getMinBuildHeight()
                        && WorldDiagnostics.caveInteger(plan, "maxYExclusive")
                                == level.getMinBuildHeight() + level.getHeight(),
                "Actual cave dimension differs from the retained preflight");
        snapshot =
                WorldDiagnostics.snapshotCaves(
                        level, context.region(), context.tick(), context.gameTime());
        return WorldDiagnostics.caveMetadata(snapshot);
    }

    @Override
    public JsonObject write(Path run, JsonObject captured) throws Exception {
        require(
                snapshot != null && WorldDiagnostics.caveMetadata(snapshot).equals(captured),
                "Cave snapshot metadata differs before encoding");
        JsonObject written = WorldDiagnostics.writeCaves(snapshot, run);
        snapshot = null;
        return written;
    }

    private static void requireLong(JsonObject record, String key, long expected) {
        require(
                record != null
                        && record.has(key)
                        && record.get(key).getAsBigDecimal().longValueExact() == expected,
                "Cave preflight differs: " + key);
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
