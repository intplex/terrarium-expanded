package com.github.intplex.visualtest;

import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Optional;
import java.util.Set;

/** Run-owned, single-consumer file protocol. Minecraft actions remain in the official GameTest. */
final class CaptureProtocol {
    static final int DEFAULT_RADIUS_CHUNKS = 4;
    static final int MAX_EXPANSION_CHUNKS = 8;
    private static final long MAX_REQUEST_BYTES = 32 * 1024;
    private static final Set<String> STATES =
            Set.of("starting", "ready", "busy", "finishing", "stopped", "failed");
    private static final Set<String> RESULTS =
            Set.of("passed", "failed", "incomplete", "unsupported");
    private final Path run;
    private final Path sessions;
    private final String parentRunId;
    private final String activeTestId;
    private final RegionBounds bounds;
    private final int minY;
    private final int maxYExclusive;
    private final Set<Path> handled = new HashSet<>();
    private final Set<String> captureIds = new HashSet<>();
    private String currentState = "starting";
    private JsonObject stateDetails = new JsonObject();

    record Request(
            JsonObject json,
            Path directory,
            String requestId,
            String captureId,
            String dimension,
            double x,
            double y,
            double z,
            float yaw,
            float pitch,
            int width,
            int height,
            int radiusChunks) {
        Path imagePath() {
            return directory.resolve(captureId + ".png");
        }
    }

    static final class ProtocolException extends Exception {
        private final String reasonCode;

        ProtocolException(String reasonCode, String message) {
            super(message);
            this.reasonCode = reasonCode;
        }

        String reasonCode() {
            return reasonCode;
        }
    }

    CaptureProtocol(
            Path run,
            String parentRunId,
            String activeTestId,
            RegionBounds bounds,
            int minY,
            int maxYExclusive)
            throws IOException {
        this.run = run.toRealPath();
        this.parentRunId = parentRunId;
        this.activeTestId = activeTestId;
        this.bounds = bounds;
        this.minY = minY;
        this.maxYExclusive = maxYExclusive;
        if (minY >= maxYExclusive) {
            throw new IllegalArgumentException("Empty dimension build range");
        }
        sessions = this.run.resolve("capture-sessions");
        Files.createDirectories(sessions);
        requireOwnedDirectory(sessions);
    }

    /**
     * Atomic heartbeat/state publication; extra fields can record actual test ticks and shutdown
     * evidence.
     */
    void state(String state, JsonObject details) throws IOException {
        if (!STATES.contains(state)) {
            throw new IllegalArgumentException("Unknown review state: " + state);
        }
        currentState = state;
        if (details != null) {
            stateDetails = details.deepCopy();
        }
        JsonObject record = stateDetails.deepCopy();
        record.addProperty("schemaVersion", 1);
        record.addProperty("parentRunId", parentRunId);
        record.addProperty("activeTestId", activeTestId);
        record.addProperty("state", state);
        record.addProperty("heartbeatAt", Instant.now().toString());
        record.addProperty("atomicPublicationRetries", AtomicFiles.retryCount());
        record.addProperty("processId", ProcessHandle.current().pid());
        record.addProperty(
                "processStartInstant",
                ProcessHandle.current().info().startInstant().orElse(Instant.EPOCH).toString());
        record.add("generatedBounds", bounds.toJson().get("halo"));
        record.addProperty("minY", minY);
        record.addProperty("maxYExclusive", maxYExclusive);
        record.addProperty("defaultFootprintRadiusChunks", DEFAULT_RADIUS_CHUNKS);
        record.addProperty("minFootprintRadiusChunks", DEFAULT_RADIUS_CHUNKS);
        record.addProperty("maxFootprintRadiusChunks", DEFAULT_RADIUS_CHUNKS);
        JsonObject expansion = new JsonObject();
        expansion.addProperty("supported", true);
        expansion.addProperty("requiresDeclarationOutsideParent", true);
        expansion.addProperty("boundsMatchCameraFootprint", true);
        expansion.addProperty("alignmentBlocks", 16);
        expansion.addProperty("maxBeyondParentHaloChunks", MAX_EXPANSION_CHUNKS);
        expansion.addProperty("maxRequestedFullChunks", 81);
        expansion.addProperty("batchSize", 4);
        expansion.addProperty("generationDeadlineTicks", 6000);
        record.add("expansionPolicy", expansion);
        JsonObject resolution = new JsonObject();
        resolution.addProperty("minWidth", 320);
        resolution.addProperty("maxWidth", 3840);
        resolution.addProperty("minHeight", 240);
        resolution.addProperty("maxHeight", 2160);
        resolution.addProperty("maxPixels", 3840 * 2160);
        record.add("resolutionPolicy", resolution);
        writeAtomic(run.resolve("review-session.json"), record);
    }

