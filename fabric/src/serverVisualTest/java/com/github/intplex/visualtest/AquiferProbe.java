package com.github.intplex.visualtest;

import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.EarthAquiferMode;
import com.github.intplex.earth.terrain.IncompleteEarthChunk;
import com.github.intplex.earth.terrain.SourceInputInventory;
import com.github.intplex.earth.terrain.TerrainService;
import com.google.gson.Gson;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.stream.JsonWriter;

import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.chunk.LevelChunk;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;

import java.io.IOException;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.zip.GZIPOutputStream;

/** Bounded read-only fluid observation. Python owns the paired experiment and attribution. */
final class AquiferProbe implements VerificationSession.Probe {
    static final int MAX_COLUMNS = 16_384;
    static final long MAX_VOXELS = 4_194_304;
    static final long MAX_COMPRESSED_BYTES = 64L * 1024 * 1024,
            MAX_DECODED_BYTES = 256L * 1024 * 1024;
    static final String POLICY = "aquifer-fluid-intervals-v1";
    private final JsonObject request;
    private final SourceInputInventory generationSources;
    private JsonObject generationInventory, modelInventory;
    private Snapshot snapshot;

    AquiferProbe(JsonObject request, SourceInputInventory sources) {
        this.request = request.deepCopy();
        generationSources = sources;
    }

    @Override
    public String id() {
        return "aquifers";
    }

    @Override
    public void beforeWorldLoad(Path run, JsonObject scenario, JsonObject preset) {
        validatePlan(request);
        require(
                generationSources != null,
                "Aquifer generation inventory was not installed before world loading");
    }

    static void validatePlan(JsonObject request) {
        require(
                request.has("aquifers") && request.get("aquifers").isJsonObject(),
                "Aquifer request requires a preflight plan");
        JsonObject plan = request.getAsJsonObject("aquifers"),
                bounds = request.getAsJsonObject("blockBounds");
        require(
                WorldDiagnostics.caveBounds(bounds).equals(plan.getAsJsonObject("blockBounds")),
                "Aquifer preflight interior differs");
        int minY = integer(plan, "minY"), maxY = integer(plan, "maxYExclusive");
        long columns =
                Math.multiplyExact(
                        (long) integer(bounds, "maxXExclusive") - integer(bounds, "minX"),
                        (long) integer(bounds, "maxZExclusive") - integer(bounds, "minZ"));
        long voxels = Math.multiplyExact(columns, (long) maxY - minY);
        require(
                integer(bounds, "minX") < integer(bounds, "maxXExclusive")
                        && integer(bounds, "minZ") < integer(bounds, "maxZExclusive")
                        && columns <= MAX_COLUMNS
                        && minY < maxY
                        && (long) maxY - minY <= 4096
                        && voxels <= MAX_VOXELS,
                "Aquifer snapshot exceeds its column, voxel or dimension budget");
        requireLong(plan, "columnCount", columns);
        requireLong(plan, "voxelCount", voxels);
        JsonObject limits = plan.getAsJsonObject("limits");
        requireLong(limits, "maxColumns", MAX_COLUMNS);
        requireLong(limits, "maxVoxels", MAX_VOXELS);
        requireLong(limits, "maxCompressedBytes", MAX_COMPRESSED_BYTES);
        requireLong(limits, "maxDecodedBytes", MAX_DECODED_BYTES);
    }

    @Override
    public void beforeCapture(VerificationSession.Context context) {
        require(
                generationSources != null && generationInventory == null,
                "Aquifer inventory unavailable or already frozen");
        // Closing first prevents decoder callbacks racing the immutable final inventory.
        generationSources.close();
        generationInventory = generationSources.toJson();
    }

    record State(String fluidId, String blockId, boolean source, int amount, boolean waterlogged) {}

    record Column(
            int x,
            int z,
            int effectiveSolidTopY,
            int terrainY,
            boolean waterDataComplete,
            int[] runs) {
        Column {
            runs = runs.clone();
        }

        @Override
        public int[] runs() {
            return runs.clone();
        }
    }

    record Snapshot(JsonObject metadata, List<State> states, List<Column> columns) {
        Snapshot {
            metadata = metadata.deepCopy();
            states = List.copyOf(states);
            columns = List.copyOf(columns);
        }

        @Override
        public JsonObject metadata() {
            return metadata.deepCopy();
        }
    }

    /** Dry spans are explicit: absent intervals cannot be interpreted as dry cells. */
    static State state(String blockId, String fluidId, boolean empty, boolean source, int amount) {
        if (empty) {
            return new State(null, null, false, 0, false);
        }
        boolean water =
                "minecraft:water".equals(fluidId) || "minecraft:flowing_water".equals(fluidId);
        return new State(
                fluidId, blockId, source, amount, water && !"minecraft:water".equals(blockId));
    }

