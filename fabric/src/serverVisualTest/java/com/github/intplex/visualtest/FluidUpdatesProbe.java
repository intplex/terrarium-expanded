package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.IncompleteEarthChunk;
import com.github.intplex.earth.terrain.MappedWaterPolicy;
import com.github.intplex.earth.terrain.TerrainService;
import com.google.gson.Gson;
import com.google.gson.JsonArray;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.stream.JsonWriter;

import net.minecraft.server.MinecraftServer;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.chunk.status.ChunkStatus;

import java.io.IOException;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.zip.GZIPOutputStream;

/** Two immutable endpoints separated only by ordinary Minecraft simulation. */
final class FluidUpdatesProbe implements VerificationSession.Probe {
    static final String POLICY = "fluid-updates-v1";
    static final int MAX_TICKS = 1200, MAX_COLUMNS = 16_384;
    static final long MAX_VOXELS = 1_048_576, MAX_RESIDENT_BYTES = 512L * 1024 * 1024;
    static final long MAX_COMPRESSED_BYTES = 64L * 1024 * 1024,
            MAX_DECODED_BYTES = 256L * 1024 * 1024;
    private final JsonObject request;
    private Map<Long, WorldDiagnostics.FluidModel> model;
    private WorldDiagnostics.TimedFluidSnapshot initial, last;
    private Window window;
    private int initialConnectedPlayers, maxConnectedPlayers;
    private Integer finalConnectedPlayers;
    private List<ChunkPos> chunks = List.of();

    FluidUpdatesProbe(JsonObject request) {
        this.request = request.deepCopy();
    }

    @Override
    public String id() {
        return "fluid-updates";
    }

    int ticks() {
        return integer(request, "fluidTicks");
    }

    @Override
    public void beforeWorldLoad(Path run, JsonObject scenario, JsonObject preset) {
        validatePlan(request);
    }

    static void validatePlan(JsonObject request) {
        int ticks = integer(request, "fluidTicks");
        require(
                ticks >= 1 && ticks <= MAX_TICKS,
                "Fluid interval must be 1..1200 elapsed server ticks");
        require(
                request.has("fluidUpdates") && request.get("fluidUpdates").isJsonObject(),
                "Fluid updates require a preflight plan");
        JsonObject plan = request.getAsJsonObject("fluidUpdates"),
                bounds = request.getAsJsonObject("blockBounds");
        require(
                WorldDiagnostics.caveBounds(bounds).equals(plan.getAsJsonObject("blockBounds")),
                "Fluid preflight interior differs");
        int minY = integer(plan, "minY"), maxY = integer(plan, "maxYExclusive");
        long columns =
                Math.multiplyExact(
                        (long) integer(bounds, "maxXExclusive") - integer(bounds, "minX"),
                        (long) integer(bounds, "maxZExclusive") - integer(bounds, "minZ"));
        long voxels = Math.multiplyExact(columns, (long) maxY - minY),
                memory =
                        Math.multiplyExact(
                                2,
                                Math.addExact(
                                        Math.multiplyExact(voxels, 192),
                                        Math.multiplyExact(columns, 1024)));
        require(
                integer(bounds, "minX") < integer(bounds, "maxXExclusive")
                        && integer(bounds, "minZ") < integer(bounds, "maxZExclusive")
                        && columns <= MAX_COLUMNS
                        && minY < maxY
                        && (long) maxY - minY <= 4096
                        && voxels <= MAX_VOXELS
                        && memory <= MAX_RESIDENT_BYTES,
                "Fluid snapshots exceed the column, voxel, memory or dimension budget");
        requireLong(plan, "columnCount", columns);
        requireLong(plan, "voxelCount", voxels);
        requireLong(plan, "snapshotCount", 2);
        requireLong(plan, "estimatedRetainedBytes", memory);
        requireLong(plan, "haloChunks", integer(request, "haloChunks"));
        requireLong(plan, "tickingTicketRadius", 1);
        requireLong(plan, "additionalFullLoadHaloChunks", 1);
        long halo = integer(request, "haloChunks") + 1L;
        long loadWidth =
                Math.floorDiv(integer(bounds, "maxXExclusive") - 1, 16)
                        - Math.floorDiv(integer(bounds, "minX"), 16)
                        + 1
                        + 2 * halo;
        long loadDepth =
                Math.floorDiv(integer(bounds, "maxZExclusive") - 1, 16)
                        - Math.floorDiv(integer(bounds, "minZ"), 16)
                        + 1
                        + 2 * halo;
        requireLong(plan, "estimatedFullLoadChunks", Math.multiplyExact(loadWidth, loadDepth));
        JsonObject limits = plan.getAsJsonObject("limits");
        requireLong(limits, "maxTicks", MAX_TICKS);
        requireLong(limits, "maxColumns", MAX_COLUMNS);
        requireLong(limits, "maxVoxels", MAX_VOXELS);
        requireLong(limits, "maxCompressedBytes", MAX_COMPRESSED_BYTES);
        requireLong(limits, "maxDecodedBytes", MAX_DECODED_BYTES);
        requireLong(limits, "maxEstimatedRetainedBytes", MAX_RESIDENT_BYTES);
    }

