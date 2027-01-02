package com.github.intplex.visualtest;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import net.fabricmc.fabric.api.client.gametest.v1.context.ClientGameTestContext;
import net.fabricmc.fabric.api.client.gametest.v1.context.TestDedicatedServerContext;
import net.fabricmc.fabric.api.client.gametest.v1.context.TestServerConnection;
import net.minecraft.server.level.TicketType;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.chunk.status.ChunkStatus;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;

import javax.imageio.ImageIO;

/** Same live world and official client context; no separate control service or save reopening. */
final class LiveReviewSession {
    private static final int DEADLINE = 6000;
    private final Path run;
    private final RegionBounds parentBounds;
    private final Set<ChunkPos> expansionTickets = new LinkedHashSet<>();
    private final JsonObject parent, parentLive, details = new JsonObject();
    private final String activeTestId = UUID.randomUUID().toString();
    private final CaptureProtocol protocol;
    private ClientGameTestContext ioContext;
    private String state = "starting", handledFinish;

    LiveReviewSession(
            Path run, RegionBounds bounds, JsonObject parent, ClientGameTestContext context)
            throws IOException {
        this.ioContext = context;
        this.run = run.toRealPath();
        this.parentBounds = bounds;
        this.parentLive = parent;
        this.parent = parent.deepCopy();
        var world = parent.getAsJsonObject("world");
        int min = world.get("dimension_min_y").getAsInt();
        protocol =
                new CaptureProtocol(
                        run,
                        parent.get("runId").getAsString(),
                        activeTestId,
                        bounds,
                        min,
                        Math.addExact(min, world.get("dimension_height").getAsInt()));
        details.add("scenarioId", parent.get("scenarioId"));
        details.addProperty("baselineManifestPath", "review-baseline/manifest.json");
        details.addProperty(
                "baselineManifestSha256",
                FoundationFiles.sha256(run.resolve("review-baseline/manifest.json")));
        details.addProperty(
                "policy",
                "Same active Earth test; spectator/presentation only; no block/fluid edits, save reopening or undeclared expansion");
        publish(() -> protocol.state(state, details));
    }

    /** Called by the owner after save, while the official server context is still available. */
    void releaseTickets(TestDedicatedServerContext server) {
        int released =
                server.computeOnServer(s -> {
                    int count = 0;
                    for (var iterator = expansionTickets.iterator(); iterator.hasNext(); ) {
                        s.overworld()
                                .getChunkSource()
                                .removeTicketWithRadius(TicketType.FORCED, iterator.next(), 0);
                        iterator.remove();
                        count++;
                    }
                    return count;
                });
        details.addProperty("expansionTicketsReleased", true);
        details.addProperty("releasedExpansionTicketCount", released);
        details.addProperty(
                "expansionTicketsReleasedTick",
                (int) server.computeOnServer(s -> s.getTickCount()));
    }

    void review(
            ClientGameTestContext context,
            TestDedicatedServerContext server,
            TestServerConnection connection,
            RegionCacheFiles.Session cache)
            throws Exception {
        ioContext = context;
        update("ready", server);
        index();
        int idle = 0;
        while (true) {
            requireConnected(context);
            if (finish(server)) {
                return;
            }
            var next = protocol.nextRequest();
            if (next.isEmpty()) {
                context.waitTick(); // Official wait advances game threads while the file loop is
                // idle.
                if (++idle % 20 == 0) {
                    update("ready", server);
                }
                continue;
            }
            CaptureProtocol.Request request;
            try {
                request = io(() -> protocol.accept(next.get()));
            } catch (CaptureProtocol.ProtocolException invalid) {
                String status =
                        Set.of(
                                                "session-stopped",
                                                "stale-parent",
                                                "stale-test",
                                                "unsupported-dimension",
                                                "unsupported-schema")
                                        .contains(invalid.reasonCode())
                                ? "unsupported"
                                : "failed";
                publish(() ->
                        protocol.reject(
                                next.get(), status, invalid.reasonCode(), invalid.getMessage()));
                index();
                context.waitTick();
                continue;
            }
            capture(context, server, connection, cache, request);
            requireConnected(context);
            update("ready", server);
            index();
        }
    }

