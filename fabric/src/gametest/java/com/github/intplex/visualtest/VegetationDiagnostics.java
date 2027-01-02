package com.github.intplex.visualtest;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonObject;
import com.google.gson.stream.JsonWriter;

import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.tags.BlockTags;

import java.io.IOException;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.zip.GZIPOutputStream;

/** Opt-in placed-plant observations. Only resolvePolicy touches Minecraft registry objects. */
final class VegetationDiagnostics {
    static final String POLICY_VERSION = "vegetation-v1";
    static final String PHASE = "server-post-tick-after-full-v1";
    static final long MAX_COLUMNS = 16_384L, MAX_VOXELS = 4_194_304L;
    static final long MAX_COMPRESSED_BYTES = 64L * 1024 * 1024,
            MAX_DECODED_BYTES = 256L * 1024 * 1024;
    static final List<String> PRECEDENCE =
            List.of("leaves", "woody", "flowers", "saplings", "aquatic-plants", "land-plants");
    private static final Gson GSON = new GsonBuilder().serializeNulls().create();
    private static final Map<String, String> TAG_CATEGORIES =
            Map.of(
                    "minecraft:leaves",
                    "leaves",
                    "minecraft:logs",
                    "woody",
                    "minecraft:flowers",
                    "flowers",
                    "minecraft:saplings",
                    "saplings");
    private static final List<String> AQUATIC =
            ids("kelp", "kelp_plant", "seagrass", "tall_seagrass", "lily_pad", "sea_pickle");
    private static final List<String> LAND =
            ids(
                    "moss_carpet",
                    "pale_moss_carpet",
                    "pale_hanging_moss",
                    "leaf_litter",
                    "short_grass",
                    "tall_grass",
                    "short_dry_grass",
                    "tall_dry_grass",
                    "fern",
                    "large_fern",
                    "dead_bush",
                    "bush",
                    "firefly_bush",
                    "cactus",
                    "cactus_flower",
                    "sugar_cane",
                    "bamboo",
                    "bamboo_sapling",
                    "vine",
                    "glow_lichen",
                    "hanging_roots",
                    "mangrove_roots",
                    "muddy_mangrove_roots",
                    "spore_blossom",
                    "azalea",
                    "flowering_azalea",
                    "brown_mushroom",
                    "red_mushroom",
                    "brown_mushroom_block",
                    "red_mushroom_block",
                    "mushroom_stem",
                    "sweet_berry_bush",
                    "cave_vines",
                    "cave_vines_plant",
                    "weeping_vines",
                    "weeping_vines_plant",
                    "twisting_vines",
                    "twisting_vines_plant",
                    "wheat",
                    "carrots",
                    "potatoes",
                    "beetroots",
                    "cocoa",
                    "melon",
                    "pumpkin",
                    "melon_stem",
                    "attached_melon_stem",
                    "pumpkin_stem",
                    "attached_pumpkin_stem",
                    "torchflower_crop",
                    "pitcher_crop",
                    "nether_wart",
                    "nether_sprouts",
                    "crimson_roots",
                    "warped_roots",
                    "crimson_fungus",
                    "warped_fungus",
                    "nether_wart_block",
                    "warped_wart_block",
                    "pink_petals",
                    "wildflowers",
                    "big_dripleaf",
                    "big_dripleaf_stem",
                    "small_dripleaf",
                    "open_eyeblossom",
                    "closed_eyeblossom");
    private static final List<String> EXCLUDED =
            ids(
                    "air",
                    "cave_air",
                    "void_air",
                    "water",
                    "lava",
                    "snow",
                    "snow_block",
                    "powder_snow",
                    "ice",
                    "packed_ice",
                    "blue_ice",
                    "frosted_ice",
                    "grass_block",
                    "dirt",
                    "coarse_dirt",
                    "rooted_dirt",
                    "podzol",
                    "mycelium",
                    "mud",
                    "packed_mud",
                    "farmland",
                    "dirt_path",
                    "sand",
                    "red_sand",
                    "gravel",
                    "clay",
                    "soul_sand",
                    "soul_soil");

    private VegetationDiagnostics() {}

    record Costs(long columns, long voxels) {}

    record Policy(
            String minecraftVersion,
            List<String> precedence,
            Map<String, List<String>> resolvedBlockIds,
            Map<String, List<String>> tagBlockIds,
            Map<String, List<String>> explicitBlockIds,
            List<String> excludedBlockIds) {
        Policy {
            precedence = List.copyOf(precedence);
            resolvedBlockIds = freeze(resolvedBlockIds);
            tagBlockIds = freeze(tagBlockIds);
            explicitBlockIds = freeze(explicitBlockIds);
            excludedBlockIds = List.copyOf(excludedBlockIds);
        }
    }

    record Category(
            Integer highestY, String highestBlockId, int voxelCount, int waterloggedVoxels) {}

    record Unmatched(int highestY, int voxelCount) {}