    void chunks(List<ChunkPos> chunks) {
        this.chunks = List.copyOf(chunks);
    }

    boolean ready(MinecraftServer server) {
        return !chunks.isEmpty()
                && eligibility(server).stream().allMatch(c -> c.full && c.blockTicking);
    }

    @Override
    public JsonObject capture(VerificationSession.Context context) {
        require(initial == null, "Fluid initial observation already exists");
        validatePlan(request);
        model = new LinkedHashMap<>();
        var level = context.server().overworld();
        JsonObject bounds = request.getAsJsonObject("blockBounds");
        for (int z = integer(bounds, "minZ"); z < integer(bounds, "maxZExclusive"); z++) {
            for (int x = integer(bounds, "minX"); x < integer(bounds, "maxXExclusive"); x++) {
                var mapped = TerrainService.chunkViewAt(x, z);
                if (!mapped.inBounds(x, z)) {
                    model.put(
                            ChunkPos.asLong(x, z),
                            new WorldDiagnostics.FluidModel(null, null, false));
                } else {
                    int bed = mapped.effectiveSolidTopY(x, z);
                    int inland = mapped.mappedInlandWaterY(x, z);
                    int head =
                            MappedWaterPolicy.mappedWaterSurfaceY(
                                    bed,
                                    level.getSeaLevel(),
                                    mapped.oceanAt(x, z),
                                    inland != MappedWaterPolicy.NO_SURFACE_WATER,
                                    inland);
                    model.put(
                            ChunkPos.asLong(x, z),
                            new WorldDiagnostics.FluidModel(
                                    bed,
                                    head == MappedWaterPolicy.NO_SURFACE_WATER ? null : head,
                                    mapped.waterDataComplete()));
                }
            }
        }
        initialConnectedPlayers = context.server().getPlayerList().getPlayerCount();
        maxConnectedPlayers = initialConnectedPlayers;
        initial =
                WorldDiagnostics.snapshotFluids(
                        context.server(), metadata(context.tick(), context.gameTime()), model);
        window =
                new Window(
                        ticks(), context.tick(), context.gameTime(), eligibility(context.server()));
        return evidence();
    }

    boolean afterTick(MinecraftServer server) {
        require(window != null && last == null, "Fluid interval is not active");
        boolean complete =
                window.observe(
                        server.getTickCount(),
                        server.overworld().getGameTime(),
                        eligibility(server));
        int players = server.getPlayerList().getPlayerCount();
        maxConnectedPlayers = Math.max(maxConnectedPlayers, players);
        if (complete) {
            finalConnectedPlayers = players;
            last =
                    WorldDiagnostics.snapshotFluids(
                            server,
                            metadata(server.getTickCount(), server.overworld().getGameTime()),
                            model);
        }
        return complete;
    }

    private List<Eligibility> eligibility(MinecraftServer server) {
        List<Eligibility> result = new ArrayList<>(chunks.size());
        var source = server.overworld().getChunkSource();
        for (ChunkPos pos : chunks) {
            var chunk = source.getChunkNow(pos.x, pos.z);
            boolean full =
                    chunk != null
                            && chunk.getPersistedStatus() == ChunkStatus.FULL
                            && !((IncompleteEarthChunk) chunk).terrariumExpanded$generationFailed();
            result.add(new Eligibility(pos.x, pos.z, full, source.isPositionTicking(pos.toLong())));
        }
        return result;
    }

    private JsonObject metadata(int tick, long gameTime) {
        JsonObject result = request.getAsJsonObject("fluidUpdates").deepCopy();
        result.remove("limits");
        result.addProperty("schemaVersion", 1);
        result.addProperty("kind", "fluid-update-columns-v1");
        result.addProperty("policyVersion", POLICY);
        result.addProperty("phase", VerificationSession.PHASE);
        result.addProperty("tick", tick);
        result.addProperty("gameTime", gameTime);
        result.add("haloChunks", request.get("haloChunks"));
        return result;
    }