    /**
     * At most one request is returned to the owning test, which completes it before calling again.
     */
    Optional<Path> nextRequest() throws IOException {
        requireOwnedDirectory(sessions);
        try (var entries = Files.list(sessions)) {
            for (Path directory :
                    entries.sorted(Comparator.comparing(p -> p.getFileName().toString()))
                            .toList()) {
                if (!validId(directory.getFileName().toString())
                        || !Files.isDirectory(directory, LinkOption.NOFOLLOW_LINKS)) {
                    continue;
                }
                requireOwnedDirectory(directory);
                Path request = directory.resolve("request.json");
                if (!handled.contains(request)
                        && Files.isRegularFile(request, LinkOption.NOFOLLOW_LINKS)
                        && !Files.exists(
                                directory.resolve("receipt.json"), LinkOption.NOFOLLOW_LINKS)) {
                    return Optional.of(request);
                }
            }
        }
        return Optional.empty();
    }

    Request accept(Path requestFile) throws IOException, ProtocolException {
        Path directory = requestDirectory(requestFile);
        Path file = directory.resolve("request.json");
        if (handled.contains(file)
                || Files.exists(directory.resolve("receipt.json"), LinkOption.NOFOLLOW_LINKS)) {
            throw problem(
                    "duplicate-request",
                    "A receipt already exists for this request; its original evidence is retained");
        }
        if (!List.of("ready", "busy").contains(currentState)) {
            throw problem(
                    "session-stopped",
                    "This test is not accepting observations (state=" + currentState + ")");
        }
        JsonObject json = readRequest(file);
        Request request =
                validate(json, directory, parentRunId, activeTestId, bounds, minY, maxYExclusive);
        if (!captureIds.add(request.captureId())) {
            throw problem(
                    "duplicate-capture-id", "captureId was already accepted in this live test");
        }
        if (Files.exists(request.imagePath(), LinkOption.NOFOLLOW_LINKS)) {
            captureIds.remove(request.captureId());
            throw problem(
                    "output-conflict", "Capture output already exists; it will not be overwritten");
        }
        handled.add(file);
        JsonObject receipt = receipt(request);
        receipt.addProperty("status", "incomplete");
        receipt.addProperty("reasonCode", "accepted");
        receipt.addProperty("terminal", false);
        receipt.addProperty("acceptedAt", Instant.now().toString());
        writeAtomic(directory.resolve("receipt.json"), receipt);
        return request;
    }