    record Column(
            int x,
            int z,
            Integer groundY,
            String groundBlockId,
            boolean unknownGround,
            Integer visibleY,
            String visibleBlockId,
            String biomeId,
            int sampleY,
            Map<String, Category> categories,
            String highestPlantCategory,
            Integer highestPlantY,
            String highestPlantBlockId,
            Integer canopyHeight,
            Integer waterloggedVoxels,
            Map<String, Unmatched> unmatchedCover) {
        Column {
            categories =
                    categories == null
                            ? null
                            : Collections.unmodifiableMap(new LinkedHashMap<>(categories));
            unmatchedCover =
                    unmatchedCover == null
                            ? null
                            : Collections.unmodifiableMap(new TreeMap<>(unmatchedCover));
        }
    }

    record Snapshot(
            RegionBounds bounds,
            int minY,
            int maxYExclusive,
            int tick,
            long gameTime,
            Policy policy,
            List<Column> columns) {
        Snapshot {
            columns = List.copyOf(columns);
        }
    }

    static Costs costs(JsonObject bounds, int minY, int maxY) {
        long width =
                (long) WorldDiagnostics.caveInteger(bounds, "maxXExclusive")
                        - WorldDiagnostics.caveInteger(bounds, "minX");
        long depth =
                (long) WorldDiagnostics.caveInteger(bounds, "maxZExclusive")
                        - WorldDiagnostics.caveInteger(bounds, "minZ");
        long height = (long) maxY - minY;
        if (width <= 0
                || depth <= 0
                || width > 512
                || depth > 512
                || height <= 0
                || height > 4096) {
            throw new IllegalArgumentException("Invalid vegetation bounds or dimension height");
        }
        long columns = Math.multiplyExact(width, depth),
                voxels = Math.multiplyExact(columns, height);
        if (columns > MAX_COLUMNS || voxels > MAX_VOXELS) {
            throw new IllegalArgumentException(
                    "Vegetation capture exceeds column or voxel budget; select a smaller rectangle");
        }
        return new Costs(columns, voxels);
    }

    static Policy resolvePolicy() {
        Map<String, List<String>> tags = new TreeMap<>();
        List<String> exclusions = new ArrayList<>();
        TAG_CATEGORIES.keySet().forEach(tag -> tags.put(tag, new ArrayList<>()));
        for (var block : BuiltInRegistries.BLOCK) {
            var state = block.defaultBlockState();
            String id = BuiltInRegistries.BLOCK.getKey(block).toString();
            if (state.is(BlockTags.LEAVES)) {
                tags.get("minecraft:leaves").add(id);
            }
            if (state.is(BlockTags.LOGS)) {
                tags.get("minecraft:logs").add(id);
            }
            if (state.is(BlockTags.FLOWERS)) {
                tags.get("minecraft:flowers").add(id);
            }
            if (state.is(BlockTags.SAPLINGS)) {
                tags.get("minecraft:saplings").add(id);
            }
            if (state.is(BlockTags.ICE) || state.isAir()) {
                exclusions.add(id);
            }
        }
        return policy(tags, exclusions);
    }

    /** Fixture boundary: resolved tag IDs, without a registry or game bootstrap. */
    static Policy policy(Map<String, List<String>> tags) {
        return policy(tags, List.of());
    }

    static Policy policy(Map<String, List<String>> tags, List<String> extraExclusions) {
        List<String> excluded =
                java.util.stream.Stream.concat(EXCLUDED.stream(), extraExclusions.stream())
                        .distinct()
                        .sorted()
                        .toList();
        Map<String, List<String>> sortedTags = new TreeMap<>(), resolved = new LinkedHashMap<>();
        for (String category : PRECEDENCE) {
            resolved.put(category, List.of());
        }
        for (var entry : TAG_CATEGORIES.entrySet()) {
            List<String> ids =
                    tags.getOrDefault(entry.getKey(), List.of()).stream()
                            .distinct()
                            .sorted()
                            .toList();
            sortedTags.put(entry.getKey(), ids);
            resolved.put(entry.getValue(), ids);
        }
        resolved.put("aquatic-plants", AQUATIC);
        resolved.put("land-plants", LAND);
        resolved.replaceAll((category, values) ->
                values.stream().filter(id -> !excluded.contains(id)).toList());
        return new Policy(
                "1.21.11",
                PRECEDENCE,
                resolved,
                sortedTags,
                Map.of("aquatic-plants", AQUATIC, "land-plants", LAND),
                excluded);
    }

    static final class Accumulator {
        private final Policy policy;
        private final Map<String, Category> categories = new LinkedHashMap<>();
        private final Map<String, Unmatched> unmatched = new TreeMap<>();
        private int waterlogged;
        private String highestCategory, highestBlock;
        private Integer highestY;

        Accumulator(Policy policy) {
            this.policy = policy;
            PRECEDENCE.forEach(
                    category -> categories.put(category, new Category(null, null, 0, 0)));
        }