    JsonObject evidence() {
        JsonObject result =
                metadata(
                        initial.metadata().get("tick").getAsInt(),
                        initial.metadata().get("gameTime").getAsLong());
        result.addProperty("kind", "fluid-updates-evidence");
        result.addProperty("requestedTickDelta", ticks());
        result.addProperty(
                "actualTickDelta",
                last == null
                        ? 0
                        : last.metadata().get("tick").getAsInt()
                                - initial.metadata().get("tick").getAsInt());
        result.addProperty("initialTick", initial.metadata().get("tick").getAsInt());
        result.addProperty("initialGameTime", initial.metadata().get("gameTime").getAsLong());
        result.add("finalTick", last == null ? JsonNull.INSTANCE : last.metadata().get("tick"));
        result.add(
                "finalGameTime",
                last == null ? JsonNull.INSTANCE : last.metadata().get("gameTime"));
        result.add("coverage", window.coverage());
        result.addProperty("initialConnectedPlayers", initialConnectedPlayers);
        result.addProperty("maxConnectedPlayers", maxConnectedPlayers);
        result.add(
                "finalConnectedPlayers",
                finalConnectedPlayers == null
                        ? JsonNull.INSTANCE
                        : new com.google.gson.JsonPrimitive(finalConnectedPlayers));
        result.addProperty(
                "ticketPolicy",
                "Own FORCED radius-one block-ticking tickets, distinct from generation radius-zero FULL tickets; one additional FULL load halo, released on completion/failure or SERVER_STOPPING.");
        result.addProperty(
                "clockPolicy",
                "Elapsed ordinary server ticks, endpoint capture at SERVER_POST; scheduled fluids may execute zero or multiple updates. Initial flow age is unobserved.");
        result.addProperty(
                "interpretation",
                "Endpoint differences do not establish sequence, cause, equilibrium or absence of transient flow.");
        return result;
    }

    @Override
    public JsonObject write(Path run, JsonObject captured) throws IOException {
        JsonObject result = evidence(), snapshots = new JsonObject();
        result.add("snapshots", snapshots);
        if (initial != null) {
            snapshots.add("initial", writeSnapshot(run, "initial", initial));
        }
        if (last != null) {
            snapshots.add("final", writeSnapshot(run, "final", last));
        }
        initial = null;
        last = null;
        model = null;
        return result;
    }

    static JsonObject writeSnapshot(
            Path run, String name, WorldDiagnostics.TimedFluidSnapshot snapshot)
            throws IOException {
        require(List.of("initial", "final").contains(name), "Invalid fluid endpoint name");
        Path output = run.resolve("verification/fluid-updates/" + name + ".json.gz");
        Files.createDirectories(output.getParent());
        require(!Files.exists(output), "Fluid endpoint already exists");
        Path temporary = output.resolveSibling(name + ".json.gz.partial");
        CountingStream decoded;
        Gson gson = new Gson();
        try (var compressed =
                        new CountingStream(
                                Files.newOutputStream(temporary, StandardOpenOption.CREATE_NEW),
                                MAX_COMPRESSED_BYTES);
                var gzip = new GZIPOutputStream(compressed)) {
            decoded = new CountingStream(gzip, MAX_DECODED_BYTES);
            try (var writer =
                    new JsonWriter(new OutputStreamWriter(decoded, StandardCharsets.UTF_8))) {
                writer.setSerializeNulls(true);
                writer.beginObject();
                for (var item : snapshot.metadata().entrySet()) {
                    writer.name(item.getKey());
                    gson.toJson(item.getValue(), writer);
                }
                writer.name("columns").beginArray();
                for (var column : snapshot.columns()) {
                    writer.beginObject();
                    writer.name("x").value(column.x());
                    writer.name("z").value(column.z());
                    writer.name("effectiveSolidTopY").value(column.effectiveSolidTopY());
                    writer.name("mappedWaterSurfaceY").value(column.mappedWaterSurfaceY());
                    writer.name("waterDataComplete").value(column.waterDataComplete());
                    writer.name("intervals").beginArray();
                    int[] runs = column.runs();
                    for (int i = 0; i < runs.length; i += 3) {
                        var state = snapshot.states().get(runs[i + 2]);
                        writer.beginObject();
                        writer.name("minY").value(runs[i]);
                        writer.name("maxYExclusive").value(runs[i + 1]);
                        writer.name("fluidId").value(state.fluidId());
                        writer.name("blockId").value(state.blockId());
                        writer.name("source").value(state.source());
                        writer.name("amount").value(state.amount());
                        writer.name("waterlogged").value(state.waterlogged());
                        writer.name("falling").value(state.falling());
                        writer.endObject();
                    }
                    writer.endArray();
                    writer.endObject();
                }
                writer.endArray();
                writer.endObject();
            }
        }
        AtomicFiles.moveReplace(temporary, output);
        JsonObject reference = new JsonObject();
        reference.addProperty("path", run.relativize(output).toString().replace('\\', '/'));
        reference.addProperty("sha256", FoundationFiles.sha256(output));
        reference.addProperty("bytes", Files.size(output));
        reference.addProperty("decodedBytes", decoded.count);
        return reference;
    }

