package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTimeoutPreemptively;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.AccessDeniedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.Duration;
import java.util.List;

class CaptureProtocolTest {
    @TempDir Path temporary;
    private final RegionBounds bounds =
            new RegionBounds(-128, -128, 128, 128, 2, 8, 0, 0, "block-bounds");

    @Test
    void acceptanceIsDistinctFromCompletionAndDoesNotReplaceParentEvidence() throws Exception {
        Path run = Files.createDirectory(temporary.resolve("run"));
        Path manifest =
                Files.writeString(run.resolve("manifest.json"), "immutable parent manifest");
        Path image = Files.writeString(run.resolve("parent-image.png"), "immutable parent image");
        CaptureProtocol protocol = protocol(run);
        protocol.state("ready", null);
        Path input = submit(run, "inspect-water", request("inspect-water", "water-close"));

        assertEquals(input, protocol.nextRequest().orElseThrow());
        CaptureProtocol.Request accepted = protocol.accept(input);
        JsonObject pending = read(accepted.directory().resolve("receipt.json"));
        assertEquals("incomplete", pending.get("status").getAsString());
        assertEquals("accepted", pending.get("reasonCode").getAsString());
        assertFalse(pending.get("terminal").getAsBoolean());
        assertTrue(
                protocol.nextRequest().isEmpty(),
                "An accepted observation cannot race the active camera");
        assertEquals(accepted.directory().resolve("water-close.png"), accepted.imagePath());

        JsonObject observed = new JsonObject();
        observed.addProperty("status", "passed");
        observed.addProperty("reasonCode", "capture-complete");
        observed.addProperty("parentRunId", "caller-must-not-replace-identity");
        observed.addProperty("imageSha256", "decoded-image-hash");
        JsonObject completed = protocol.complete(accepted, observed);
        assertTrue(completed.get("terminal").getAsBoolean());
        assertEquals("passed", completed.get("status").getAsString());
        assertEquals("parent-run", completed.get("parentRunId").getAsString());
        assertEquals(pending.get("acceptedAt"), completed.get("acceptedAt"));
        assertThrows(
                IOException.class,
                () -> protocol.complete(accepted, observed),
                "A terminal receipt is immutable");
        assertThrows(CaptureProtocol.ProtocolException.class, () -> protocol.accept(input));
        assertEquals("immutable parent manifest", Files.readString(manifest));
        assertEquals("immutable parent image", Files.readString(image));
        try (var files = Files.walk(run)) {
            assertTrue(files.noneMatch(p -> p.getFileName().toString().endsWith(".partial")));
        }
    }

    @Test
    void stoppedSessionRejectsNewRequestWithDurableUnsupportedReceipt() throws Exception {
        Path run = Files.createDirectory(temporary.resolve("run"));
        CaptureProtocol protocol = protocol(run);
        protocol.state("stopped", null);
        Path input = submit(run, "after-stop", request("after-stop", "stopped-capture"));
        CaptureProtocol.ProtocolException error =
                assertThrows(CaptureProtocol.ProtocolException.class, () -> protocol.accept(input));
        assertEquals("session-stopped", error.reasonCode());
        JsonObject rejected =
                protocol.reject(input, "unsupported", error.reasonCode(), error.getMessage());
        assertEquals("unsupported", rejected.get("status").getAsString());
        assertTrue(rejected.get("terminal").getAsBoolean());
        assertEquals("after-stop", rejected.get("captureSessionId").getAsString());
        assertTrue(protocol.nextRequest().isEmpty());
        assertFalse(Files.exists(input.getParent().resolve("stopped-capture.png")));
        assertThrows(
                IOException.class,
                () -> protocol.reject(input, "failed", "other", "overwrite prohibited"));
    }