    @Override
    public JsonObject capture(VerificationSession.Context context) {
        require(
                snapshot == null && generationInventory != null,
                "Aquifer snapshot already run or lacks generation evidence");
        validatePlan(request);
        var level = context.server().overworld();
        require(
                context.server().isSameThread()
                        && context.tick() == context.server().getTickCount()
                        && context.gameTime() == level.getGameTime(),
                "Aquifer clock differs from common phase");
        JsonObject plan = request.getAsJsonObject("aquifers"),
                bounds = request.getAsJsonObject("blockBounds");
        int minY = integer(plan, "minY"), maxY = integer(plan, "maxYExclusive");
        require(
                minY == level.getMinBuildHeight()
                        && maxY == level.getMinBuildHeight() + level.getHeight(),
                "Actual aquifer dimension differs from preflight");
        var generator = (NoiseBasedChunkGenerator) level.getChunkSource().getGenerator();
        var source = (EcoregionBiomeSource) generator.getBiomeSource();
        Map<State, Integer> palette = new LinkedHashMap<>();
        Map<BlockState, State> states = new IdentityHashMap<>();
        List<Column> columns = new ArrayList<>(integer(plan, "columnCount"));
        JsonArray chunks = new JsonArray();
        Map<Long, Boolean> timedChunks = new LinkedHashMap<>();
        BlockPos.MutableBlockPos position = new BlockPos.MutableBlockPos();
        SourceInputInventory modelSources = SourceInputInventory.start("aquifer-model-reference");
        try {
            for (int z = integer(bounds, "minZ"); z < integer(bounds, "maxZExclusive"); z++) {
                for (int x = integer(bounds, "minX"); x < integer(bounds, "maxXExclusive"); x++) {
                    LevelChunk chunk =
                            level.getChunkSource()
                                    .getChunkNow(Math.floorDiv(x, 16), Math.floorDiv(z, 16));
                    require(
                            chunk != null
                                    && chunk.getPersistedStatus() == ChunkStatus.FULL
                                    && !((IncompleteEarthChunk) chunk)
                                            .terrariumExpanded$generationFailed(),
                            "Aquifer column has no successful FULL chunk");
                    if (timedChunks.putIfAbsent(chunk.getPos().toLong(), true) == null) {
                        JsonObject timing = new JsonObject();
                        timing.addProperty("x", chunk.getPos().x);
                        timing.addProperty("z", chunk.getPos().z);
                        timing.addProperty("inhabitedTime", chunk.getInhabitedTime());
                        chunks.add(timing);
                    }
                    var mapped = TerrainService.chunkViewAt(x, z);
                    require(mapped.inBounds(x, z), "Aquifer modeled bed has no Earth coverage");
                    WorldDiagnostics.CaveRuns runs = new WorldDiagnostics.CaveRuns(minY, maxY);
                    for (int y = minY; y < maxY; y++) {
                        BlockState block = chunk.getBlockState(position.set(x, y, z));
                        State observed =
                                states.computeIfAbsent(
                                        block,
                                        value -> {
                                            var fluid = value.getFluidState();
                                            return state(
                                                    BuiltInRegistries.BLOCK
                                                            .getKey(value.getBlock())
                                                            .toString(),
                                                    BuiltInRegistries.FLUID
                                                            .getKey(fluid.getType())
                                                            .toString(),
                                                    fluid.isEmpty(),
                                                    !fluid.isEmpty() && fluid.isSource(),
                                                    fluid.isEmpty() ? 0 : fluid.getAmount());
                                        });
                        Integer index = palette.get(observed);
                        if (index == null) {
                            require(palette.size() < 4096, "Aquifer palette exceeds budget");
                            index = palette.size();
                            palette.put(observed, index);
                        }
                        runs.accept(y, index);
                    }
                    columns.add(
                            new Column(
                                    x,
                                    z,
                                    mapped.effectiveSolidTopY(x, z),
                                    mapped.terrainY(x, z),
                                    mapped.waterDataComplete(),
                                    runs.finish()));
                }
            }
        } finally {
            modelSources.close();
            modelInventory = modelSources.toJson();
        }
        JsonObject metadata = new JsonObject();
        metadata.addProperty("schemaVersion", 1);
        metadata.addProperty("kind", "aquifer-fluid-evidence");
        metadata.addProperty("policyVersion", POLICY);
        metadata.addProperty("phase", VerificationSession.PHASE);
        metadata.addProperty("tick", context.tick());
        metadata.addProperty("gameTime", context.gameTime());
        metadata.add("blockBounds", bounds.deepCopy());
        metadata.add("haloChunks", request.get("haloChunks").deepCopy());
        metadata.addProperty("minY", minY);
        metadata.addProperty("maxYExclusive", maxY);
        metadata.addProperty("columnCount", columns.size());
        metadata.add("voxelCount", plan.get("voxelCount").deepCopy());
        metadata.addProperty(
                "effectiveMode", EarthAquiferMode.from(source.worldgenToggles()).serializedName());
        JsonObject timing = new JsonObject();
        timing.addProperty("extraProbeTicks", 0);
        timing.add("chunks", chunks);
        timing.add("generationCompletedTick", com.google.gson.JsonNull.INSTANCE);
        timing.add("firstFluidTick", com.google.gson.JsonNull.INSTANCE);
        timing.addProperty(
                "uncertainty",
                "Generation and first fluid-tick ages are unobserved. Inhabited time is not fluid age; normal ticks before the common post-FULL phase may differ between worlds.");
        metadata.add("timing", timing);
        metadata.addProperty(
                "sourceScope",
                "Generation inventory freezes before all initial probes; model-reference reads have a separate inventory. Speculative/shared decoder work before the freeze is included conservatively, without per-column attribution.");
        metadata.addProperty(
                "interpretation",
                "Wet cells with aquifers disabled may reflect ocean repair, inland submersion or subsequent flow; the producing stage is unobserved.");
        snapshot = new Snapshot(metadata, new ArrayList<>(palette.keySet()), columns);
        return metadata.deepCopy();
    }