    record Eligibility(int x, int z, boolean full, boolean blockTicking) {}

    /**
     * Pure clock/coverage accounting; a missed callback is a failed interval, never a rounded
     * duration.
     */
    static final class Window {
        private final int requested, firstTick;
        private final long firstGameTime;
        private int lastTick;
        private final Map<Long, ChunkCoverage> chunks = new LinkedHashMap<>();

        Window(int requested, int tick, long gameTime, List<Eligibility> eligibility) {
            require(
                    requested > 0 && requested <= MAX_TICKS && !eligibility.isEmpty(),
                    "Invalid fluid window");
            this.requested = requested;
            firstTick = tick;
            lastTick = tick;
            firstGameTime = gameTime;
            for (Eligibility item : eligibility) {
                require(
                        chunks.put(key(item.x, item.z), new ChunkCoverage(item.x, item.z)) == null,
                        "Duplicate fluid coverage chunk");
            }
            record(tick, eligibility);
        }

        boolean observe(int tick, long gameTime, List<Eligibility> eligibility) {
            require((long) tick - lastTick == 1, "Missed fluid server tick callback");
            require(
                    (long) tick - firstTick <= requested,
                    "Fluid interval exceeded requested server ticks");
            require(
                    gameTime - firstGameTime == (long) tick - firstTick,
                    "Fluid game time did not advance with ordinary server ticks");
            record(tick, eligibility);
            lastTick = tick;
            return tick - firstTick == requested;
        }

        private void record(int tick, List<Eligibility> eligibility) {
            require(eligibility.size() == chunks.size(), "Fluid coverage footprint changed");
            java.util.Set<Long> seen = new java.util.HashSet<>();
            for (Eligibility item : eligibility) {
                long key = key(item.x, item.z);
                require(
                        seen.add(key) && chunks.containsKey(key),
                        "Fluid coverage footprint changed");
                ChunkCoverage coverage = chunks.get(key);
                coverage.observed++;
                coverage.full &= item.full;
                coverage.blockTicking &= item.blockTicking;
                if (!item.full || !item.blockTicking) {
                    coverage.interrupted.add(tick);
                }
            }
        }

        JsonObject coverage() {
            JsonObject result = new JsonObject();
            JsonArray entries = new JsonArray();
            result.add("chunks", entries);
            for (ChunkCoverage value : chunks.values()) {
                JsonObject entry = new JsonObject();
                entry.addProperty("x", value.x);
                entry.addProperty("z", value.z);
                entry.addProperty("observedTicks", value.observed);
                entry.addProperty("fullThroughout", value.full);
                entry.addProperty("blockTickingThroughout", value.blockTicking);
                entry.addProperty(
                        "complete",
                        value.observed == requested + 1 && value.full && value.blockTicking);
                JsonArray interruptions = new JsonArray();
                value.interrupted.forEach(interruptions::add);
                entry.add("interruptedTicks", interruptions);
                entries.add(entry);
            }
            result.addProperty("expectedObservedTicks", requested + 1);
            return result;
        }

        private static long key(int x, int z) {
            return (x & 0xffffffffL) | ((long) z << 32);
        }
    }

    private static final class ChunkCoverage {
        final int x, z;
        int observed;
        boolean full = true, blockTicking = true;
        final List<Integer> interrupted = new ArrayList<>();

        ChunkCoverage(int x, int z) {
            this.x = x;
            this.z = z;
        }
    }

    private static final class CountingStream extends java.io.FilterOutputStream {
        final long maximum;
        long count;

        CountingStream(OutputStream output, long maximum) {
            super(output);
            this.maximum = maximum;
        }

        @Override
        public void write(int value) throws IOException {
            check(1);
            out.write(value);
        }

        @Override
        public void write(byte[] bytes, int offset, int length) throws IOException {
            check(length);
            out.write(bytes, offset, length);
        }

        private void check(int length) throws IOException {
            if (length < 0 || count > maximum - length) {
                throw new IOException("Fluid endpoint exceeds byte budget");
            }
            count += length;
        }
    }

    private static int integer(JsonObject object, String key) {
        return WorldDiagnostics.caveInteger(object, key);
    }

    private static void requireLong(JsonObject object, String key, long expected) {
        require(
                object != null
                        && object.has(key)
                        && object.get(key).getAsBigDecimal().longValueExact() == expected,
                "Fluid preflight differs: " + key);
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
