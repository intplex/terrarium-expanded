package com.github.intplex.visualtest;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.stream.JsonWriter;

import java.io.IOException;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.List;
import java.util.zip.GZIPOutputStream;

/** Immutable full-height block observations; encoding never reads a Minecraft world. */
final class WaterPlacementDiagnostics {
    static final String POLICY = "water-placement-v1",
            MODEL_PHASE = "water-placement-model-reference-v1";
    static final String CANDIDATE_POLICY = "mapped-water-band-v1";
    static final int MAX_COLUMNS = 16_384;
    static final long MAX_VOXELS = 1_048_576, MAX_RESIDENT_BYTES = 512L * 1024 * 1024;
    static final long MAX_COMPRESSED_BYTES = 64L * 1024 * 1024,
            MAX_DECODED_BYTES = 256L * 1024 * 1024;
    private static final Gson GSON = new GsonBuilder().serializeNulls().create();

    private WaterPlacementDiagnostics() {}

    /** Aquatic plants can contain water without a WATERLOGGED property. */
    static boolean waterlogged(net.minecraft.world.level.block.state.BlockState block) {
        var property =
                net.minecraft.world.level.block.state.properties.BlockStateProperties.WATERLOGGED;
        return block.hasProperty(property) && block.getValue(property);
    }

    record Costs(long columns, long voxels, long estimatedRetainedBytes) {}

    static Costs costs(JsonObject bounds, int minY, int maxY) {
        long width =
                (long) WorldDiagnostics.caveInteger(bounds, "maxXExclusive")
                        - WorldDiagnostics.caveInteger(bounds, "minX");
        long depth =
                (long) WorldDiagnostics.caveInteger(bounds, "maxZExclusive")
                        - WorldDiagnostics.caveInteger(bounds, "minZ");
        long height = (long) maxY - minY;
        require(
                width > 0 && depth > 0 && height > 0 && height <= 4096,
                "Water placement bounds or dimension are invalid");
        long columns = Math.multiplyExact(width, depth),
                voxels = Math.multiplyExact(columns, height);
        long memory =
                Math.addExact(Math.multiplyExact(voxels, 192), Math.multiplyExact(columns, 2048));
        require(
                columns <= MAX_COLUMNS && voxels <= MAX_VOXELS && memory <= MAX_RESIDENT_BYTES,
                "Water placement exceeds column, voxel or memory budget");
        return new Costs(columns, voxels, memory);
    }

    /**
     * The surface candidate comes from the shared production policy, rather than ocean
     * classification alone.
     */
    static JsonObject mapped(TerrainInvestigationEvidence.MappedColumn column, int minY, int maxY) {
        JsonObject result = GSON.toJsonTree(column).getAsJsonObject();
        Integer head = column.mappedWaterSurfaceY();
        long low = Math.max((long) minY, (long) column.effectiveSolidTopY() + 1);
        long high = head == null ? low : Math.min((long) maxY, (long) head + 1);
        boolean candidate = head != null && low < high;
        result.addProperty("candidatePolicy", CANDIDATE_POLICY);
        result.add("candidateMinY", candidate ? GSON.toJsonTree((int) low) : JsonNull.INSTANCE);
        result.add(
                "candidateMaxYExclusive",
                candidate ? GSON.toJsonTree((int) high) : JsonNull.INSTANCE);
        return result;
    }

    record State(
            String blockId,
            String state,
            String fluidId,
            boolean source,
            int amount,
            boolean waterlogged,
            Boolean falling,
            boolean air,
            boolean ice,
            Boolean upperFaceFull,
            Boolean collisionFull) {}

    record Column(
            int x,
            int z,
            JsonObject mapped,
            String modelReferenceError,
            WorldDiagnostics.Column observed,
            JsonObject mappedBed,
            JsonObject belowMappedBed,
            int[] runs) {
        Column {
            mapped = mapped == null ? null : mapped.deepCopy();
            mappedBed = copy(mappedBed);
            belowMappedBed = copy(belowMappedBed);
            runs = runs.clone();
        }

        @Override
        public JsonObject mapped() {
            return copy(mapped);
        }

        @Override
        public JsonObject mappedBed() {
            return copy(mappedBed);
        }

        @Override
        public JsonObject belowMappedBed() {
            return copy(belowMappedBed);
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

    private static JsonObject copy(JsonObject value) {
        return value == null ? null : value.deepCopy();
    }

    static JsonObject bed(int y, State state) {
        JsonObject result = GSON.toJsonTree(state).getAsJsonObject();
        result.addProperty("y", y);
        return result;
    }

    static JsonObject write(Path run, Snapshot snapshot) throws IOException {
        JsonObject metadata = snapshot.metadata();
        Path output = run.resolve("verification/water-placement/columns.json.gz");
        Files.createDirectories(output.getParent());
        require(!Files.exists(output), "Water-placement columns already exist");
        Path temporary = output.resolveSibling("columns.json.gz.partial");
        CountingStream decoded;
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
                    GSON.toJson(item.getValue(), writer);
                }
                writer.name("kind").value("water-placement-columns-v1");
                writer.name("columns").beginArray();
                for (var column : snapshot.columns()) {
                    writer.beginObject();
                    writer.name("x").value(column.x());
                    writer.name("z").value(column.z());
                    writer.name("mapped");
                    GSON.toJson(column.mapped(), writer);
                    writer.name("modelReferenceError").value(column.modelReferenceError());
                    writer.name("observed");
                    GSON.toJson(GSON.toJsonTree(column.observed()), writer);
                    writer.name("mappedBed");
                    GSON.toJson(column.mappedBed(), writer);
                    writer.name("belowMappedBed");
                    GSON.toJson(column.belowMappedBed(), writer);
                    writer.name("intervals").beginArray();
                    int[] runs = column.runs();
                    for (int i = 0; i < runs.length; i += 3) {
                        JsonObject state =
                                GSON.toJsonTree(snapshot.states().get(runs[i + 2]))
                                        .getAsJsonObject();
                        state.addProperty("minY", runs[i]);
                        state.addProperty("maxYExclusive", runs[i + 1]);
                        GSON.toJson(state, writer);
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

    static JsonObject reference(Path run, Path file) throws IOException {
        JsonObject result = new JsonObject();
        result.addProperty("path", run.relativize(file).toString().replace('\\', '/'));
        result.addProperty("sha256", FoundationFiles.sha256(file));
        result.addProperty("bytes", Files.size(file));
        return result;
    }

    static final class CountingStream extends OutputStream {
        private final OutputStream target;
        private final long maximum;
        long count;

        CountingStream(OutputStream target, long maximum) {
            this.target = target;
            this.maximum = maximum;
        }

        @Override
        public void write(int value) throws IOException {
            reserve(1);
            target.write(value);
        }

        @Override
        public void write(byte[] value, int offset, int length) throws IOException {
            reserve(length);
            target.write(value, offset, length);
        }

        private void reserve(int length) throws IOException {
            count = Math.addExact(count, length);
            if (count > maximum) {
                throw new IOException("Water-placement encoding exceeded its byte budget");
            }
        }

        @Override
        public void flush() throws IOException {
            target.flush();
        }

        @Override
        public void close() throws IOException {
            target.close();
        }
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