    /**
     * Terminal details include actual pose/readiness/provenance, and a stage-3 result
     * status/reasonCode.
     */
    JsonObject complete(Request request, JsonObject terminalDetails) throws IOException {
        if (terminalDetails == null
                || !terminalDetails.has("status")
                || !RESULTS.contains(terminalDetails.get("status").getAsString())
                || !terminalDetails.has("reasonCode")) {
            throw new IllegalArgumentException(
                    "Terminal capture needs a stage-3 status and reasonCode");
        }
        requireOwnedDirectory(request.directory());
        JsonObject completed = receipt(request);
        Path receiptFile = request.directory().resolve("receipt.json");
        if (Files.isRegularFile(receiptFile)) {
            JsonObject accepted =
                    JsonParser.parseString(Files.readString(receiptFile)).getAsJsonObject();
            if (accepted.has("terminal") && accepted.get("terminal").getAsBoolean()) {
                throw new IOException("Refusing to replace a terminal receipt: " + receiptFile);
            }
            if (accepted.has("acceptedAt")) {
                completed.add("acceptedAt", accepted.get("acceptedAt"));
            }
        }
        terminalDetails.entrySet().forEach(e -> completed.add(e.getKey(), e.getValue().deepCopy()));
        // Correlation identities and requested data are authoritative even if a caller supplied
        // conflicting detail keys.
        receipt(request).entrySet().forEach(e -> completed.add(e.getKey(), e.getValue()));
        completed.addProperty("terminal", true);
        completed.addProperty("completedAt", Instant.now().toString());
        writeAtomic(receiptFile, completed);
        return completed;
    }

    /**
     * Rejected requests also receive a durable terminal receipt; never replace an earlier accepted
     * request.
     */
    JsonObject reject(Path requestFile, String status, String reasonCode, String message)
            throws IOException {
        if (!RESULTS.contains(status) || "passed".equals(status)) {
            throw new IllegalArgumentException("Invalid rejection status");
        }
        Path directory = requestDirectory(requestFile);
        handled.add(directory.resolve("request.json"));
        Path receiptFile = directory.resolve("receipt.json");
        if (Files.exists(receiptFile, LinkOption.NOFOLLOW_LINKS)) {
            throw new IOException("Refusing to overwrite an existing receipt: " + receiptFile);
        }
        JsonObject receipt = new JsonObject();
        receipt.addProperty("schemaVersion", 1);
        receipt.addProperty("parentRunId", parentRunId);
        receipt.addProperty("activeTestId", activeTestId);
        receipt.addProperty("captureSessionId", directory.getFileName().toString());
        receipt.addProperty("requestId", directory.getFileName().toString());
        try {
            JsonObject request = readRequest(directory.resolve("request.json"));
            receipt.add("requested", request);
            if (request.has("captureId") && request.get("captureId").isJsonPrimitive()) {
                receipt.add("captureId", request.get("captureId"));
            }
        } catch (Exception invalid) {
            receipt.add("requested", JsonNull.INSTANCE);
        }
        receipt.addProperty("status", status);
        receipt.addProperty("reasonCode", reasonCode);
        receipt.addProperty(
                "failureCategory",
                reasonCode.equals("session-stopped") ? "capture" : "configuration");
        receipt.addProperty("reason", message);
        receipt.addProperty("terminal", true);
        receipt.addProperty("completedAt", Instant.now().toString());
        writeAtomic(receiptFile, receipt);
        return receipt;
    }

