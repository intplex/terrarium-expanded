package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.SourceInputInventory;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.TicketType;
import net.minecraft.world.level.ChunkPos;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;

/**
 * Opt-in, test-runtime-only probe dispatch. No implementation is installed during ordinary runs.
 */
public final class VerificationSession {
    public static final String PHASE = "server-post-tick-after-full-v1";

    /**
     * A probe must do bounded read-only work and return an immutable observation, without encoding
     * files.
     */
    public interface Probe {
        String id();

        default void beforeWorldLoad(Path run, JsonObject scenario, JsonObject resolvedPreset)
                throws Exception {}

        /**
         * Freeze generation-only input evidence before any initial observer samples model
         * references.
         */
        default void beforeCapture(Context context) throws Exception {}

        JsonObject capture(Context context) throws Exception;

        /** Encode a copied observation on the coordinator, after every initial observer has run. */
        default JsonObject write(Path run, JsonObject captured) throws Exception {
            return captured;
        }
    }

    /**
     * Access is on the server thread, at SERVER_POST, with the requested generation tickets
     * retained.
     */
    public record Context(
            MinecraftServer server,
            Path run,
            JsonObject region,
            JsonObject footprint,
            int tick,
            long gameTime) {
        public Context {
            region = region.deepCopy();
            footprint = footprint.deepCopy();
        }

        @Override
        public JsonObject region() {
            return region.deepCopy();
        }

        @Override
        public JsonObject footprint() {
            return footprint.deepCopy();
        }
    }

    private final Path run;
    private final JsonObject request;
    private final String runId;
    private final String requestHash;
    private final List<Probe> probes;
    private final CompletableFuture<JsonObject> observation = new CompletableFuture<>();
    private Map<Path, byte[]> capturedResources = Map.of();
    private volatile boolean armed;
    private boolean captured;
    private JsonObject pendingResult;
    private List<ChunkPos> timedTickets = List.of();

    private VerificationSession(
            Path run, JsonObject request, String runId, String requestHash, List<Probe> probes) {
        this.run = run;
        this.request = request.deepCopy();
        this.runId = runId;
        this.requestHash = requestHash;
        this.probes = List.copyOf(probes);
    }

    static SourceInputInventory startSources() throws Exception {
        return AquiferSourceBootstrap.sources();
    }

    static VerificationSession load(
            Path run,
            RegionBounds bounds,
            JsonObject scenario,
            JsonObject preset,
            SourceInputInventory sources)
            throws Exception {
        if (System.getProperty("terrarium.visualTest.verificationRequest") == null) {
            return null;
        }
        Path input = Path.of(System.getProperty("terrarium.visualTest.verificationRequest"));
        JsonObject request = JsonParser.parseString(Files.readString(input)).getAsJsonObject();
        List<Probe> available =
                new ArrayList<>(
                        FabricLoader.getInstance()
                                .getEntrypoints(
                                        "terrarium-visual-verification-probe", Probe.class));
        available.add(new CaveDrainageProbe(request));
        available.add(new AquiferProbe(request, sources));
        available.add(new VegetationProbe(request, bounds));
        available.add(new StructuresProbe(request, bounds));
        available.add(new FluidUpdatesProbe(request));
        available.add(new WaterPlacementProbe(request, sources));
        if (request.has("testOnly") && request.get("testOnly").getAsBoolean()) {
            for (String id :
                    List.of("synthetic", "synthetic-one", "synthetic-two", "synthetic-exception")) {
                available.add(synthetic(id));
            }
        }
        VerificationSession session =
                prepare(
                        run,
                        request,
                        System.getProperty("terrarium.visualTest.runId"),
                        FoundationFiles.sha256(input),
                        bounds,
                        available);
        for (Probe probe : session.probes) {
            probe.beforeWorldLoad(run, scenario.deepCopy(), preset.deepCopy());
        }
        return session;
    }