        /** Called only before the first ground voxel by the descending ColumnScan. */
        void accept(int y, WorldDiagnostics.Traits traits) {
            if (traits.air()
                    || traits.ice()
                    || policy.excludedBlockIds().contains(traits.blockId())) {
                return;
            }
            boolean matched = false;
            for (String category : policy.precedence()) {
                if (!policy.resolvedBlockIds().get(category).contains(traits.blockId())) {
                    continue;
                }
                Category old = categories.get(category);
                categories.put(
                        category,
                        new Category(
                                old.highestY() == null ? y : old.highestY(),
                                old.highestBlockId() == null
                                        ? traits.blockId()
                                        : old.highestBlockId(),
                                old.voxelCount() + 1,
                                old.waterloggedVoxels() + (traits.waterlogged() ? 1 : 0)));
                if (!matched && highestY == null) {
                    highestY = y;
                    highestBlock = traits.blockId();
                    highestCategory = category;
                }
                matched = true;
            }
            if (matched && traits.waterlogged()) {
                waterlogged++;
            }
            if (!matched && traits.cover()) {
                Unmatched old = unmatched.get(traits.blockId());
                unmatched.put(
                        traits.blockId(),
                        new Unmatched(
                                old == null ? y : old.highestY(),
                                old == null ? 1 : old.voxelCount() + 1));
            }
        }

        Column finish(WorldDiagnostics.Column ground) {
            Integer canopy =
                    ground.unknownGround() || categories.get("leaves").highestY() == null
                            ? null
                            : categories.get("leaves").highestY() - ground.groundY();
            return new Column(
                    ground.x(),
                    ground.z(),
                    ground.groundY(),
                    ground.groundBlockId(),
                    ground.unknownGround(),
                    ground.visibleY(),
                    ground.visibleBlockId(),
                    ground.biomeId(),
                    ground.sampleY(),
                    ground.unknownGround() ? null : categories,
                    ground.unknownGround() ? null : highestCategory,
                    ground.unknownGround() ? null : highestY,
                    ground.unknownGround() ? null : highestBlock,
                    canopy,
                    ground.unknownGround() ? null : waterlogged,
                    ground.unknownGround() ? null : unmatched);
        }
    }

    static JsonObject metadata(Snapshot snapshot) {
        JsonObject result = new JsonObject();
        result.addProperty("schemaVersion", 1);
        result.addProperty("kind", "vegetation-evidence");
        result.addProperty("policyVersion", POLICY_VERSION);
        result.addProperty("phase", PHASE);
        result.addProperty("tick", snapshot.tick());
        result.addProperty("gameTime", snapshot.gameTime());
        result.add(
                "blockBounds",
                WorldDiagnostics.caveBounds(
                        snapshot.bounds().toJson().getAsJsonObject("interior")));
        result.addProperty("minY", snapshot.minY());
        result.addProperty("maxYExclusive", snapshot.maxYExclusive());
        result.addProperty("columnCount", snapshot.columns().size());
        result.add("policy", GSON.toJsonTree(snapshot.policy()));
        return result;
    }

    static JsonObject write(Snapshot snapshot, Path run) throws IOException {
        Path output = run.resolve("verification/vegetation/columns.json.gz");
        Files.createDirectories(output.getParent());
        if (Files.exists(output)) {
            throw new IOException("Vegetation columns already exist");
        }
        Path temporary = output.resolveSibling("columns.json.gz.partial");
        JsonObject metadata = metadata(snapshot);
        BoundedStream decoded;
        try (var compressed =
                        new BoundedStream(
                                Files.newOutputStream(temporary, StandardOpenOption.CREATE_NEW),
                                MAX_COMPRESSED_BYTES);
                var gzip = new GZIPOutputStream(compressed)) {
            decoded = new BoundedStream(gzip, MAX_DECODED_BYTES);
            try (var writer =
                    new JsonWriter(new OutputStreamWriter(decoded, StandardCharsets.UTF_8))) {
                writer.beginObject();
                for (var entry : metadata.entrySet()) {
                    if (entry.getKey().equals("kind")) {
                        continue;
                    }
                    writer.name(entry.getKey());
                    GSON.toJson(entry.getValue(), writer);
                }
                writer.name("kind").value("vegetation-columns-v1");
                writer.name("columns").beginArray();
                for (Column column : snapshot.columns()) {
                    GSON.toJson(column, Column.class, writer);
                }
                writer.endArray();
                writer.endObject();
            }
        }
        AtomicFiles.moveReplace(temporary, output);
        JsonObject reference = new JsonObject();
        reference.addProperty("path", "verification/vegetation/columns.json.gz");
        reference.addProperty("sha256", FoundationFiles.sha256(output));
        reference.addProperty("bytes", Files.size(output));
        reference.addProperty("decodedBytes", decoded.count);
        metadata.add("columns", reference);
        return metadata;
    }

    private static List<String> ids(String... names) {
        return java.util.Arrays.stream(names).map(name -> "minecraft:" + name).sorted().toList();
    }

    private static Map<String, List<String>> freeze(Map<String, List<String>> source) {
        Map<String, List<String>> copy = new LinkedHashMap<>();
        source.forEach((key, value) -> copy.put(key, List.copyOf(value)));
        return Collections.unmodifiableMap(copy);
    }

    private static final class BoundedStream extends java.io.FilterOutputStream {
        private final long maximum;
        private long count;

        BoundedStream(OutputStream output, long maximum) {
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
                throw new IOException("Vegetation encoded output exceeds byte budget");
            }
            count += length;
        }
    }
}
