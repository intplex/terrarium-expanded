package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.math.RoundingMode;

/** Coordinate-stable Bernoulli selection, independent of tiles, threads and presentation zoom. */
final class PreviewSelection {
    static final String POLICY = "world-coordinate-chunk-bernoulli-v1";
    private static final PreviewSelection ALL = new PreviewSelection(100, 0, false, 0);
    private static final BigDecimal UNSIGNED_RANGE = new BigDecimal(BigInteger.ONE.shiftLeft(64));
    private final double percent;
    private final long seed;
    private final boolean seedProvided;
    private final long threshold;

    private PreviewSelection(double percent, long seed, boolean seedProvided, long threshold) {
        this.percent = percent;
        this.seed = seed;
        this.seedProvided = seedProvided;
        this.threshold = threshold;
    }

    static PreviewSelection all() {
        return ALL;
    }

    static PreviewSelection fromRequest(JsonObject request) {
        double percent = percentage(request, 100);
        boolean provided = request.has("samplingSeed");
        long seed = provided ? seed(request) : 0;
        if (percent < 100 && !provided) {
            throw new IllegalArgumentException("samplePercent below 100 requires samplingSeed");
        }
        long threshold =
                percent == 100
                        ? 0
                        : BigDecimal.valueOf(percent)
                                .multiply(UNSIGNED_RANGE)
                                .divide(BigDecimal.valueOf(100), 0, RoundingMode.FLOOR)
                                .toBigIntegerExact()
                                .longValue();
        return percent == 100 && !provided
                ? ALL
                : new PreviewSelection(percent, seed, provided, threshold);
    }

    static PreviewSelection fromTaskRequest(JsonObject request, PreviewSelection batch) {
        double percent = percentage(request, batch.percent);
        boolean provided = request.has("samplingSeed") || batch.seedProvided;
        long seed = request.has("samplingSeed") ? seed(request) : batch.seed;
        if (Double.compare(percent, batch.percent) != 0
                || provided != batch.seedProvided
                || seed != batch.seed) {
            throw new IllegalArgumentException("Regional task selection differs from its batch");
        }
        return batch;
    }

    boolean full() {
        return percent == 100;
    }

    boolean emptyThreshold() {
        return !full() && threshold == 0;
    }

    double percent() {
        return percent;
    }

    void requireSpacing(int spacing) {
        if (!full() && spacing != 1) {
            throw new IllegalArgumentException("Sampled block selection requires blocksPerPixel=1");
        }
    }

    boolean selected(int blockX, int blockZ) {
        if (full()) {
            return true;
        }
        long chunk =
                (long) Math.floorDiv(blockX, 16) << 32 | Math.floorDiv(blockZ, 16) & 0xffffffffL;
        long chunkSeed = mix(seed ^ mix(chunk + 0x9e3779b97f4a7c15L));
        int column = Math.floorMod(blockZ, 16) * 16 + Math.floorMod(blockX, 16);
        long value = mix(chunkSeed + 0x9e3779b97f4a7c15L * (column + 1L));
        return Long.compareUnsigned(value, threshold) < 0;
    }

    JsonObject toJson() {
        JsonObject result = new JsonObject();
        result.addProperty("policy", POLICY);
        result.addProperty("samplePercent", percent);
        if (seedProvided) {
            result.addProperty("samplingSeed", Long.toString(seed));
        }
        result.addProperty(
                "scope",
                "Deterministic independent column trials from world chunk/column coordinates and seed; not an exact quota. Unselected native positions retain columnValid=0 and zero payloads. Presentation zoom does not reroll selection.");
        return result;
    }

    private static double percentage(JsonObject request, double fallback) {
        if (!request.has("samplePercent")) {
            return fallback;
        }
        var value = request.get("samplePercent");
        if (!value.isJsonPrimitive() || !value.getAsJsonPrimitive().isNumber()) {
            throw new IllegalArgumentException("samplePercent must be numeric");
        }
        double percent = value.getAsDouble();
        if (!Double.isFinite(percent) || percent <= 0 || percent > 100) {
            throw new IllegalArgumentException(
                    "samplePercent must be greater than 0 and at most 100");
        }
        return percent;
    }

    private static long seed(JsonObject request) {
        var value = request.get("samplingSeed");
        try {
            if (!value.isJsonPrimitive()
                    || !value.getAsJsonPrimitive().isString()
                    || !value.getAsString().matches("-?[0-9]+")) {
                throw new IllegalArgumentException(
                        "samplingSeed must be a signed 64-bit decimal string");
            }
            return Long.parseLong(value.getAsString());
        } catch (RuntimeException invalid) {
            throw new IllegalArgumentException(
                    "samplingSeed must be a signed 64-bit decimal string", invalid);
        }
    }

    private static long mix(long value) {
        value = (value ^ value >>> 30) * 0xbf58476d1ce4e5b9L;
        value = (value ^ value >>> 27) * 0x94d049bb133111ebL;
        return value ^ value >>> 31;
    }
}