    @Test
    void wrongParentAndStaleTestCannotObserveTheNewWorld() throws Exception {
        Path run = Files.createDirectory(temporary.resolve("run"));
        CaptureProtocol protocol = protocol(run);
        protocol.state("ready", null);
        for (String field : List.of("parentRunId", "activeTestId")) {
            JsonObject json =
                    request("wrong-" + field.toLowerCase(), "capture-" + field.toLowerCase());
            json.addProperty(field, "earlier-world");
            Path input = submit(run, json.get("requestId").getAsString(), json);
            var error =
                    assertThrows(
                            CaptureProtocol.ProtocolException.class, () -> protocol.accept(input));
            assertEquals(
                    field.equals("parentRunId") ? "stale-parent" : "stale-test",
                    error.reasonCode());
            protocol.reject(input, "unsupported", error.reasonCode(), error.getMessage());
            assertFalse(
                    Files.exists(
                            input.getParent()
                                    .resolve(json.get("captureId").getAsString() + ".png")));
        }
    }

    @Test
    void finitePoseAndIntegerResolutionRejectSilentNumberCoercion() throws Exception {
        for (String field : List.of("x", "y", "z")) {
            JsonObject json = request("pose-test", "pose");
            json.getAsJsonObject("position").addProperty(field, Double.NaN);
            assertCode("invalid-pose", json);
        }
        for (String field : List.of("yaw", "pitch")) {
            JsonObject json = request("pose-test", "pose");
            json.addProperty(field, Double.POSITIVE_INFINITY);
            assertCode("invalid-pose", json);
        }
        JsonObject json = request("pose-test", "pose");
        json.addProperty("width", 1600.5);
        assertCode("malformed-request", json);
        json.addProperty("width", 1600);
        json.addProperty("height", 2161);
        assertCode("unsupported-resolution", json);
        json.addProperty("height", 900);
        json.addProperty("pitch", 91);
        assertCode("invalid-pose", json);
        json.addProperty("pitch", 65);
        json.getAsJsonObject("position").addProperty("y", 1345);
        assertCode("invalid-pose", json);
    }

    @Test
    void negativeCoordinatesUseContainingChunkAndRejectFootprintPastHalo() throws Exception {
        JsonObject json = request("pose-test", "pose");
        // Halo min=-160, camera chunk -6 with radius4 includes chunk -10: still entirely inside.
        json.getAsJsonObject("position").addProperty("x", -96);
        CaptureProtocol.Request accepted = validate(json);
        assertEquals(-96, accepted.x());
        json.getAsJsonObject("position").addProperty("x", -96.01);
        assertCode("footprint-outside-generated-region", json);
        json.getAsJsonObject("position").addProperty("x", 95.99);
        validate(json);
        json.getAsJsonObject("position").addProperty("x", 96);
        assertCode("footprint-outside-generated-region", json);
        json.getAsJsonObject("position").addProperty("x", 0);
        json.addProperty("footprintRadiusChunks", 5);
        assertCode("unbounded-footprint", json);
        json.addProperty("footprintRadiusChunks", 0);
        assertCode("unbounded-footprint", json);
    }

    @Test
    void rejectsDimensionPathInjectionAndMismatchedRequestDirectory() throws Exception {
        JsonObject json = request("pose-test", "pose");
        json.addProperty("dimension", "minecraft:the_nether");
        assertCode("unsupported-dimension", json);
        json.addProperty("dimension", "minecraft:overworld");
        for (String unsafe :
                List.of(
                        "../player-save",
                        "C:\\save",
                        "safe/file",
                        "",
                        "Uppercase",
                        "con",
                        "nul",
                        "com1")) {
            json.addProperty("captureId", unsafe);
            assertCode("invalid-id", json);
        }
        json.addProperty("captureId", "pose");
        json.addProperty("requestId", "different-session");
        assertCode("request-id-mismatch", json);
    }

