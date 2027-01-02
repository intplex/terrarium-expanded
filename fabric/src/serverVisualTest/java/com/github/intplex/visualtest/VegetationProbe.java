package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

import java.nio.file.Path;

/** Opt-in placed cover observation; classification and ground share one server-thread scan. */
final class VegetationProbe implements VerificationSession.Probe {
    private final JsonObject request;
    private final RegionBounds bounds;
    private VegetationDiagnostics.Snapshot snapshot;

    VegetationProbe(JsonObject request, RegionBounds bounds) {
        this.request = request.deepCopy();
        this.bounds = bounds;
    }

    @Override
    public String id() {
        return "vegetation";
    }

    @Override
    public void beforeWorldLoad(Path run, JsonObject scenario, JsonObject preset) {
        validatePlan(request);
        require(
                WorldDiagnostics.caveBounds(bounds.toJson().getAsJsonObject("interior"))
                        .equals(
                                WorldDiagnostics.caveBounds(
                                        request.getAsJsonObject("blockBounds"))),
                "Vegetation selection differs from generated bounds");
    }

    static void validatePlan(JsonObject request) {
        require(
                request.has("vegetation") && request.get("vegetation").isJsonObject(),
                "Vegetation request requires a preflight plan");
        JsonObject plan = request.getAsJsonObject("vegetation"),
                selected = request.getAsJsonObject("blockBounds");
        require(
                WorldDiagnostics.caveBounds(selected).equals(plan.getAsJsonObject("blockBounds")),
                "Vegetation preflight interior differs");
        var costs =
                VegetationDiagnostics.costs(
                        selected,
                        WorldDiagnostics.caveInteger(plan, "minY"),
                        WorldDiagnostics.caveInteger(plan, "maxYExclusive"));
        requireLong(plan, "columnCount", costs.columns());
        requireLong(plan, "voxelCount", costs.voxels());
        JsonObject limits = plan.getAsJsonObject("limits");
        requireLong(limits, "maxColumns", VegetationDiagnostics.MAX_COLUMNS);
        requireLong(limits, "maxVoxels", VegetationDiagnostics.MAX_VOXELS);
        requireLong(limits, "maxCompressedBytes", VegetationDiagnostics.MAX_COMPRESSED_BYTES);
        requireLong(limits, "maxDecodedBytes", VegetationDiagnostics.MAX_DECODED_BYTES);
    }

    @Override
    public JsonObject capture(VerificationSession.Context context) {
        require(snapshot == null, "Vegetation was already captured");
        validatePlan(request);
        JsonObject plan = request.getAsJsonObject("vegetation");
        var level = context.server().overworld();
        require(
                WorldDiagnostics.caveInteger(plan, "minY") == level.getMinBuildHeight()
                        && WorldDiagnostics.caveInteger(plan, "maxYExclusive")
                                == level.getMinBuildHeight() + level.getHeight(),
                "Actual vegetation dimension differs from retained preflight");
        snapshot =
                WorldDiagnostics.snapshotVegetation(
                        level, bounds, context.tick(), context.gameTime());
        return VegetationDiagnostics.metadata(snapshot);
    }

    @Override
    public JsonObject write(Path run, JsonObject captured) throws Exception {
        require(
                snapshot != null && VegetationDiagnostics.metadata(snapshot).equals(captured),
                "Vegetation snapshot metadata differs before encoding");
        JsonObject written = VegetationDiagnostics.write(snapshot, run);
        snapshot = null;
        return written;
    }

    private static void requireLong(JsonObject record, String key, long expected) {
        require(
                record != null
                        && record.has(key)
                        && record.get(key).getAsBigDecimal().longValueExact() == expected,
                "Vegetation preflight differs: " + key);
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