    @Override
    public JsonObject write(Path run, JsonObject captured) throws Exception {
        require(
                snapshot != null && snapshot.metadata().equals(captured),
                "Aquifer metadata changed before encoding");
        JsonObject result = writeSnapshot(run, snapshot);
        Path directory = run.resolve("verification/aquifers");
        Path generation = directory.resolve("source-inventory.json"),
                model = directory.resolve("model-source-inventory.json");
        require(
                !Files.exists(generation) && !Files.exists(model),
                "Aquifer inventories already exist");
        FoundationFiles.writeRecord(generation, generationInventory);
        FoundationFiles.writeRecord(model, modelInventory);
        result.add("sourceInventory", reference(run, generation));
        result.add("modelSourceInventory", reference(run, model));
        snapshot = null;
        return result;
    }

    static JsonObject writeSnapshot(Path run, Snapshot snapshot) throws IOException {
        JsonObject metadata = snapshot.metadata();
        Path output = run.resolve("verification/aquifers/columns.json.gz");
        Files.createDirectories(output.getParent());
        require(!Files.exists(output), "Aquifer columns already exist");
        Path temporary = output.resolveSibling("columns.json.gz.partial");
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
                for (var item : metadata.entrySet()) {
                    if (item.getKey().equals("kind")) {
                        continue;
                    }
                    writer.name(item.getKey());
                    gson.toJson(item.getValue(), writer);
                }
                writer.name("kind").value("aquifer-fluid-columns-v1");
                writer.name("columns").beginArray();
                for (Column column : snapshot.columns) {
                    writer.beginObject();
                    writer.name("x").value(column.x);
                    writer.name("z").value(column.z);
                    writer.name("effectiveSolidTopY").value(column.effectiveSolidTopY);
                    writer.name("terrainY").value(column.terrainY);
                    writer.name("waterDataComplete").value(column.waterDataComplete);
                    writer.name("intervals").beginArray();
                    for (int i = 0; i < column.runs.length; i += 3) {
                        State state = snapshot.states.get(column.runs[i + 2]);
                        writer.beginObject();
                        writer.name("minY").value(column.runs[i]);
                        writer.name("maxYExclusive").value(column.runs[i + 1]);
                        writer.name("fluidId").value(state.fluidId);
                        writer.name("blockId").value(state.blockId);
                        writer.name("source").value(state.source);
                        writer.name("amount").value(state.amount);
                        writer.name("waterlogged").value(state.waterlogged);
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
        JsonObject reference = reference(run, output);
        reference.addProperty("decodedBytes", decoded.count);
        metadata.add("columns", reference);
        return metadata;
    }

    private static JsonObject reference(Path run, Path path) throws IOException {
        JsonObject ref = new JsonObject();
        ref.addProperty("path", run.relativize(path).toString().replace('\\', '/'));
        ref.addProperty("sha256", FoundationFiles.sha256(path));
        ref.addProperty("bytes", Files.size(path));
        return ref;
    }

    private static final class CountingStream extends java.io.FilterOutputStream {
        private final long maximum;
        private long count;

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
        public void write(byte[] values, int offset, int length) throws IOException {
            check(length);
            out.write(values, offset, length);
        }

        private void check(int length) throws IOException {
            if (length < 0 || count > maximum - length) {
                throw new IOException("Aquifer encoded evidence exceeds its byte budget");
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
                "Aquifer preflight differs: " + key);
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