    @Test
    void duplicateCaptureIdsAndExistingImagesPreserveFirstEvidence() throws Exception {
        Path run = Files.createDirectory(temporary.resolve("run"));
        CaptureProtocol protocol = protocol(run);
        protocol.state("ready", null);
        CaptureProtocol.Request first =
                protocol.accept(submit(run, "first-view", request("first-view", "water")));
        Files.writeString(first.imagePath(), "first immutable image");
        Path second = submit(run, "second-view", request("second-view", "water"));
        assertEquals(
                "duplicate-capture-id",
                assertThrows(CaptureProtocol.ProtocolException.class, () -> protocol.accept(second))
                        .reasonCode());
        assertEquals("first immutable image", Files.readString(first.imagePath()));
        Path third = submit(run, "third-view", request("third-view", "already-present"));
        Path existing =
                Files.writeString(
                        third.getParent().resolve("already-present.png"), "do not overwrite");
        assertEquals(
                "output-conflict",
                assertThrows(CaptureProtocol.ProtocolException.class, () -> protocol.accept(third))
                        .reasonCode());
        assertEquals("do not overwrite", Files.readString(existing));
    }

    @Test
    void stateAdvertisesBoundsOwnerAndHeartbeatWithoutTouchingEarlierRun() throws Exception {
        Path run = Files.createDirectory(temporary.resolve("run"));
        Path earlier =
                Files.writeString(temporary.resolve("previous-run.json"), "earlier evidence");
        CaptureProtocol protocol = protocol(run);
        JsonObject ticks = new JsonObject();
        ticks.addProperty("serverTick", 120);
        protocol.state("ready", ticks);
        JsonObject ready = read(run.resolve("review-session.json"));
        assertEquals("ready", ready.get("state").getAsString());
        assertEquals(ProcessHandle.current().pid(), ready.get("processId").getAsLong());
        assertEquals(-160, ready.getAsJsonObject("generatedBounds").get("minX").getAsInt());
        assertEquals(4, ready.get("defaultFootprintRadiusChunks").getAsInt());
        assertEquals(120, ready.get("serverTick").getAsInt());
        assertTrue(ready.has("heartbeatAt"));
        assertTrue(ready.has("processStartInstant"));
        protocol.state("finishing", null);
        protocol.state("stopped", null);
        assertEquals(
                "stopped", read(run.resolve("review-session.json")).get("state").getAsString());
        assertEquals("earlier evidence", Files.readString(earlier));
    }

    @Test
    void malformedAndOversizedRequestsLeaveExplicitRejections() throws Exception {
        Path run = Files.createDirectory(temporary.resolve("run"));
        CaptureProtocol protocol = protocol(run);
        protocol.state("ready", null);
        for (String name : List.of("malformed", "oversized")) {
            Path directory = Files.createDirectories(run.resolve("capture-sessions").resolve(name));
            Path file =
                    Files.writeString(
                            directory.resolve("request.json"),
                            name.equals("malformed") ? "[invalid]" : "x".repeat(32769));
            var error =
                    assertThrows(
                            CaptureProtocol.ProtocolException.class, () -> protocol.accept(file));
            assertEquals(
                    name.equals("malformed") ? "malformed-request" : "oversized-request",
                    error.reasonCode());
            JsonObject rejection =
                    protocol.reject(file, "failed", error.reasonCode(), error.getMessage());
            assertTrue(rejection.get("terminal").getAsBoolean());
            assertTrue(rejection.get("requested").isJsonNull());
        }
    }

    @Test
    void requestPathsCannotWriteReceiptsOutsideTheirOwnedSession() throws Exception {
        Path run = Files.createDirectory(temporary.resolve("run"));
        CaptureProtocol protocol = protocol(run);
        protocol.state("ready", null);
        Path player = Files.createDirectories(temporary.resolve("player-world"));
        Path save = Files.writeString(player.resolve("level.dat"), "player save");
        Path outside = Files.writeString(player.resolve("request.json"), "{}");
        assertThrows(IOException.class, () -> protocol.accept(outside));
        assertThrows(
                IOException.class,
                () -> protocol.reject(outside, "failed", "outside", "must not write"));
        assertFalse(Files.exists(player.resolve("receipt.json")));
        assertEquals("player save", Files.readString(save));
    }

