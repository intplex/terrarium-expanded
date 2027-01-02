package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

/** Execution tuning is separate from the immutable numeric model and source settings. */
record PreviewExecutionOptions(int workers, int sourceCacheMb, boolean keepSourceCache) {
    static PreviewExecutionOptions read(JsonObject request) {
        return withWorkers(
                request, integer(request, request.has("workers") ? "workers" : "ioWorkers", 1, 32));
    }

    static PreviewExecutionOptions readTask(JsonObject request, int batchWorkers) {
        return withWorkers(request, integer(request, "workers", batchWorkers, 32));
    }

    private static PreviewExecutionOptions withWorkers(JsonObject request, int workers) {
        return new PreviewExecutionOptions(
                workers,
                integer(request, "sourceCacheMb", 256, Integer.MAX_VALUE),
                bool(request, "keepSourceCache"));
    }

    long sourceCacheBytes() {
        return Math.multiplyExact((long) sourceCacheMb, 1024L * 1024);
    }

    JsonObject toJson() {
        JsonObject result = new JsonObject();
        result.addProperty("workers", workers);
        result.addProperty("sourceCacheMb", sourceCacheMb);
        result.addProperty("keepSourceCache", keepSourceCache);
        result.addProperty(
                "workerPolicy",
                "One bounded worker count controls snapshots and shared download I/O; retained runtime configuration bytes are unchanged.");
        return result;
    }

    private static int integer(JsonObject request, String key, int fallback, int maximum) {
        if (!request.has(key)) {
            return fallback;
        }
        var value = request.get(key);
        if (!value.isJsonPrimitive()
                || !value.getAsJsonPrimitive().isNumber()
                || !value.getAsString().matches("[0-9]+")) {
            throw new IllegalArgumentException(key + " must be an exact integer");
        }
        int parsed = PreviewPlanes.exactInt(request, key);
        if (parsed < 1 || parsed > maximum) {
            throw new IllegalArgumentException(key + " must be in 1.." + maximum);
        }
        return parsed;
    }

    private static boolean bool(JsonObject request, String key) {
        if (!request.has(key)) {
            return false;
        }
        var value = request.get(key);
        if (!value.isJsonPrimitive() || !value.getAsJsonPrimitive().isBoolean()) {
            throw new IllegalArgumentException(key + " must be a boolean");
        }
        return value.getAsBoolean();
    }
}
