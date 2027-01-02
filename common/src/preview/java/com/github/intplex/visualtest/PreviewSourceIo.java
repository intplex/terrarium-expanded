package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

import java.util.Map;
import java.util.TreeMap;

/**
 * Operation counters combine completed source scopes without treating overlapping waits as wall
 * time.
 */
final class PreviewSourceIo {
    private final Map<String, Totals> operations = new TreeMap<>();

    void add(JsonObject inventory) {
        JsonObject timings = inventory.getAsJsonObject("ioTimings");
        if (timings == null) {
            return;
        }
        timings.getAsJsonObject("operations")
                .entrySet()
                .forEach(entry -> {
                    JsonObject value = entry.getValue().getAsJsonObject();
                    Totals totals =
                            operations.computeIfAbsent(entry.getKey(), ignored -> new Totals());
                    totals.calls += value.get("calls").getAsLong();
                    totals.failures += value.get("failures").getAsLong();
                    totals.bytes += value.get("bytes").getAsLong();
                    totals.seconds += value.get("totalSeconds").getAsDouble();
                });
    }

    JsonObject snapshot() {
        JsonObject result = new JsonObject(), values = new JsonObject();
        operations.forEach((name, totals) -> {
            JsonObject value = new JsonObject();
            value.addProperty("calls", totals.calls);
            value.addProperty("failures", totals.failures);
            value.addProperty("bytes", totals.bytes);
            value.addProperty("totalSeconds", totals.seconds);
            values.add(name, value);
        });
        result.add("operations", values);
        result.addProperty(
                "policy",
                "Accumulated source-operation durations across recorded scopes and threads; nested download/HTTP/retry/decode/write work and consumer waits overlap, so these totals must not be added or interpreted as coordinator wall time.");
        return result;
    }

    private static final class Totals {
        long calls, failures, bytes;
        double seconds;
    }
}