    @Test
    void failureProbesRequireExplicitTestJvmOptIn() {
        JsonObject request = request("pose-test", "view");
        request.addProperty("testFailure", "missing-chunk");
        assertCode("failure-probe-disabled", request);
    }

    @Test
    void sessionCorrelationAndPresentationCannotSilentlyChange() {
        JsonObject request = request("pose-test", "view");
        request.addProperty("captureSessionId", "other-session");
        assertCode("session-id-mismatch", request);
        request.remove("captureSessionId");
        request.add("presentation", JsonParser.parseString("{nightVision:'true'}"));
        assertCode("unsupported-presentation", request);
        request.add("presentation", JsonParser.parseString("{nightVision:true,drainWater:true}"));
        assertCode("unsupported-presentation", request);
    }

    @Test
    void declaredExpansionMatchesNegativeCameraFootprintExactly() throws Exception {
        JsonObject json = request("pose-test", "expanded-view");
        json.getAsJsonObject("position").addProperty("x", -96.01);
        assertCode("footprint-outside-generated-region", json);
        JsonObject declaration =
                JsonParser.parseString("{minX:-176,minZ:-64,maxXExclusive:-32,maxZExclusive:80}")
                        .getAsJsonObject();
        json.add("expansion", declaration);
        var accepted = validate(json);
        assertEquals(-96.01, accepted.x());
        assertEquals(
                declaration,
                CaptureProtocol.footprintBounds(
                        accepted.x(), accepted.z(), accepted.radiusChunks()));
        declaration.addProperty("minX", -175);
        assertCode("expansion-footprint-mismatch", json);
        declaration.addProperty("minX", -176);
        declaration.addProperty("extraChunks", 1);
        assertCode("invalid-expansion", json);
        declaration.remove("extraChunks");
        declaration.addProperty("maxXExclusive", -31.5);
        assertCode("malformed-request", json);
    }

    @Test
    void declaredExpansionCannotAccumulateBeyondOriginalHaloLimit() throws Exception {
        JsonObject json = request("pose-test", "expanded-view");
        for (double edge : new double[] {-224, 208}) {
            json.getAsJsonObject("position").addProperty("x", edge);
            json.add("expansion", CaptureProtocol.footprintBounds(edge, 0, 4));
            validate(json); // Exactly eight additional chunks beyond the original halo's side.
        }
        for (double outside : new double[] {-224.01, 224}) {
            json.getAsJsonObject("position").addProperty("x", outside);
            json.add("expansion", CaptureProtocol.footprintBounds(outside, 0, 4));
            assertCode("expansion-outside-limit", json);
        }
        json.getAsJsonObject("position").addProperty("x", -2147483648.0);
        json.remove("expansion");
        assertCode("unbounded-footprint", json);
        assertEquals(
                "unbounded-footprint",
                assertThrows(
                                CaptureProtocol.ProtocolException.class,
                                () -> CaptureProtocol.footprintBounds(Double.MAX_VALUE, 0, 4))
                        .reasonCode());
    }

    @Test
    void declarationCannotHideAnArbitraryRectangleOrMissingBounds() {
        JsonObject json = request("pose-test", "expanded-view");
        json.add(
                "expansion",
                JsonParser.parseString("{minX:-64,minZ:-64,maxXExclusive:96,maxZExclusive:80}"));
        assertCode("expansion-footprint-mismatch", json);
        json.add("expansion", JsonParser.parseString("{minX:-64,minZ:-64,maxXExclusive:80}"));
        assertCode("invalid-expansion", json);
        json.addProperty("expansion", true);
        assertCode("invalid-expansion", json);
    }