    /**
     * Registry and request validation are separately testable without creating a Minecraft world.
     */
    static VerificationSession prepare(
            Path run,
            JsonObject request,
            String runId,
            String hash,
            RegionBounds bounds,
            List<Probe> available) {
        require(
                request.has("schemaVersion")
                        && request.get("schemaVersion").getAsBigDecimal().intValueExact() == 1
                        && request.has("kind")
                        && "minecraft-verification-request"
                                .equals(request.get("kind").getAsString()),
                "Unsupported verification request schema");
        require(
                request.has("id")
                        && request.get("id").getAsString().matches("[a-zA-Z0-9_.:-]{1,128}"),
                "Verification request needs a bounded ID");
        require(
                request.has("blockBounds") && request.get("blockBounds").isJsonObject(),
                "Verification requires explicit block bounds");
        JsonObject selected = request.getAsJsonObject("blockBounds");
        JsonObject actual = bounds.toJson().getAsJsonObject("interior");
        for (String key : List.of("minX", "minZ", "maxXExclusive", "maxZExclusive")) {
            require(
                    selected.has(key)
                            && selected.get(key).getAsBigDecimal().intValueExact()
                                    == actual.get(key).getAsInt(),
                    "Verification bounds differ from generated scenario: " + key);
        }
        require(
                request.has("haloChunks")
                        && request.get("haloChunks").getAsBigDecimal().intValueExact()
                                == bounds.haloChunks(),
                "Verification halo differs from generated scenario");
        int fluidTicks =
                request.has("fluidTicks")
                        ? request.get("fluidTicks").getAsBigDecimal().intValueExact()
                        : 0;
        require(
                fluidTicks >= 0 && fluidTicks <= FluidUpdatesProbe.MAX_TICKS,
                "Fluid interval must be 1..1200 elapsed server ticks when requested");
        require(
                request.has("probes") && request.get("probes").isJsonArray(),
                "Verification requires probes");
        JsonArray selectedProbes = request.getAsJsonArray("probes");
        require(
                !selectedProbes.isEmpty() && selectedProbes.size() <= 16,
                "Verification requires 1..16 probes");
        Map<String, Probe> registry = new LinkedHashMap<>();
        for (Probe probe : available) {
            require(
                    probe.id() != null && probe.id().matches("[a-z][a-z0-9-]{0,63}"),
                    "Invalid verification probe ID");
            require(
                    registry.putIfAbsent(probe.id(), probe) == null,
                    "Duplicate verification probe registration: " + probe.id());
        }
        Map<String, Probe> requested = new LinkedHashMap<>();
        for (var value : selectedProbes) {
            String id = value.getAsString();
            require(registry.containsKey(id), "Verification probe is not installed: " + id);
            require(
                    requested.putIfAbsent(id, registry.get(id)) == null,
                    "Duplicate requested verification probe: " + id);
            require(
                    !id.startsWith("synthetic")
                            || (request.has("testOnly") && request.get("testOnly").getAsBoolean()),
                    "Synthetic verification is restricted to private lifecycle acceptance");
        }
        List<Probe> ordered = new ArrayList<>(requested.values());
        require(
                (fluidTicks > 0) == requested.containsKey("fluid-updates"),
                "Fluid interval and selected fluid-updates observer must agree");
        // The aquifer observation must precede other probes' supporting model reads,
        // independent of the order a caller used in its otherwise equivalent selection.
        Probe aquifers = requested.get("aquifers");
        if (aquifers != null) {
            ordered.remove(aquifers);
            ordered.addFirst(aquifers);
        }
        return new VerificationSession(run, request, runId, hash, ordered);
    }

    /** Called by the coordinator only after FULL generation has completed. */
    void arm() {
        require(!armed && !captured, "Verification observation was already requested");
        armed = true;
    }

    private FluidUpdatesProbe fluids() {
        return probes.stream()
                .filter(FluidUpdatesProbe.class::isInstance)
                .map(FluidUpdatesProbe.class::cast)
                .findFirst()
                .orElse(null);
    }

    int extraTicks() {
        return fluids() == null ? 0 : fluids().ticks();
    }

    /** Radius one is block-ticking, separately owned from generation's radius-zero FULL tickets. */
    void retainTimedTickets(ServerExecution execution, List<ChunkPos> chunks) {
        FluidUpdatesProbe fluids = fluids();
        if (fluids == null) {
            return;
        }
        timedTickets = List.copyOf(chunks);
        fluids.chunks(chunks);
        execution.run(server ->
                timedTickets.forEach(pos ->
                        server.overworld()
                                .getChunkSource()
                                .addRegionTicket(TicketType.FORCED, pos, 1, pos)));
    }

    void releaseTimedTickets(ServerExecution execution) {
        if (timedTickets.isEmpty()) {
            return;
        }
        execution.run(this::releaseTimedTickets);
    }

    synchronized void releaseTimedTickets(MinecraftServer server) {
        timedTickets.forEach(pos ->
                server.overworld()
                        .getChunkSource()
                        .removeRegionTicket(TicketType.FORCED, pos, 1, pos));
        timedTickets = List.of();
    }