    /** Owner calls after saving, releasing tickets and closing official contexts. */
    void closed(boolean success) throws IOException {
        state = success ? "stopped" : "failed";
        details.addProperty("closedAt", Instant.now().toString());
        details.addProperty("officialContextClosed", success);
        details.addProperty(
                "saveCompleted",
                parentLive.has("liveSaveCompleted")
                        && parentLive.get("liveSaveCompleted").getAsBoolean());
        if (parentLive.has("saveCompletedTick")) {
            details.add("saveCompletedTick", parentLive.get("saveCompletedTick"));
        }
        publish(() -> protocol.state(state, details));
        try (var entries = Files.list(run.resolve("capture-sessions"))) {
            for (Path dir : entries.toList()) {
                if (!CaptureProtocol.validId(dir.getFileName().toString())
                        || !Files.isDirectory(dir, LinkOption.NOFOLLOW_LINKS)
                        || !dir.toRealPath().equals(dir)) {
                    continue;
                }
                Path file = dir.resolve("receipt.json");
                if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) {
                    continue;
                }
                JsonObject receipt =
                        JsonParser.parseString(Files.readString(file)).getAsJsonObject();
                if (receipt.has("terminal") && !receipt.get("terminal").getAsBoolean()) {
                    receipt.addProperty("status", "incomplete");
                    receipt.addProperty("reasonCode", "session-stopped");
                    receipt.addProperty("failureCategory", "capture");
                    receipt.addProperty(
                            "reason", "Owning GameTest closed before accepted capture finalized");
                    receipt.addProperty("terminal", true);
                    receipt.addProperty("completedAt", Instant.now().toString());
                    publish(() -> CaptureProtocol.writeAtomic(file, receipt));
                }
            }
        }
        for (var next = protocol.nextRequest(); next.isPresent(); next = protocol.nextRequest()) {
            Path requestFile = next.get();
            publish(() ->
                    protocol.reject(
                            requestFile,
                            "unsupported",
                            "session-stopped",
                            "Owning GameTest closed; the retained world is not a live endpoint"));
        }
        index();
    }

    private void capture(
            ClientGameTestContext context,
            TestDedicatedServerContext server,
            TestServerConnection connection,
            RegionCacheFiles.Session cache,
            CaptureProtocol.Request request)
            throws Exception {
        long started = System.nanoTime();
        String phase = "provenance-before";
        Throwable failure = null;
        JsonObject receipt = new JsonObject(), session = sessionManifest(request);
        String probe =
                request.json().has("testFailure")
                        ? request.json().get("testFailure").getAsString()
                        : "";
        if (!probe.isEmpty()) {
            session.addProperty("infrastructureFailureProbe", probe);
            receipt.addProperty("infrastructureFailureProbe", probe);
        }
        try {
            update("busy", server);
            receipt.addProperty("startedAt", Instant.now().toString());
            receipt.addProperty(
                    "startedServerTick", (int) server.computeOnServer(s -> s.getTickCount()));
            session.add("dataBefore", observe(context, cache));
            session.add("chunksBefore", server.computeOnServer(LiveChunkEvidence::snapshot));
            JsonObject coverage =
                    server.computeOnServer(
                            s -> EarthWorldEvidence.inspectFootprint(s, footprint(request)));
            session.add("coverageBefore", coverage);
            phase = "chunks";
            if (probe.equals("missing-chunk")) {
                // Inspect a deliberately absent chunk without requesting or generating it.
                var absent =
                        List.of(
                                new ChunkPos(
                                        (int) Math.floor(request.x() / 16) + 100000,
                                        (int) Math.floor(request.z() / 16) + 100000));
                JsonObject missing =
                        server.computeOnServer(s -> EarthWorldEvidence.inspectFootprint(s, absent));
                session.add("probeCoverage", missing);
                requireFull(missing);
            }
            if (request.json().has("expansion")) {
                phase = "expansion-generation";
                generateExpansion(context, server, request, coverage, session);
                JsonObject ready =
                        server.computeOnServer(
                                s -> EarthWorldEvidence.inspectFootprint(s, footprint(request)));
                session.add("coverageBeforeCapture", ready);
                requireFull(ready);
            } else {
                requireFull(coverage);
            }
            if (probe.equals("disconnected-client")) {
                connection.close();
            }
            requireConnected(context);
            phase = "pose";
            String currentDimension =
                    context.computeOnClient(c -> c.level.dimension().identifier().toString());
            if (!request.dimension().equals(currentDimension)) {
                throw new CaptureFailure(
                        "wrong-client-dimension",
                        "Client is not observing the requested Earth dimension");
            }
            server.runCommand("gamemode spectator @a");
            server.runCommand(
                    nightVision(request)
                            ? "effect give @a minecraft:night_vision infinite 0 true"
                            : "effect clear @a minecraft:night_vision");
            server.runCommand(
                    String.format(
                            Locale.ROOT,
                            "tp @a %.6f %.6f %.6f %.6f %.6f",
                            request.x(),
                            request.y(),
                            request.z(),
                            request.yaw(),
                            request.pitch()));
            context.waitFor(
                    c ->
                            c.player != null
                                    && c.level != null
                                    && c.player.isSpectator()
                                    && c.level
                                            .dimension()
                                            .identifier()
                                            .toString()
                                            .equals(request.dimension())
                                    && c.player.distanceToSqr(request.x(), request.y(), request.z())
                                            < .01
                                    && Math.abs(c.player.getXRot() - request.pitch()) < .01
                                    && Math.abs(
                                                    Math.IEEEremainder(
                                                            c.player.getYRot() - request.yaw(),
                                                            360))
                                            < .01,
                    400);
            context.getInput().resizeWindow(request.width(), request.height());
            phase = "download";
            receipt.addProperty(
                    "downloadWaitTicks",
                    connection.getClientWorld().waitForChunksDownload(DEADLINE));
            phase = "render";
            receipt.addProperty(
                    "renderWaitTicks", connection.getClientWorld().waitForChunksRender(DEADLINE));
            context.waitTicks(5);
            JsonObject actual =
                    context.computeOnClient(c -> {
                        if (c.player == null || c.level == null) {
                            throw new CaptureFailure(
                                    "disconnected-client", "Client disconnected before capture");
                        }
                        JsonObject a = new JsonObject(), p = new JsonObject();
                        a.addProperty("dimension", c.level.dimension().identifier().toString());
                        p.addProperty("x", c.player.getX());
                        p.addProperty("y", c.player.getY());
                        p.addProperty("z", c.player.getZ());
                        a.add("position", p);
                        a.addProperty("eyeY", c.player.getEyeY());
                        a.addProperty("yaw", c.player.getYRot());
                        a.addProperty("pitch", c.player.getXRot());
                        a.addProperty("width", c.getWindow().getWidth());
                        a.addProperty("height", c.getWindow().getHeight());
                        a.addProperty("clientTick", c.level.getGameTime());
                        a.addProperty("dayTime", c.level.getDayTime());
                        a.addProperty("spectator", c.player.isSpectator());
                        a.addProperty("renderDistance", c.options.renderDistance().get());
                        a.addProperty("simulationDistance", c.options.simulationDistance().get());
                        a.addProperty("fov", c.options.fov().get());
                        a.addProperty("hideGui", c.options.hideGui);
                        a.addProperty("camera", c.options.getCameraType().name());
                        a.addProperty("raining", c.level.isRaining());
                        a.addProperty("gamma", c.options.gamma().get());
                        a.addProperty(
                                "nightVision",
                                c.player.hasEffect(
                                        net.minecraft.world.effect.MobEffects.NIGHT_VISION));
                        return a;
                    });
            requireActual(request, actual);
            receipt.add("actual", actual);
            receipt.addProperty(
                    "observationServerTick", (int) server.computeOnServer(s -> s.getTickCount()));
            phase = "image-write";
            if (probe.equals("image-write-failure")) {
                Files.createDirectory(request.imagePath());
            }
            CaptureView.Frame frame =
                    CaptureView.capture(
                            context,
                            request.captureId(),
                            request.directory(),
                            request.width(),
                            request.height(),
                            request.yaw(),
                            request.pitch());
            Path png = frame.image();
            receipt.add("renderedCamera", frame.renderedCamera());
            receipt.add("usefulness", frame.usefulness());
            receipt.add("attempts", frame.attempts());
            if (!png.toAbsolutePath().normalize().equals(request.imagePath())) {
                throw new CaptureFailure(
                        "image-path-mismatch", "Screenshot path escaped owning capture session");
            }
            phase = "image-decode";
            validatePng(png, request.width(), request.height());
            receipt.addProperty("imagePath", relative(png));
            receipt.addProperty("path", relative(png));
            receipt.addProperty("sha256", FoundationFiles.sha256(png));
            receipt.addProperty("imageBytes", Files.size(png));
            receipt.addProperty("width", request.width());
            receipt.addProperty("height", request.height());
            receipt.addProperty(
                    "readiness",
                    "FULL footprint; spectator pose and rendered camera confirmed; official download/render waits; decoded PNG and usefulness assessed");
            if ("unusable".equals(frame.usefulness().get("status").getAsString())) {
                throw new CaptureFailure(
                        "unusable-view", frame.usefulness().get("explanation").getAsString());
            }
            receipt.addProperty("imageWriteComplete", true);
            receipt.addProperty("status", "passed");
            receipt.addProperty("reasonCode", "capture-complete");
        } catch (Throwable error) {
            failure = error;
            receipt.addProperty("status", "failed");
            receipt.addProperty("failureCategory", "capture");
            receipt.addProperty("reasonCode", failureReason(phase, error));
            receipt.addProperty("reason", error.toString());
            receipt.addProperty("failedPhase", phase);
        } finally {
            try {
                session.add("dataAfter", observe(context, cache));
                session.add("chunksAfter", server.computeOnServer(LiveChunkEvidence::snapshot));
                session.add(
                        "coverageAfter",
                        server.computeOnServer(
                                s -> EarthWorldEvidence.inspectFootprint(s, footprint(request))));
                session.addProperty(
                        "snapshotServerTick", (int) server.computeOnServer(s -> s.getTickCount()));
                session.addProperty(
                        "snapshotGameTime",
                        (long) server.computeOnServer(s -> s.overworld().getGameTime()));
                JsonObject changes = new JsonObject();
                changes.addProperty("declaredExpansion", request.json().has("expansion"));
                changes.addProperty(
                        "plannedNewChunks",
                        session.has("expansionGeneration")
                                ? session.getAsJsonObject("expansionGeneration")
                                        .get("initialMissingFullCount")
                                        .getAsInt()
                                : 0);
                if (session.has("expansionGeneration")) {
                    changes.add(
                            "expansionGeneration", session.get("expansionGeneration").deepCopy());
                }
                changes.addProperty(
                        "scope",
                        "Before/after FULL readiness covers declared footprint; cache inventories conservatively include startup/prefetch/recovery, not exact consumed tiles or global automatic chunk loads");
                if (session.has("dataBefore")) {
                    changes.add(
                            "cacheChanges",
                            cacheChanges(
                                    session.getAsJsonObject("dataBefore"),
                                    session.getAsJsonObject("dataAfter")));
                }
                if (session.has("chunksBefore")) {
                    var before = chunkKeys(session.getAsJsonObject("chunksBefore"));
                    var after = chunkKeys(session.getAsJsonObject("chunksAfter"));
                    var newly = new LinkedHashSet<>(after);
                    newly.removeAll(before);
                    var gone = new LinkedHashSet<>(before);
                    gone.removeAll(after);
                    changes.add("newlyObservedFULL", strings(newly));
                    changes.add("noLongerObservedFULL", strings(gone));
                    changes.addProperty(
                            "chunkChangePolicy",
                            "Actual loaded FULL holder changes; new observation may be loaded from disk or newly generated, which this observation cannot distinguish");
                }
                session.add("provenanceChanges", changes);
                receipt.add("provenanceChanges", changes.deepCopy());
            } catch (Throwable provenanceError) {
                if (failure != null) {
                    failure.addSuppressed(provenanceError);
                } else {
                    receipt.addProperty("status", "incomplete");
                    receipt.addProperty("reasonCode", "provenance-incomplete");
                    receipt.addProperty("failureCategory", "infrastructure");
                }
                session.addProperty("provenanceFailure", provenanceError.toString());
                receipt.addProperty("provenanceFailure", provenanceError.toString());
            }
            receipt.addProperty("durationMillis", (System.nanoTime() - started) / 1_000_000);
            session.add("status", receipt.get("status"));
            session.add("reasonCode", receipt.get("reasonCode"));
            session.addProperty("finishedAt", Instant.now().toString());
            try {
                publish(() ->
                        CaptureProtocol.writeAtomic(
                                request.directory().resolve("manifest.json"), session));
            } catch (Throwable manifestError) {
                receipt.addProperty("status", "incomplete");
                receipt.addProperty("reasonCode", "manifest-write-failed");
                receipt.addProperty("failureCategory", "infrastructure");
                receipt.addProperty("manifestFailure", manifestError.toString());
            }
            publish(() -> protocol.complete(request, receipt));
        }
    }

    private JsonObject sessionManifest(CaptureProtocol.Request r) {
        JsonObject m = new JsonObject();
        m.addProperty("schemaVersion", 1);
        m.add("parentRunId", parent.get("runId"));
        m.addProperty("activeTestId", activeTestId);
        m.addProperty("captureSessionId", r.requestId());
        m.addProperty("requestId", r.requestId());
        m.addProperty("captureId", r.captureId());
        m.addProperty("parentManifestPath", "review-baseline/manifest.json");
        m.add("parentManifestSha256", details.get("baselineManifestSha256"));
        for (String f :
                List.of(
                        "scenarioId",
                        "requestedSeed",
                        "resolvedPresetSha256",
                        "settings",
                        "serverProperties",
                        "world",
                        "runtime",
                        "mappingRecoveryAssets")) {
            if (parent.has(f)) {
                m.add(f, parent.get(f).deepCopy());
            }
        }
        m.add("requested", r.json().deepCopy());
        m.addProperty("worldPath", "runtime/earth-world");
        m.addProperty("parentEvidencePreserved", true);
        m.addProperty(
                "presentation",
                "Spectator; explicit pose/window size; initial noon/clear policy; no block/fluid edits");
        m.addProperty("nightVisionRequested", nightVision(r));
        m.add("parentGeneratedBounds", parentBounds.toJson().get("halo"));
        return m;
    }

    private void generateExpansion(
            ClientGameTestContext context,
            TestDedicatedServerContext server,
            CaptureProtocol.Request request,
            JsonObject initial,
            JsonObject session)
            throws IOException {
        requireNoFailedFull(initial);
        List<ChunkPos> positions = footprint(request);
        Set<ChunkPos> initiallyMissing = new LinkedHashSet<>();
        initial.getAsJsonArray("chunks")
                .forEach(v -> {
                    var c = v.getAsJsonObject();
                    if (!c.get("complete").getAsBoolean()) {
                        initiallyMissing.add(
                                new ChunkPos(c.get("x").getAsInt(), c.get("z").getAsInt()));
                    }
                });
        JsonObject generation = new JsonObject();
        session.add("expansionGeneration", generation);
        generation.add("declaredBounds", request.json().get("expansion").deepCopy());
        generation.addProperty(
                "requestOrder", "z-major/x-minor; bounded batches of at most four FULL futures");
        generation.addProperty("batchSize", 4);
        generation.addProperty("deadlineTicks", DEADLINE);
        generation.addProperty("requestedFootprintChunkCount", positions.size());
        generation.addProperty("initialMissingFullCount", initiallyMissing.size());
        generation.addProperty("status", "incomplete");
        generation.addProperty(
                "generationDistinction",
                "FULL futures can load saved chunks or generate new chunks; these outcomes are not inferred from absence at the initial snapshot");
        JsonArray requested = new JsonArray();
        generation.add("requestedFullChunks", requested);
        JsonArray owned = new JsonArray();
        generation.add("ownedExpansionTickets", owned);
        int start = server.computeOnServer(s -> s.getTickCount());
        generation.addProperty("startedTick", start);
        publish(() ->
                CaptureProtocol.writeAtomic(request.directory().resolve("manifest.json"), session));
        long wallStart = System.nanoTime();
        var source = server.computeOnServer(s -> s.overworld().getChunkSource());
        try {
            for (int offset = 0; offset < positions.size(); offset += 4) {
                var batch = positions.subList(offset, Math.min(offset + 4, positions.size()));
                requireNoFailedFull(
                        server.computeOnServer(s -> EarthWorldEvidence.inspectFootprint(s, batch)));
                server.runOnServer(s -> {
                    for (ChunkPos pos : batch) {
                        if (outsideParent(parentBounds, pos) && expansionTickets.add(pos)) {
                            source.addTicketWithRadius(TicketType.FORCED, pos, 0);
                            owned.add(chunkJson(pos));
                        }
                    }
                });
                List<CompletableFuture<?>> futures = new ArrayList<>();
                for (ChunkPos pos : batch) {
                    if (initiallyMissing.contains(pos)) {
                        requested.add(chunkJson(pos));
                        futures.add(source.getChunkFuture(pos.x, pos.z, ChunkStatus.FULL, true));
                    }
                }
                if (!futures.isEmpty()) {
                    int remaining =
                            DEADLINE - (server.computeOnServer(s -> s.getTickCount()) - start);
                    if (remaining <= 0) {
                        throw new CaptureFailure(
                                "expansion-generation-timeout",
                                "Declared expansion exhausted its controlled generation tick deadline");
                    }
                    context.waitFor(
                            c -> futures.stream().allMatch(CompletableFuture::isDone), remaining);
                    for (var future : futures) {
                        if (!((net.minecraft.server.level.ChunkResult<?>) future.join())
                                .isSuccess()) {
                            throw new CaptureFailure(
                                    "expansion-generation-failed",
                                    "A declared expansion FULL-chunk future did not complete successfully");
                        }
                    }
                }
                generation.addProperty("completedBatchCount", offset / 4 + 1);
                generation.addProperty(
                        "lastCheckpointTick", (int) server.computeOnServer(s -> s.getTickCount()));
                publish(() ->
                        CaptureProtocol.writeAtomic(
                                request.directory().resolve("manifest.json"), session));
            }
            JsonObject completed =
                    server.computeOnServer(s -> EarthWorldEvidence.inspectFootprint(s, positions));
            generation.add("completion", completed);
            requireNoFailedFull(completed);
            requireFull(completed);
            generation.addProperty("status", "passed");
        } catch (Throwable failure) {
            generation.addProperty("status", "failed");
            generation.addProperty("failure", failure.toString());
            throw failure;
        } finally {
            generation.addProperty(
                    "completedTick", (int) server.computeOnServer(s -> s.getTickCount()));
            generation.addProperty("durationMillis", (System.nanoTime() - wallStart) / 1_000_000);
            details.addProperty("ownedExpansionTicketCount", expansionTickets.size());
        }
    }

    static boolean outsideParent(RegionBounds bounds, ChunkPos p) {
        return outsideParent(bounds, p.x, p.z);
    }

    static boolean outsideParent(RegionBounds bounds, int x, int z) {
        return x < bounds.minChunkX() - bounds.haloChunks()
                || x >= bounds.maxChunkXExclusive() + bounds.haloChunks()
                || z < bounds.minChunkZ() - bounds.haloChunks()
                || z >= bounds.maxChunkZExclusive() + bounds.haloChunks();
    }

    static void requireNoFailedFull(JsonObject coverage) {
        for (var value : coverage.getAsJsonArray("chunks")) {
            var chunk = value.getAsJsonObject();
            if (chunk.has("generation_failed") && chunk.get("generation_failed").getAsBoolean()) {
                throw new CaptureFailure(
                        "failed-earth-chunk",
                        "An existing failed Earth chunk is retained as failure; live review never retries or regenerates it");
            }
        }
    }

    private static JsonObject chunkJson(ChunkPos p) {
        JsonObject result = new JsonObject();
        result.addProperty("x", p.x);
        result.addProperty("z", p.z);
        return result;
    }

    static void requireActual(CaptureProtocol.Request r, JsonObject a) {
        var p = a.getAsJsonObject("position");
        if (!r.dimension().equals(a.get("dimension").getAsString())
                || !a.get("spectator").getAsBoolean()
                || Math.abs(p.get("x").getAsDouble() - r.x()) > .01
                || Math.abs(p.get("y").getAsDouble() - r.y()) > .01
                || Math.abs(p.get("z").getAsDouble() - r.z()) > .01
                || Math.abs(a.get("pitch").getAsDouble() - r.pitch()) > .01
                || Math.abs(Math.IEEEremainder(a.get("yaw").getAsDouble() - r.yaw(), 360)) > .01
                || a.get("width").getAsInt() != r.width()
                || a.get("height").getAsInt() != r.height()
                || a.get("renderDistance").getAsInt() != 4
                || (a.has("nightVision") && a.get("nightVision").getAsBoolean())
                        != nightVision(r)) {
            throw new CaptureFailure(
                    "actual-view-mismatch",
                    "Actual pose/dimension/framebuffer/render distance differs from validated request");
        }
    }

    static void validatePng(Path png, int width, int height) throws IOException {
        var decoded = ImageIO.read(png.toFile());
        if (decoded == null || decoded.getWidth() != width || decoded.getHeight() != height) {
            throw new CaptureFailure(
                    "incomplete-image", "PNG did not decode at requested dimensions");
        }
    }

    private static boolean nightVision(CaptureProtocol.Request request) {
        return request.json().has("presentation")
                && request.json().getAsJsonObject("presentation").get("nightVision").getAsBoolean();
    }

    private static JsonArray cacheChanges(JsonObject before, JsonObject after) {
        Map<String, String> hashes = new LinkedHashMap<>();
        before.getAsJsonArray("after")
                .forEach(v ->
                        hashes.put(
                                v.getAsJsonObject().get("path").getAsString(),
                                v.getAsJsonObject().get("sha256").getAsString()));
        JsonArray result = new JsonArray();
        after.getAsJsonArray("after")
                .forEach(v -> {
                    var item = v.getAsJsonObject();
                    String old = hashes.remove(item.get("path").getAsString());
                    if (!item.get("sha256").getAsString().equals(old)) {
                        var change = item.deepCopy();
                        change.addProperty("change", old == null ? "newly-observed" : "changed");
                        result.add(change);
                    }
                });
        hashes.keySet()
                .forEach(p -> {
                    var removed = new JsonObject();
                    removed.addProperty("path", p);
                    removed.addProperty("change", "no-longer-observed");
                    result.add(removed);
                });
        return result;
    }

    private static Set<String> chunkKeys(JsonObject snapshot) {
        Set<String> keys = new LinkedHashSet<>();
        snapshot.getAsJsonArray("fullChunks")
                .forEach(v -> {
                    var p = v.getAsJsonObject();
                    keys.add(p.get("x").getAsInt() + "," + p.get("z").getAsInt());
                });
        return keys;
    }

    private static JsonArray strings(Collection<String> values) {
        JsonArray result = new JsonArray();
        values.forEach(result::add);
        return result;
    }

    private void update(String next, TestDedicatedServerContext server) throws IOException {
        state = next;
        details.addProperty("serverTick", (int) server.computeOnServer(s -> s.getTickCount()));
        details.addProperty(
                "gameTime", (long) server.computeOnServer(s -> s.overworld().getGameTime()));
        publish(() -> protocol.state(next, details));
    }

    private boolean finish(TestDedicatedServerContext server) throws IOException {
        Path file = run.resolve("review-finish.json");
        if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) {
            return false;
        }
        String hash = FoundationFiles.sha256(file);
        if (hash.equals(handledFinish)) {
            return false;
        }
        handledFinish = hash;
        JsonObject result = new JsonObject();
        result.addProperty("schemaVersion", 1);
        result.addProperty("terminal", true);
        result.add("parentRunId", parent.get("runId"));
        result.addProperty("activeTestId", activeTestId);
        try {
            if (Files.size(file) > 32768) {
                throw new IllegalArgumentException("Oversized finish request");
            }
            var request = JsonParser.parseString(Files.readString(file)).getAsJsonObject();
            if (request.get("schemaVersion").getAsBigDecimal().intValueExact() != 1
                    || !request.get("parentRunId").equals(parent.get("runId"))
                    || !request.get("activeTestId").getAsString().equals(activeTestId)) {
                throw new IllegalArgumentException("Finish identity differs from active test");
            }
            result.addProperty("status", "passed");
            result.addProperty("reasonCode", "finish-accepted");
            publish(() ->
                    CaptureProtocol.writeAtomic(run.resolve("review-finish-result.json"), result));
            update("finishing", server);
            return true;
        } catch (RuntimeException invalid) {
            result.addProperty("status", "unsupported");
            result.addProperty("reasonCode", "invalid-finish-request");
            result.addProperty("reason", invalid.toString());
            publish(() ->
                    CaptureProtocol.writeAtomic(run.resolve("review-finish-result.json"), result));
            return false;
        }
    }

    private static JsonObject observe(
            ClientGameTestContext context, RegionCacheFiles.Session cache) {
        var task =
                CompletableFuture.supplyAsync(() -> {
                    try {
                        return cache.observe();
                    } catch (IOException e) {
                        throw new java.util.concurrent.CompletionException(e);
                    }
                });
        context.waitFor(c -> task.isDone(), DEADLINE);
        return task.join();
    }

    @FunctionalInterface
    private interface IoAction<T> {
        T run() throws IOException, CaptureProtocol.ProtocolException;
    }

    @FunctionalInterface
    private interface IoWrite {
        void run() throws IOException;
    }

    /**
     * Filesystem retries run on a worker; Fabric's official predicate wait keeps client/server
     * phases advancing.
     */
    private <T> T io(IoAction<T> action) throws IOException, CaptureProtocol.ProtocolException {
        if (ioContext == null) {
            return action.run();
        } // Only constructor publication precedes the review context.
        var task =
                CompletableFuture.supplyAsync(() -> {
                    try {
                        return action.run();
                    } catch (IOException | CaptureProtocol.ProtocolException failure) {
                        throw new java.util.concurrent.CompletionException(failure);
                    }
                });
        ioContext.waitFor(c -> task.isDone(), DEADLINE);
        try {
            return task.join();
        } catch (java.util.concurrent.CompletionException wrapped) {
            Throwable cause = wrapped.getCause();
            if (cause instanceof IOException filesystem) {
                throw filesystem;
            }
            if (cause instanceof CaptureProtocol.ProtocolException invalid) {
                throw invalid;
            }
            if (cause instanceof RuntimeException runtime) {
                throw runtime;
            }
            if (cause instanceof Error fatal) {
                throw fatal;
            }
            throw new IOException("Unexpected live-review IO worker failure", cause);
        }
    }

    private void publish(IoWrite action) throws IOException {
        try {
            io(() -> {
                action.run();
                return null;
            });
        } catch (CaptureProtocol.ProtocolException impossible) {
            throw new AssertionError("Publication cannot reject a request", impossible);
        }
    }

    private static boolean connected(ClientGameTestContext context) {
        return context.computeOnClient(
                c -> c.player != null && c.level != null && c.getConnection() != null);
    }

    private static void requireConnected(ClientGameTestContext context) {
        if (!connected(context)) {
            throw new CaptureFailure(
                    "disconnected-client", "Client disconnected from retained world");
        }
    }

    private static List<ChunkPos> footprint(CaptureProtocol.Request r) {
        int x = (int) Math.floor(r.x() / 16), z = (int) Math.floor(r.z() / 16);
        List<ChunkPos> result = new ArrayList<>();
        for (int cz = z - r.radiusChunks(); cz <= z + r.radiusChunks(); cz++) {
            for (int cx = x - r.radiusChunks(); cx <= x + r.radiusChunks(); cx++) {
                result.add(new ChunkPos(cx, cz));
            }
        }
        return List.copyOf(result);
    }

    static void requireFull(JsonObject coverage) {
        if (coverage == null
                || !coverage.has("complete")
                || !coverage.get("complete").getAsBoolean()) {
            throw new CaptureFailure(
                    "missing-chunk",
                    "Requested footprint contains missing, non-FULL or failed Earth chunks");
        }
    }

    static String failureReason(String phase, Throwable error) {
        for (Throwable e = error; e != null; e = e.getCause()) {
            if (e instanceof CaptureFailure f) {
                return f.reasonCode;
            }
        }
        return switch (phase) {
            case "chunks" -> "missing-chunk";
            case "pose" -> "pose-not-ready";
            case "download" -> "chunk-download-incomplete";
            case "render" -> "render-incomplete";
            case "image-write" -> "image-write-failed";
            case "image-decode" -> "incomplete-image";
            case "expansion-generation" -> "expansion-generation-incomplete";
            default -> "provenance-incomplete";
        };
    }

    private void index() throws IOException {
        publish(this::writeIndex);
    }

    private void writeIndex() throws IOException {
        StringBuilder html =
                new StringBuilder(
                        "<!doctype html><meta charset=\"utf-8\"><title>Terrarium live review</title><style>body{font:16px system-ui;max-width:1100px;margin:2rem auto;padding:1rem;background:#172027;color:#e7f1f4}a{color:#91d9ff}img{max-width:100%;height:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}article{border:1px solid #52646f;padding:1rem;margin:1rem 0}</style><h1>Live review observations</h1>");
        html.append("<p>Run <code>")
                .append(escape(parent.get("runId").getAsString()))
                .append("</code> · State ")
                .append(escape(state))
                .append(
                        "</p><p><a href=\"report.html\">Parent region report</a> · <a href=\"review-baseline/manifest.json\">Immutable initial manifest</a> · <a href=\"review-session.json\">Session state</a> · <a href=\"reviews/\">Coordinate-linked findings</a></p>");
        try (var entries = Files.list(run.resolve("capture-sessions"))) {
            for (Path dir : entries.sorted().toList()) {
                if (!CaptureProtocol.validId(dir.getFileName().toString())
                        || !Files.isDirectory(dir, LinkOption.NOFOLLOW_LINKS)) {
                    continue;
                }
                Path file = dir.resolve("receipt.json");
                if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) {
                    continue;
                }
                JsonObject receipt;
                try {
                    receipt = JsonParser.parseString(Files.readString(file)).getAsJsonObject();
                } catch (RuntimeException invalid) {
                    continue;
                }
                html.append("<article><h2>")
                        .append(escape(dir.getFileName().toString()))
                        .append("</h2><p><a href=\"")
                        .append(relative(file))
                        .append("\">Receipt</a> · <a href=\"")
                        .append(relative(dir.resolve("request.json")))
                        .append("\">Request</a>");
                if (Files.isRegularFile(dir.resolve("manifest.json"))) {
                    html.append(" · <a href=\"")
                            .append(relative(dir.resolve("manifest.json")))
                            .append("\">Observation manifest</a>");
                }
                html.append("</p><p>Status: ")
                        .append(escape(receipt.get("status").getAsString()))
                        .append(" · ")
                        .append(escape(receipt.get("reasonCode").getAsString()))
                        .append("</p>");
                JsonObject usefulness =
                        receipt.has("usefulness") && receipt.get("usefulness").isJsonObject()
                                ? receipt.getAsJsonObject("usefulness")
                                : null;
                boolean unusable =
                        usefulness != null
                                && !"usable".equals(usefulness.get("status").getAsString());
                if (usefulness != null) {
                    html.append("<p>View usefulness: ")
                            .append(escape(usefulness.get("status").getAsString()))
                            .append(". ")
                            .append(escape(usefulness.get("explanation").getAsString()))
                            .append("</p>");
                }
                if (unusable) {
                    html.append(
                            "<details><summary>Capture needs visibility review; raw image retained</summary>");
                }
                if (receipt.has("imagePath")) {
                    html.append("<img alt=\"Actual follow-up Minecraft observation\" src=\"")
                            .append(escape(receipt.get("imagePath").getAsString()))
                            .append("\">");
                }
                if (unusable) {
                    html.append("</details>");
                }
                html.append("<details><summary>Receipt data</summary><pre>")
                        .append(
                                escape(
                                        new GsonBuilder()
                                                .setPrettyPrinting()
                                                .create()
                                                .toJson(receipt)))
                        .append("</pre></details></article>");
            }
        }
        Path temp = run.resolve("review.html.partial");
        try {
            Files.writeString(temp, html.toString());
            CaptureProtocol.moveAtomic(temp, run.resolve("review.html"));
        } finally {
            Files.deleteIfExists(temp);
        }
    }

    private static final class CaptureFailure extends IllegalStateException {
        private final String reasonCode;

        CaptureFailure(String code, String message) {
            super(message);
            reasonCode = code;
        }
    }

    private String relative(Path path) {
        return run.relativize(path).toString().replace('\\', '/');
    }

    private static String escape(String s) {
        return s.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("\"", "&quot;");
    }
}