    static Request validate(
            JsonObject json,
            Path directory,
            String parentRunId,
            String activeTestId,
            RegionBounds bounds,
            int minY,
            int maxYExclusive)
            throws ProtocolException {
        try {
            if (integer(json, "schemaVersion") != 1) {
                throw problem("unsupported-schema", "Expected capture request schemaVersion 1");
            }
            if (json.has("testFailure")) {
                if (!Boolean.getBoolean("terrarium.visualTest.failureProbes")) {
                    throw problem(
                            "failure-probe-disabled",
                            "Infrastructure failure probes require an explicitly selected test JVM");
                }
                if (!Set.of("missing-chunk", "disconnected-client", "image-write-failure")
                        .contains(string(json, "testFailure"))) {
                    throw problem("unknown-failure-probe", "Unknown infrastructure failure probe");
                }
            }
            String requestId = id(json, "requestId");
            if (json.has("captureSessionId")
                    && !string(json, "captureSessionId").equals(requestId)) {
                throw problem(
                        "session-id-mismatch",
                        "captureSessionId must match requestId and the owning directory");
            }
            if (json.has("presentation")) {
                if (!json.get("presentation").isJsonObject()) {
                    throw problem("unsupported-presentation", "presentation must be an object");
                }
                JsonObject presentation = json.getAsJsonObject("presentation");
                if (!Set.of("nightVision").containsAll(presentation.keySet())
                        || !presentation.has("nightVision")
                        || !presentation.get("nightVision").isJsonPrimitive()
                        || !presentation.getAsJsonPrimitive("nightVision").isBoolean()) {
                    throw problem(
                            "unsupported-presentation",
                            "The supported presentation option is boolean nightVision");
                }
            }
            if (!requestId.equals(directory.getFileName().toString())) {
                throw problem(
                        "request-id-mismatch",
                        "requestId must match its capture-session directory");
            }
            if (!string(json, "parentRunId").equals(parentRunId)) {
                throw problem("stale-parent", "parentRunId does not identify this run");
            }
            if (!string(json, "activeTestId").equals(activeTestId)) {
                throw problem("stale-test", "activeTestId does not identify this active test");
            }
            String captureId = id(json, "captureId");
            String dimension = string(json, "dimension");
            if (!dimension.equals("minecraft:overworld")) {
                throw problem(
                        "unsupported-dimension", "Only the measured Earth overworld is supported");
            }
            JsonObject position = json.getAsJsonObject("position");
            double x = finite(position, "x"), y = finite(position, "y"), z = finite(position, "z");
            double yaw = finite(json, "yaw"), pitch = finite(json, "pitch");
            if (Math.abs(yaw) > 360 || pitch < -90 || pitch > 90) {
                throw problem("invalid-pose", "yaw must be in [-360,360] and pitch in [-90,90]");
            }
            if (y < (long) minY - 64 || y > (long) maxYExclusive + 1024) {
                throw problem(
                        "invalid-pose",
                        "Camera Y exceeds the declared dimension/presentation allowance");
            }
            int width = integer(json, "width"), height = integer(json, "height");
            if (width < 320
                    || width > 3840
                    || height < 240
                    || height > 2160
                    || (long) width * height > 3840L * 2160) {
                throw problem(
                        "unsupported-resolution",
                        "Framebuffer dimensions must be 320..3840 by 240..2160, at most 8,294,400 pixels");
            }
            int radius =
                    json.has("footprintRadiusChunks")
                            ? integer(json, "footprintRadiusChunks")
                            : DEFAULT_RADIUS_CHUNKS;
            if (radius != DEFAULT_RADIUS_CHUNKS) {
                throw problem(
                        "unbounded-footprint",
                        "footprintRadiusChunks must be 4 to cover the actual client/server render distance");
            }
            validateExpansion(json, x, z, radius, bounds);
            String reason = string(json, "reason");
            if (reason.isBlank() || reason.length() > 4096) {
                throw problem(
                        "invalid-reason",
                        "A nonblank reason of at most 4096 characters must link the observation to review evidence");
            }
            return new Request(
                    json.deepCopy(),
                    directory,
                    requestId,
                    captureId,
                    dimension,
                    x,
                    y,
                    z,
                    (float) yaw,
                    (float) pitch,
                    width,
                    height,
                    radius);
        } catch (ProtocolException expected) {
            throw expected;
        } catch (RuntimeException malformed) {
            throw problem(
                    "malformed-request",
                    "Capture fields have missing or invalid types: " + malformed.getMessage());
        }
    }