    /** An event callback must never throw into Minecraft's ticking loop. */
    synchronized void afterTick(
            MinecraftServer server, RegionBounds bounds, List<ChunkPos> chunks) {
        if (!armed || observation.isDone()) {
            return;
        }
        try {
            require(
                    server.isSameThread(),
                    "Verification capture must execute on the server thread");
            FluidUpdatesProbe fluids = fluids();
            if (!captured) {
                if (fluids != null && !fluids.ready(server)) {
                    return;
                }
                captured = true;
                JsonObject footprint = EarthWorldEvidence.inspectFootprint(server, chunks);
                pendingResult =
                        capture(
                                new Context(
                                        server,
                                        run,
                                        bounds.toJson(),
                                        footprint,
                                        server.getTickCount(),
                                        server.overworld().getGameTime()));
                if (fluids != null
                        && "complete"
                                .equals(
                                        pendingResult
                                                .getAsJsonObject("probes")
                                                .getAsJsonObject(fluids.id())
                                                .get("status")
                                                .getAsString())) {
                    return;
                }
            } else {
                if (fluids == null || !fluids.afterTick(server)) {
                    return;
                }
                pendingResult
                        .getAsJsonObject("probes")
                        .getAsJsonObject(fluids.id())
                        .add("evidence", fluids.evidence());
            }
            appendResources(pendingResult, () -> resourceIdentity(server));
            observation.complete(pendingResult);
        } catch (Throwable failure) {
            cancel(failure);
        }
    }

    /** Retain an available initial endpoint when shutdown or a deadline interrupts the window. */
    synchronized void cancel(Throwable failure) {
        armed = false;
        if (observation.isDone()) {
            return;
        }
        if (pendingResult == null) {
            observation.completeExceptionally(failure);
            return;
        }
        pendingResult.addProperty("status", "failed");
        pendingResult.addProperty("intervalFailure", failure.toString());
        FluidUpdatesProbe fluids = fluids();
        if (fluids != null) {
            JsonObject outcome =
                    pendingResult.getAsJsonObject("probes").getAsJsonObject(fluids.id());
            outcome.addProperty("status", "failed");
            outcome.addProperty("error", failure.toString());
            if (outcome.has("evidence")) {
                outcome.add("evidence", fluids.evidence());
            }
        }
        if (!pendingResult.has("resources")) {
            pendingResult.add("resources", new JsonArray());
        }
        observation.complete(pendingResult);
    }

    @FunctionalInterface
    interface ResourceCapture {
        JsonArray capture() throws Exception;
    }

    /** A later resource-read failure must not erase observations already copied from the world. */
    JsonObject captureWithResources(Context context, ResourceCapture resources) {
        JsonObject result = capture(context);
        appendResources(result, resources);
        return result;
    }

    private void appendResources(JsonObject result, ResourceCapture resources) {
        try {
            JsonArray identity = resources.capture();
            require(identity != null, "Resource observation returned no identity");
            result.add("resources", identity.deepCopy());
        } catch (Throwable failure) {
            result.addProperty("status", "failed");
            result.addProperty("resourceFailure", failure.toString());
            result.add("resources", new JsonArray());
        }
    }