    @Test
    void transientWindowsSharingDenialRetriesAtomicReplacementWithoutExposingPartialJson()
            throws Exception {
        Path destination = temporary.resolve("review-session.json");
        Files.writeString(destination, "{\"state\":\"ready\"}");
        JsonObject next = JsonParser.parseString("{state:'busy'}").getAsJsonObject();
        int[] attempts = {0};
        CaptureProtocol.writeAtomic(
                destination,
                next,
                (source, target) -> {
                    attempts[0]++;
                    assertEquals(
                            "ready",
                            read(target).get("state").getAsString(),
                            "Previous complete record stays visible throughout failed move attempts");
                    if (attempts[0] < 3) {
                        throw new AccessDeniedException(
                                source.toString(),
                                target.toString(),
                                "Windows reader sharing violation");
                    }
                    Files.move(
                            source,
                            target,
                            StandardCopyOption.ATOMIC_MOVE,
                            StandardCopyOption.REPLACE_EXISTING);
                },
                500);
        assertEquals(3, attempts[0]);
        assertEquals("busy", read(destination).get("state").getAsString());
        try (var entries = Files.list(temporary)) {
            assertTrue(entries.noneMatch(p -> p.toString().endsWith(".partial")));
        }
    }

    @Test
    void permanentDenialHasBoundedRetryAndUnrelatedIoFailureIsNotRetried() throws Exception {
        Path destination = temporary.resolve("review-session.json");
        Files.writeString(destination, "{\"state\":\"ready\"}");
        int[] attempts = {0};
        assertTimeoutPreemptively(
                Duration.ofSeconds(2),
                () ->
                        assertThrows(
                                AccessDeniedException.class,
                                () ->
                                        CaptureProtocol.writeAtomic(
                                                destination,
                                                new JsonObject(),
                                                (source, target) -> {
                                                    attempts[0]++;
                                                    throw new AccessDeniedException(
                                                            target.toString());
                                                },
                                                40)));
        assertTrue(attempts[0] > 1);
        assertEquals("ready", read(destination).get("state").getAsString());
        attempts[0] = 0;
        assertThrows(
                IOException.class,
                () ->
                        CaptureProtocol.writeAtomic(
                                destination,
                                new JsonObject(),
                                (source, target) -> {
                                    attempts[0]++;
                                    throw new IOException("Generic disk failure");
                                },
                                500));
        assertEquals(1, attempts[0]);
        assertEquals("ready", read(destination).get("state").getAsString());
        try (var entries = Files.list(temporary)) {
            assertTrue(entries.noneMatch(p -> p.toString().endsWith(".partial")));
        }
    }

    private CaptureProtocol protocol(Path run) throws IOException {
        return new CaptureProtocol(run, "parent-run", "active-test", bounds, -64, 320);
    }

    private static Path submit(Path run, String id, JsonObject request) throws IOException {
        Path directory = Files.createDirectory(run.resolve("capture-sessions").resolve(id));
        Path path = directory.resolve("request.json");
        CaptureProtocol.writeAtomic(path, request);
        return path;
    }

    private static JsonObject request(String id, String captureId) {
        JsonObject json =
                JsonParser.parseString(
                                "{schemaVersion:1,parentRunId:'parent-run',activeTestId:'active-test',dimension:'minecraft:overworld',position:{x:0,y:180,z:0},yaw:180,pitch:65,width:1600,height:900,reason:'Inspect measured water boundary at map center'}")
                        .getAsJsonObject();
        json.addProperty("requestId", id);
        json.addProperty("captureId", captureId);
        return json;
    }

    private CaptureProtocol.Request validate(JsonObject json)
            throws CaptureProtocol.ProtocolException {
        return CaptureProtocol.validate(
                json,
                temporary.resolve("pose-test"),
                "parent-run",
                "active-test",
                bounds,
                -64,
                320);
    }

    private void assertCode(String code, JsonObject json) {
        assertEquals(
                code,
                assertThrows(CaptureProtocol.ProtocolException.class, () -> validate(json))
                        .reasonCode());
    }

    private static JsonObject read(Path path) throws IOException {
        return JsonParser.parseString(Files.readString(path)).getAsJsonObject();
    }
}