    /**
     * The expansion declaration is exactly the bounded 9x9 camera footprint, never an arbitrary
     * work rectangle.
     */
    static void validateExpansion(
            JsonObject json, double x, double z, int radius, RegionBounds bounds)
            throws ProtocolException {
        JsonObject footprint = footprintBounds(x, z, radius);
        JsonObject parent = bounds.toJson().getAsJsonObject("halo");
        boolean inside =
                footprint.get("minX").getAsInt() >= parent.get("minX").getAsInt()
                        && footprint.get("minZ").getAsInt() >= parent.get("minZ").getAsInt()
                        && footprint.get("maxXExclusive").getAsInt()
                                <= parent.get("maxXExclusive").getAsInt()
                        && footprint.get("maxZExclusive").getAsInt()
                                <= parent.get("maxZExclusive").getAsInt();
        if (!json.has("expansion")) {
            if (!inside) {
                throw problem(
                        "footprint-outside-generated-region",
                        "Camera footprint exceeds the parent halo; declare its exact bounded expansion or choose an existing-region view");
            }
            return;
        }
        if (!json.get("expansion").isJsonObject()) {
            throw problem(
                    "invalid-expansion", "expansion must contain half-open aligned block bounds");
        }
        JsonObject declared = json.getAsJsonObject("expansion");
        if (!declared.keySet().equals(Set.of("minX", "minZ", "maxXExclusive", "maxZExclusive"))) {
            throw problem(
                    "invalid-expansion",
                    "expansion must contain exactly minX, minZ, maxXExclusive and maxZExclusive");
        }
        for (String key : footprint.keySet()) {
            if (integer(declared, key) != footprint.get(key).getAsInt()) {
                throw problem(
                        "expansion-footprint-mismatch",
                        "Declared half-open aligned bounds must exactly match the camera's 9x9 chunk footprint");
            }
        }
        long margin = MAX_EXPANSION_CHUNKS * 16L;
        if (footprint.get("minX").getAsLong() < parent.get("minX").getAsLong() - margin
                || footprint.get("minZ").getAsLong() < parent.get("minZ").getAsLong() - margin
                || footprint.get("maxXExclusive").getAsLong()
                        > parent.get("maxXExclusive").getAsLong() + margin
                || footprint.get("maxZExclusive").getAsLong()
                        > parent.get("maxZExclusive").getAsLong() + margin) {
            throw problem(
                    "expansion-outside-limit",
                    "Expansion may extend at most eight chunks beyond each side of the original parent halo");
        }
    }

    static JsonObject footprintBounds(double x, double z, int radius) throws ProtocolException {
        if (!Double.isFinite(x) || !Double.isFinite(z) || radius != DEFAULT_RADIUS_CHUNKS) {
            throw problem(
                    "unbounded-footprint",
                    "Camera footprint requires finite coordinates and radius four");
        }
        try {
            long cx = (long) Math.floor(x / 16), cz = (long) Math.floor(z / 16);
            JsonObject result = new JsonObject();
            result.addProperty(
                    "minX",
                    Math.toIntExact(Math.multiplyExact(Math.subtractExact(cx, radius), 16L)));
            result.addProperty(
                    "minZ",
                    Math.toIntExact(Math.multiplyExact(Math.subtractExact(cz, radius), 16L)));
            result.addProperty(
                    "maxXExclusive",
                    Math.toIntExact(Math.multiplyExact(Math.addExact(cx, radius + 1L), 16L)));
            result.addProperty(
                    "maxZExclusive",
                    Math.toIntExact(Math.multiplyExact(Math.addExact(cz, radius + 1L), 16L)));
            return result;
        } catch (ArithmeticException overflow) {
            throw problem(
                    "unbounded-footprint",
                    "Camera footprint block coordinates exceed the signed integer range");
        }
    }

    private JsonObject receipt(Request request) {
        JsonObject record = new JsonObject();
        record.addProperty("schemaVersion", 1);
        record.addProperty("requestId", request.requestId());
        record.addProperty("parentRunId", parentRunId);
        record.addProperty("activeTestId", activeTestId);
        record.addProperty("captureSessionId", request.requestId());
        record.addProperty("captureId", request.captureId());
        record.add("requested", request.json().deepCopy());
        return record;
    }