    private JsonArray resourceIdentity(MinecraftServer server) throws Exception {
        JsonArray resources = new JsonArray();
        Map<Path, byte[]> retained = new LinkedHashMap<>();
        for (ResourceLocation id :
                List.of(
                        ResourceLocation.fromNamespaceAndPath(
                                "minecraft", "dimension_type/overworld.json"),
                        ResourceLocation.fromNamespaceAndPath(
                                "terrarium_expanded",
                                "worldgen/noise_settings/earth_overworld.json"))) {
            var resource =
                    server.getResourceManager()
                            .getResource(id)
                            .orElseThrow(() ->
                                    new IllegalStateException(
                                            "Missing active verification resource: " + id));
            byte[] bytes;
            try (var input = resource.open()) {
                bytes = input.readNBytes(2 * 1024 * 1024 + 1);
            }
            require(
                    bytes.length <= 2 * 1024 * 1024,
                    "Active verification resource exceeds its byte budget");
            String resourcePath = "data/" + id.getNamespace() + "/" + id.getPath();
            Path path = Path.of("verification/resources/" + resourcePath);
            retained.put(path, bytes);
            JsonObject item = new JsonObject();
            item.addProperty("resource", "/" + resourcePath);
            item.addProperty("packId", resource.sourcePackId());
            item.addProperty("path", path.toString().replace('\\', '/'));
            item.addProperty(
                    "sha256",
                    HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes)));
            item.addProperty("bytes", bytes.length);
            resources.add(item);
        }
        capturedResources = Map.copyOf(retained);
        return resources;
    }

    JsonObject capture(Context context) {
        JsonObject result = new JsonObject();
        result.addProperty("schemaVersion", 1);
        result.addProperty("kind", "minecraft-verification-observations");
        result.add("id", request.get("id"));
        result.addProperty("runId", runId);
        result.addProperty("requestSha256", requestHash);
        result.addProperty("phase", PHASE);
        result.addProperty("tick", context.tick());
        result.addProperty("gameTime", context.gameTime());
        result.add("blockBounds", request.get("blockBounds").deepCopy());
        result.add("haloChunks", request.get("haloChunks"));
        result.add("footprint", context.footprint());
        result.addProperty("ticketsHeld", true);
        JsonObject outcomes = new JsonObject();
        result.add("probes", outcomes);
        boolean footprintComplete =
                context.footprint().has("complete")
                        && context.footprint().get("complete").getAsBoolean();
        boolean complete = footprintComplete;
        // Every pre-capture hook precedes every probe, independent of request order.
        for (Probe probe : probes) {
            try {
                probe.beforeCapture(context);
            } catch (Throwable failure) {
                JsonObject item = new JsonObject();
                item.addProperty("status", "failed");
                item.addProperty("phase", PHASE);
                item.addProperty("tick", context.tick());
                item.addProperty("gameTime", context.gameTime());
                item.addProperty("error", failure.toString());
                outcomes.add(probe.id(), item);
                complete = false;
            }
        }
        for (Probe probe : probes) {
            if (outcomes.has(probe.id())) {
                continue;
            }
            JsonObject item = new JsonObject();
            outcomes.add(probe.id(), item);
            item.addProperty("phase", PHASE);
            item.addProperty("tick", context.tick());
            item.addProperty("gameTime", context.gameTime());
            try {
                require(
                        footprintComplete,
                        "Requested footprint contains missing or non-FULL chunks at observation time");
                JsonObject evidence = probe.capture(context);
                require(evidence != null, "Verification probe returned no observation");
                item.add("evidence", evidence.deepCopy());
                item.addProperty("status", "complete");
            } catch (Throwable failure) {
                complete = false;
                item.addProperty("status", "failed");
                item.addProperty("error", failure.toString());
            }
        }
        result.addProperty("status", complete ? "complete" : "failed");
        return result;
    }

    JsonObject finish(DedicatedServerExecution execution) throws Exception {
        JsonObject result;
        try {
            try {
                execution.await(
                        observation::isDone, 20 * 30 + (fluids() == null ? 0 : fluids().ticks()));
            } catch (Throwable failure) {
                cancel(failure);
            }
            result = observation.join();
        } finally {
            // A deadline must not leave an observer armed while the outer failure path releases
            // tickets.
            armed = false;
        }
        require(
                !Files.exists(run.resolve("verification-observations.json")),
                "Verification evidence already exists");
        // The immutable copy is encoded on the coordinator, after all initial observations have
        // been
        // taken.
        writeProbes(result);
        for (var entry : capturedResources.entrySet()) {
            Path destination = run.resolve(entry.getKey());
            Files.createDirectories(destination.getParent());
            Files.write(
                    destination,
                    entry.getValue(),
                    StandardOpenOption.CREATE_NEW,
                    StandardOpenOption.WRITE);
        }
        FoundationFiles.writeRecord(run.resolve("verification-observations.json"), result);
        require(
                "complete".equals(result.get("status").getAsString()),
                "One or more requested verification observers failed");
        return result;
    }

    void writeProbes(JsonObject result) {
        for (Probe probe : probes) {
            JsonObject outcome = result.getAsJsonObject("probes").getAsJsonObject(probe.id());
            if (!"complete".equals(outcome.get("status").getAsString())
                    && !(probe instanceof FluidUpdatesProbe && outcome.has("evidence"))) {
                continue;
            }
            try {
                JsonObject evidence =
                        probe.write(run, outcome.getAsJsonObject("evidence").deepCopy());
                require(evidence != null, "Verification encoder returned no evidence");
                outcome.add("evidence", evidence.deepCopy());
            } catch (Throwable failure) {
                outcome.addProperty("status", "failed");
                outcome.addProperty("error", failure.toString());
                result.addProperty("status", "failed");
            }
        }
    }

    static Probe synthetic() {
        return synthetic("synthetic");
    }

    static Probe synthetic(String id) {
        return new Probe() {
            @Override
            public String id() {
                return id;
            }

            @Override
            public JsonObject capture(Context context) {
                require(!"synthetic-exception".equals(id), "Injected synthetic observer exception");
                JsonObject result = new JsonObject();
                result.addProperty("policy", "synthetic-lifecycle-v1");
                result.addProperty("scientificMeasurement", false);
                result.addProperty(
                        "completedChunks",
                        context.footprint().get("completed_chunk_count").getAsInt());
                result.addProperty(
                        "requestedChunks",
                        context.footprint().get("requested_chunk_count").getAsInt());
                result.addProperty("full", context.footprint().get("complete").getAsBoolean());
                return result;
            }
        };
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