    private Path requestDirectory(Path file) throws IOException {
        Path normalized = file.toAbsolutePath().normalize();
        Path directory = normalized.getParent();
        if (directory == null
                || !normalized.getFileName().toString().equals("request.json")
                || !sessions.equals(directory.getParent())
                || !validId(directory.getFileName().toString())) {
            throw new IOException("Request must be capture-sessions/<safe-requestId>/request.json");
        }
        requireOwnedDirectory(directory);
        if (Files.isSymbolicLink(normalized)) {
            throw new IOException("Request cannot be a symbolic link");
        }
        return directory;
    }

    private void requireOwnedDirectory(Path directory) throws IOException {
        Path normalized = directory.toAbsolutePath().normalize();
        if (!normalized.startsWith(run) || !normalized.toRealPath().equals(normalized)) {
            throw new IOException(
                    "Capture session path resolves outside the owned run: " + directory);
        }
    }

    private static JsonObject readRequest(Path file) throws IOException, ProtocolException {
        if (Files.size(file) > MAX_REQUEST_BYTES) {
            throw problem("oversized-request", "Capture request exceeds 32 KiB");
        }
        try {
            return JsonParser.parseString(Files.readString(file, StandardCharsets.UTF_8))
                    .getAsJsonObject();
        } catch (RuntimeException malformed) {
            throw problem("malformed-request", "Capture request is not a JSON object");
        }
    }

    static void writeAtomic(Path destination, JsonObject json) throws IOException {
        AtomicFiles.writeRecord(destination, json);
    }

    @FunctionalInterface
    interface AtomicMover {
        void move(Path source, Path destination) throws IOException;
    }

    /**
     * Blocking bounded filesystem retry: live GameTests call this exclusively through their
     * official-wait IO worker.
     */
    static void writeAtomic(Path destination, JsonObject json, AtomicMover mover, long retryMillis)
            throws IOException {
        AtomicFiles.writeRecord(destination, json, mover::move, retryMillis);
    }

    static void moveAtomic(Path source, Path destination) throws IOException {
        AtomicFiles.moveReplace(source, destination);
    }

    private static int integer(JsonObject json, String key) throws ProtocolException {
        JsonElement field = json.get(key);
        if (field == null || !field.isJsonPrimitive() || !field.getAsJsonPrimitive().isNumber()) {
            throw problem("malformed-request", key + " must be an integer");
        }
        try {
            return field.getAsBigDecimal().intValueExact();
        } catch (RuntimeException invalid) {
            throw problem("malformed-request", key + " must be an integer");
        }
    }

    private static String string(JsonObject json, String key) throws ProtocolException {
        JsonElement field = json.get(key);
        if (field == null || !field.isJsonPrimitive() || !field.getAsJsonPrimitive().isString()) {
            throw problem("malformed-request", key + " must be a string");
        }
        return field.getAsString();
    }

    private static String id(JsonObject json, String key) throws ProtocolException {
        String value = string(json, key);
        if (!validId(value)) {
            throw problem("invalid-id", key + " must match [a-z0-9][a-z0-9-]{0,79}");
        }
        return value;
    }

    static boolean validId(String value) {
        return value.matches("[a-z0-9][a-z0-9-]{0,79}")
                && !value.matches("con|prn|aux|nul|com[1-9]|lpt[1-9]");
    }

    private static double finite(JsonObject json, String key) throws ProtocolException {
        JsonElement field = json.get(key);
        if (field == null || !field.isJsonPrimitive() || !field.getAsJsonPrimitive().isNumber()) {
            throw problem("invalid-pose", key + " must be a finite number");
        }
        double value = field.getAsDouble();
        if (!Double.isFinite(value)) {
            throw problem("invalid-pose", key + " must be a finite number");
        }
        return value;
    }

    private static ProtocolException problem(String code, String message) {
        return new ProtocolException(code, message);
    }
}
