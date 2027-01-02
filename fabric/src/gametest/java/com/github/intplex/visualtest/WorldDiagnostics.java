package com.github.intplex.visualtest;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.stream.JsonWriter;

import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.tags.BiomeTags;
import net.minecraft.tags.BlockTags;
import net.minecraft.tags.FluidTags;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.chunk.LevelChunk;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.material.FlowingFluid;

import java.awt.Color;
import java.awt.Graphics2D;
import java.awt.image.BufferedImage;
import java.io.IOException;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.zip.GZIPOutputStream;

import javax.imageio.ImageIO;

/**
 * Generated-state observations. Only snapshot touches Minecraft; write consumes owned immutable
 * values.
 */
final class WorldDiagnostics {
    static final String EXTRACTION_VERSION = "generated-columns-v2";
    static final String PALETTE_VERSION = BiomePalette.VERSION;
    private static final Gson GSON = new GsonBuilder().serializeNulls().create();
    static final int AIR = 0, SOLID = 1, WATER = 2, LAVA = 3, OTHER_FLUID = 4, COVER = 5;
    private static final int[] MASK_COLORS = {
        0xffeeeeee, 0xff373737, 0xff2379dc, 0xffff7020, 0xffb44fd3, 0xff6a9c48
    };

    private WorldDiagnostics() {}

    /** No Minecraft object or mutable JSON object escapes this snapshot. */
    static final class Snapshot {
        private final RegionBounds bounds;
        private final int minY, maxY, serverTick;
        private final long gameTime, snapshotMillis;
        private final List<Column> columns;
        private final Map<Integer, byte[]> caveSlices;
        private final byte[] section;
        private final List<Structure> structures;

        Snapshot(
                RegionBounds bounds,
                int minY,
                int maxY,
                int serverTick,
                long gameTime,
                long snapshotMillis,
                List<Column> columns,
                Map<Integer, byte[]> slices,
                byte[] section,
                List<Structure> structures) {
            this.bounds = bounds;
            this.minY = minY;
            this.maxY = maxY;
            this.serverTick = serverTick;
            this.gameTime = gameTime;
            this.snapshotMillis = snapshotMillis;
            this.columns = List.copyOf(columns);
            this.caveSlices = Map.copyOf(slices);
            this.section = section;
            this.structures = List.copyOf(structures);
        }
    }

    record Traits(
            String blockId,
            String fluidId,
            boolean air,
            boolean cover,
            boolean ground,
            boolean water,
            boolean ice,
            boolean waterlogged,
            boolean source,
            int amount) {
        int mask() {
            return air
                    ? AIR
                    : water
                            ? WATER
                            : "minecraft:lava".equals(fluidId)
                                            || "minecraft:flowing_lava".equals(fluidId)
                                    ? LAVA
                                    : fluidId != null ? OTHER_FLUID : ground ? SOLID : COVER;
        }
    }

    record FluidInterval(
            int minY,
            int maxYExclusive,
            String blockId,
            String fluidId,
            boolean source,
            int amount,
            boolean waterlogged) {}

    /**
     * Timed endpoint states retain dry blocks and the falling property independently of rendered
     * height.
     */
    record TimedFluidState(
            String blockId,
            String fluidId,
            boolean source,
            int amount,
            boolean waterlogged,
            Boolean falling) {}

    record TimedFluidColumn(
            int x,
            int z,
            Integer effectiveSolidTopY,
            Integer mappedWaterSurfaceY,
            boolean waterDataComplete,
            int[] runs) {
        TimedFluidColumn {
            runs = runs.clone();
        }

        @Override
        public int[] runs() {
            return runs.clone();
        }
    }

    record TimedFluidSnapshot(
            JsonObject metadata, List<TimedFluidState> states, List<TimedFluidColumn> columns) {
        TimedFluidSnapshot {
            metadata = metadata.deepCopy();
            states = List.copyOf(states);
            columns = List.copyOf(columns);
        }

        @Override
        public JsonObject metadata() {
            return metadata.deepCopy();
        }
    }

    record FluidModel(
            Integer effectiveSolidTopY, Integer mappedWaterSurfaceY, boolean waterDataComplete) {}

    /** A single end-of-tick observation, using the established descending-column surface policy. */
    static WaterPlacementDiagnostics.Snapshot snapshotWaterPlacement(
            net.minecraft.server.MinecraftServer server, JsonObject metadata, JsonObject region) {
        var level = server.overworld();
        if (!server.isSameThread()
                || server.getTickCount() != metadata.get("tick").getAsInt()
                || level.getGameTime() != metadata.get("gameTime").getAsLong()) {
            throw new IllegalStateException(
                    "Water-placement clock differs from common observation phase");
        }
        int minY = caveInteger(metadata, "minY"), maxY = caveInteger(metadata, "maxYExclusive");
        if (minY != level.getMinY() || maxY != level.getMinY() + level.getHeight()) {
            throw new IllegalArgumentException(
                    "Actual water-placement dimension differs from preflight");
        }
        JsonObject bounds = metadata.getAsJsonObject("blockBounds");
        var costs = WaterPlacementDiagnostics.costs(bounds, minY, maxY);
        var generator =
                (net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator)
                        level.getChunkSource().getGenerator();
        var profile =
                ((com.github.intplex.earth.biome.EcoregionBiomeSource) generator.getBiomeSource())
                        .generationProfile();
        boolean inland =
                com.github.intplex.earth.terrain.InlandWaterChunkPostProcessor.shouldProcess(
                        generator);
        List<WaterPlacementDiagnostics.Column> columns = new ArrayList<>((int) costs.columns());
        Map<WaterPlacementDiagnostics.State, Integer> palette = new LinkedHashMap<>();
        Map<BlockState, Traits> traitsCache = new IdentityHashMap<>();
        var collisionView = new CaveBlockView(level, region.getAsJsonObject("halo"));
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        for (int z = caveInteger(bounds, "minZ"); z < caveInteger(bounds, "maxZExclusive"); z++) {
            for (int x = caveInteger(bounds, "minX");
                    x < caveInteger(bounds, "maxXExclusive");
                    x++) {
                LevelChunk chunk =
                        level.getChunkSource()
                                .getChunkNow(Math.floorDiv(x, 16), Math.floorDiv(z, 16));
                requireFull(chunk, x, z);
                JsonObject mapped = null;
                String modelError = null;
                try {
                    var view = com.github.intplex.earth.terrain.TerrainService.chunkViewAt(x, z);
                    var reference =
                            TerrainInvestigationEvidence.mappedColumn(
                                    view, x, z, inland, profile.seaLevel(), minY, maxY);
                    mapped = WaterPlacementDiagnostics.mapped(reference, minY, maxY);
                    mapped.addProperty("inlandWaterEnabled", view.inlandWaterEnabled());
                    mapped.addProperty(
                            "sourceWaterDataAvailable", view.sourceWaterDataAvailableAt(x, z));
                    mapped.addProperty("sourceWaterPixelKnown", view.sourceWaterPixelKnownAt(x, z));
                } catch (RuntimeException unavailable) {
                    modelError = unavailable.getClass().getSimpleName();
                }
                WaterPlacementDiagnostics.State[] states =
                        new WaterPlacementDiagnostics.State[maxY - minY];
                Traits[] traits = new Traits[maxY - minY];
                CaveRuns runs = new CaveRuns(minY, maxY);
                for (int y = minY; y < maxY; y++) {
                    BlockState block = chunk.getBlockState(pos.set(x, y, z));
                    Traits t = traitsCache.computeIfAbsent(block, WorldDiagnostics::traits);
                    Boolean upperFace = null, collisionFull = null;
                    try {
                        var shape = block.getCollisionShape(collisionView, pos);
                        collisionFull = Block.isShapeFullBlock(shape);
                        upperFace = Block.isFaceFull(shape, net.minecraft.core.Direction.UP);
                    } catch (RuntimeException unknownNeighbour) {
                        /* Unknown support stays nullable. */
                    }
                    var fluid = block.getFluidState();
                    var state =
                            new WaterPlacementDiagnostics.State(
                                    t.blockId(),
                                    block.toString(),
                                    t.fluidId(),
                                    t.source(),
                                    t.amount(),
                                    WaterPlacementDiagnostics.waterlogged(block),
                                    fluid.hasProperty(FlowingFluid.FALLING)
                                            ? fluid.getValue(FlowingFluid.FALLING)
                                            : null,
                                    t.air(),
                                    t.ice(),
                                    upperFace,
                                    collisionFull);
                    Integer index = palette.get(state);
                    if (index == null) {
                        if (palette.size() >= 4096 || state.state().length() > 4096) {
                            throw new IllegalArgumentException(
                                    "Water-placement palette exceeds budget");
                        }
                        index = palette.size();
                        palette.put(state, index);
                    }
                    states[y - minY] = state;
                    traits[y - minY] = t;
                    runs.accept(y, index);
                }
                ColumnScan scan = new ColumnScan(minY, maxY);
                for (int y = maxY - 1; y >= minY; y--) {
                    scan.accept(y, traits[y - minY]);
                }
                int sampleY = scan.sampleY();
                var biome =
                        chunk.getNoiseBiome(
                                Math.floorDiv(x, 4),
                                Math.floorDiv(sampleY, 4),
                                Math.floorDiv(z, 4));
                String biomeId =
                        biome.unwrapKey()
                                .orElseThrow(() ->
                                        new IllegalStateException("Unregistered generated biome"))
                                .identifier()
                                .toString();
                Column observed =
                        scan.finish(
                                x,
                                z,
                                biomeId,
                                sampleY,
                                biome.is(BiomeTags.HAS_OCEAN_MONUMENT),
                                biome.is(BiomeTags.IS_OCEAN));
                JsonObject bed = null, below = null;
                if (mapped != null) {
                    int y = mapped.get("effectiveSolidTopY").getAsInt();
                    if (y >= minY && y < maxY) {
                        bed = WaterPlacementDiagnostics.bed(y, states[y - minY]);
                    }
                    if ((long) y - 1 >= minY && (long) y - 1 < maxY) {
                        below = WaterPlacementDiagnostics.bed(y - 1, states[y - 1 - minY]);
                    }
                }
                columns.add(
                        new WaterPlacementDiagnostics.Column(
                                x, z, mapped, modelError, observed, bed, below, runs.finish()));
            }
        }
        return new WaterPlacementDiagnostics.Snapshot(
                metadata, new ArrayList<>(palette.keySet()), columns);
    }

    static TimedFluidState timedFluidState(
            String blockId,
            String fluidId,
            boolean empty,
            boolean source,
            int amount,
            Boolean falling) {
        boolean water =
                "minecraft:water".equals(fluidId) || "minecraft:flowing_water".equals(fluidId);
        return new TimedFluidState(
                blockId,
                empty ? null : fluidId,
                !empty && source,
                empty ? 0 : amount,
                !empty && water && !"minecraft:water".equals(blockId),
                empty ? null : falling);
    }

    /** Only this method reads blocks. Both endpoints use the same frozen mapped-band references. */
    static TimedFluidSnapshot snapshotFluids(
            net.minecraft.server.MinecraftServer server,
            JsonObject metadata,
            Map<Long, FluidModel> model) {
        var level = server.overworld();
        if (!server.isSameThread()
                || server.getTickCount() != metadata.get("tick").getAsInt()
                || level.getGameTime() != metadata.get("gameTime").getAsLong()) {
            throw new IllegalStateException("Fluid snapshot differs from common server phase");
        }
        int minY = metadata.get("minY").getAsInt(), maxY = metadata.get("maxYExclusive").getAsInt();
        if (minY != level.getMinY() || maxY != level.getMinY() + level.getHeight()) {
            throw new IllegalArgumentException("Actual fluid dimension differs from preflight");
        }
        JsonObject bounds = metadata.getAsJsonObject("blockBounds");
        Map<TimedFluidState, Integer> palette = new LinkedHashMap<>();
        Map<BlockState, TimedFluidState> stateCache = new IdentityHashMap<>();
        List<TimedFluidColumn> columns = new ArrayList<>(metadata.get("columnCount").getAsInt());
        BlockPos.MutableBlockPos position = new BlockPos.MutableBlockPos();
        for (int z = caveInteger(bounds, "minZ"); z < caveInteger(bounds, "maxZExclusive"); z++) {
            for (int x = caveInteger(bounds, "minX");
                    x < caveInteger(bounds, "maxXExclusive");
                    x++) {
                LevelChunk chunk =
                        level.getChunkSource()
                                .getChunkNow(Math.floorDiv(x, 16), Math.floorDiv(z, 16));
                requireFull(chunk, x, z);
                CaveRuns runs = new CaveRuns(minY, maxY);
                for (int y = minY; y < maxY; y++) {
                    BlockState block = chunk.getBlockState(position.set(x, y, z));
                    TimedFluidState state =
                            stateCache.computeIfAbsent(
                                    block,
                                    value -> {
                                        var fluid = value.getFluidState();
                                        return timedFluidState(
                                                BuiltInRegistries.BLOCK
                                                        .getKey(value.getBlock())
                                                        .toString(),
                                                BuiltInRegistries.FLUID
                                                        .getKey(fluid.getType())
                                                        .toString(),
                                                fluid.isEmpty(),
                                                !fluid.isEmpty() && fluid.isSource(),
                                                fluid.isEmpty() ? 0 : fluid.getAmount(),
                                                fluid.hasProperty(FlowingFluid.FALLING)
                                                        ? fluid.getValue(FlowingFluid.FALLING)
                                                        : null);
                                    });
                    Integer index = palette.get(state);
                    if (index == null) {
                        if (palette.size() >= 4096) {
                            throw new IllegalArgumentException("Fluid palette exceeds budget");
                        }
                        index = palette.size();
                        palette.put(state, index);
                    }
                    runs.accept(y, index);
                }
                FluidModel reference = model.get(net.minecraft.world.level.ChunkPos.asLong(x, z));
                if (reference == null) {
                    throw new IllegalArgumentException("Fluid model reference is missing");
                }
                columns.add(
                        new TimedFluidColumn(
                                x,
                                z,
                                reference.effectiveSolidTopY(),
                                reference.mappedWaterSurfaceY(),
                                reference.waterDataComplete(),
                                runs.finish()));
            }
        }
        return new TimedFluidSnapshot(metadata, new ArrayList<>(palette.keySet()), columns);
    }

    record Column(
            int x,
            int z,
            Integer visibleY,
            String visibleBlockId,
            boolean visibleHasFluid,
            Integer groundY,
            String groundBlockId,
            boolean unknownGround,
            String surfaceWater,
            Integer waterTopY,
            Boolean waterSource,
            Integer waterAmount,
            Integer iceY,
            Integer waterRunBottomY,
            Integer waterFloorY,
            Integer waterDepthVoxels,
            int floorAirGaps,
            int floorOtherFluidVoxels,
            int floorWaterloggedVoxels,
            String biomeId,
            int sampleY,
            boolean oceanMonumentBiomeEligible,
            boolean oceanBiome,
            boolean treeCover,
            List<FluidInterval> fluidIntervals) {}

    record Box(
            int minX,
            int minY,
            int minZ,
            int maxXInclusive,
            int maxYInclusive,
            int maxZInclusive) {}

    record Structure(
            String id,
            int startChunkX,
            int startChunkZ,
            Box bounds,
            boolean intersectsInterior,
            boolean startInsideInterior) {}

    /** Must run through the official server context while completed chunks retain tickets. */
    static Snapshot snapshot(ServerLevel level, RegionBounds bounds) {
        if (!level.getServer().isSameThread()) {
            throw new IllegalStateException("Diagnostic snapshot requires server thread");
        }
        Instant started = Instant.now();
        int minY = level.getMinY(), maxY = minY + level.getHeight();
        int width = bounds.maxXExclusive() - bounds.minX(),
                depth = bounds.maxZExclusive() - bounds.minZ();
        List<Column> columns = new ArrayList<>(width * depth);
        Map<Integer, byte[]> slices = new LinkedHashMap<>();
        for (int y : new int[] {-32, 0, 32, 62}) {
            if (y >= minY && y < maxY) {
                slices.put(y, new byte[width * depth]);
            }
        }
        if (slices.isEmpty()) {
            slices.put(minY, new byte[width * depth]);
        }
        byte[] section = new byte[width * (maxY - minY)];
        int sectionZ = bounds.minZ() + depth / 2;
        Map<BlockState, Traits> traitsCache = new IdentityHashMap<>();
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        for (int z = bounds.minZ(); z < bounds.maxZExclusive(); z++) {
            for (int x = bounds.minX(); x < bounds.maxXExclusive(); x++) {
                LevelChunk chunk =
                        level.getChunkSource()
                                .getChunkNow(Math.floorDiv(x, 16), Math.floorDiv(z, 16));
                requireFull(chunk, x, z);
                ColumnScan scan = new ColumnScan(minY, maxY);
                int pixel = (z - bounds.minZ()) * width + x - bounds.minX();
                for (int y = maxY - 1; y >= minY; y--) {
                    BlockState state = chunk.getBlockState(pos.set(x, y, z));
                    Traits traits = traitsCache.computeIfAbsent(state, WorldDiagnostics::traits);
                    scan.accept(y, traits);
                    byte[] slice =
                            y == -32
                                            || y == 0
                                            || y == 32
                                            || y == 62
                                            || slices.size() == 1 && y == minY
                                    ? slices.get(y)
                                    : null;
                    if (slice != null) {
                        slice[pixel] = (byte) traits.mask();
                    }
                    if (z == sectionZ) {
                        section[(maxY - 1 - y) * width + x - bounds.minX()] = (byte) traits.mask();
                    }
                }
                int sampleY = scan.sampleY();
                var biome =
                        chunk.getNoiseBiome(
                                Math.floorDiv(x, 4),
                                Math.floorDiv(sampleY, 4),
                                Math.floorDiv(z, 4));
                String biomeId =
                        biome.unwrapKey()
                                .orElseThrow(() ->
                                        new IllegalStateException("Unregistered generated biome"))
                                .identifier()
                                .toString();
                columns.add(
                        scan.finish(
                                x,
                                z,
                                biomeId,
                                sampleY,
                                biome.is(BiomeTags.HAS_OCEAN_MONUMENT),
                                biome.is(BiomeTags.IS_OCEAN)));
            }
        }
        List<Structure> starts = snapshotStructures(level, bounds);
        return new Snapshot(
                bounds,
                minY,
                maxY,
                level.getServer().getTickCount(),
                level.getGameTime(),
                Duration.between(started, Instant.now()).toMillis(),
                columns,
                slices,
                section,
                starts);
    }

    /** Starts only: no block scan, placement query, generation or additional chunk loading. */
    static List<Structure> snapshotStructures(ServerLevel level, RegionBounds bounds) {
        if (!level.getServer().isSameThread()) {
            throw new IllegalStateException("Structure snapshot requires server thread");
        }
        var registry = level.registryAccess().lookupOrThrow(Registries.STRUCTURE);
        return StructuresDiagnostics.collect(
                bounds,
                p -> {
                    LevelChunk chunk = level.getChunkSource().getChunkNow(p.x(), p.z());
                    requireFull(chunk, p.x() * 16, p.z() * 16);
                    List<StructuresDiagnostics.Candidate> starts = new ArrayList<>();
                    chunk.getAllStarts()
                            .forEach((type, start) -> {
                                if (!start.isValid()) {
                                    return;
                                }
                                var key = registry.getKey(type);
                                if (key == null) {
                                    throw new IllegalStateException(
                                            "Unregistered valid structure start");
                                }
                                String id = key.toString();
                                var box = start.getBoundingBox();
                                var cp = start.getChunkPos();
                                starts.add(
                                        new StructuresDiagnostics.Candidate(
                                                true,
                                                id,
                                                cp.x,
                                                cp.z,
                                                new Box(
                                                        box.minX(),
                                                        box.minY(),
                                                        box.minZ(),
                                                        box.maxX(),
                                                        box.maxY(),
                                                        box.maxZ())));
                            });
                    return new StructuresDiagnostics.ChunkRecords(true, starts);
                });
    }

    static void requireFull(LevelChunk chunk, int x, int z) {
        if (chunk == null
                || chunk.getPersistedStatus() != ChunkStatus.FULL
                || ((com.github.intplex.earth.terrain.IncompleteEarthChunk) chunk)
                        .terrariumExpanded$generationFailed()) {
            throw new IllegalStateException(
                    "Snapshot has no successful FULL chunk at " + x + "," + z);
        }
    }

    /** Opt-in scored-column scan; ordinary diagnostics allocate no plant accumulator. */
    static VegetationDiagnostics.Snapshot snapshotVegetation(
            ServerLevel level, RegionBounds bounds, int tick, long gameTime) {
        if (!level.getServer().isSameThread()) {
            throw new IllegalStateException("Vegetation capture requires server thread");
        }
        if (level.getServer().getTickCount() != tick || level.getGameTime() != gameTime) {
            throw new IllegalStateException(
                    "Vegetation capture clock differs from common observation phase");
        }
        int minY = level.getMinY(), maxY = minY + level.getHeight();
        var costs =
                VegetationDiagnostics.costs(
                        bounds.toJson().getAsJsonObject("interior"), minY, maxY);
        var policy = VegetationDiagnostics.resolvePolicy();
        List<VegetationDiagnostics.Column> columns = new ArrayList<>((int) costs.columns());
        Map<BlockState, Traits> cache = new IdentityHashMap<>();
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        for (int z = bounds.minZ(); z < bounds.maxZExclusive(); z++) {
            for (int x = bounds.minX(); x < bounds.maxXExclusive(); x++) {
                LevelChunk chunk =
                        level.getChunkSource()
                                .getChunkNow(Math.floorDiv(x, 16), Math.floorDiv(z, 16));
                requireFull(chunk, x, z);
                var vegetation = new VegetationDiagnostics.Accumulator(policy);
                ColumnScan scan = new ColumnScan(minY, maxY, vegetation);
                for (int y = maxY - 1; y >= minY; y--) {
                    Traits traits =
                            cache.computeIfAbsent(
                                    chunk.getBlockState(pos.set(x, y, z)),
                                    WorldDiagnostics::traits);
                    scan.accept(y, traits);
                }
                int sampleY = scan.sampleY();
                var biome =
                        chunk.getNoiseBiome(
                                Math.floorDiv(x, 4),
                                Math.floorDiv(sampleY, 4),
                                Math.floorDiv(z, 4));
                String id =
                        biome.unwrapKey()
                                .orElseThrow(() ->
                                        new IllegalStateException(
                                                "Unregistered vegetation surface biome"))
                                .identifier()
                                .toString();
                columns.add(
                        vegetation.finish(
                                scan.finish(
                                        x,
                                        z,
                                        id,
                                        sampleY,
                                        biome.is(BiomeTags.HAS_OCEAN_MONUMENT),
                                        biome.is(BiomeTags.IS_OCEAN))));
            }
        }
        return new VegetationDiagnostics.Snapshot(
                bounds, minY, maxY, tick, gameTime, policy, columns);
    }

    private static Traits traits(BlockState state) {
        String id = BuiltInRegistries.BLOCK.getKey(state.getBlock()).toString();
        var fluid = state.getFluidState();
        boolean water = fluid.is(FluidTags.WATER);
        String fluidId =
                fluid.isEmpty() ? null : BuiltInRegistries.FLUID.getKey(fluid.getType()).toString();
        boolean ice = state.is(BlockTags.ICE);
        String name = id.substring(id.indexOf(':') + 1);
        boolean cover =
                state.is(BlockTags.LOGS)
                        || state.is(BlockTags.LEAVES)
                        || state.is(BlockTags.FLOWERS)
                        || state.is(BlockTags.SAPLINGS)
                        || state.canBeReplaced()
                        || vanillaCover(name);
        boolean ground = !state.isAir() && fluid.isEmpty() && !cover && !ice && state.isSolid();
        return new Traits(
                id,
                fluidId,
                state.isAir(),
                cover,
                ground,
                water,
                ice,
                water && !id.equals("minecraft:water"),
                !fluid.isEmpty() && fluid.isSource(),
                fluid.isEmpty() ? 0 : fluid.getAmount());
    }

    static final String CAVE_VOLUME_POLICY = "cave-volume-v1";
    static final long MAX_CAVE_VOXELS = 4_194_304L;
    static final long MAX_CAVE_QUEUE_BYTES = 128L * 1024 * 1024;
    static final long MAX_CAVE_DECODED_BYTES = 320L * 1024 * 1024;
    static final long MAX_CAVE_COMPRESSED_BYTES = 128L * 1024 * 1024;
    private static final int MAX_CAVE_PALETTE = 4096;

    record CaveCosts(long columns, long voxels, long queueBytes, long decodedBytes) {}

    record CaveState(
            String blockId,
            String state,
            String category,
            String fluidId,
            boolean source,
            int amount,
            String collision) {}

    record CaveColumn(int x, int z, TerrainInvestigationEvidence.MappedColumn mapped, int[] runs) {
        CaveColumn {
            runs = runs.clone();
        }

        @Override
        public int[] runs() {
            return runs.clone();
        }
    }

    record CaveSnapshot(
            JsonObject interior,
            JsonObject observed,
            int haloChunks,
            int minY,
            int maxYExclusive,
            int tick,
            long gameTime,
            List<CaveState> palette,
            List<CaveColumn> columns) {
        CaveSnapshot {
            interior = interior.deepCopy();
            observed = observed.deepCopy();
            palette = List.copyOf(palette);
            columns = List.copyOf(columns);
        }

        @Override
        public JsonObject interior() {
            return interior.deepCopy();
        }

        @Override
        public JsonObject observed() {
            return observed.deepCopy();
        }
    }

    /**
     * Checked before generation and again before allocation. Costs include the entire chunk-aligned
     * halo.
     */
    static CaveCosts caveCosts(JsonObject observed, int minY, int maxY) {
        long width = (long) caveInteger(observed, "maxXExclusive") - caveInteger(observed, "minX");
        long depth = (long) caveInteger(observed, "maxZExclusive") - caveInteger(observed, "minZ");
        long height = (long) maxY - minY;
        if (width <= 0
                || depth <= 0
                || height <= 0
                || width > 1024
                || depth > 1024
                || height > 4096) {
            throw new IllegalArgumentException("Invalid cave capture bounds or dimension height");
        }
        long columns = Math.multiplyExact(width, depth),
                voxels = Math.multiplyExact(columns, height);
        long queue = Math.multiplyExact(voxels, 32),
                decoded =
                        Math.addExact(
                                Math.multiplyExact(voxels, 64), Math.multiplyExact(columns, 1024));
        if (voxels > MAX_CAVE_VOXELS
                || queue > MAX_CAVE_QUEUE_BYTES
                || decoded > MAX_CAVE_DECODED_BYTES) {
            throw new IllegalArgumentException(
                    "Cave capture exceeds voxel, queue or output budget; select a smaller rectangle or halo");
        }
        return new CaveCosts(columns, voxels, queue, decoded);
    }

    static int caveInteger(JsonObject record, String field) {
        try {
            return record.get(field).getAsBigDecimal().intValueExact();
        } catch (RuntimeException failure) {
            throw new IllegalArgumentException(
                    "Cave " + field + " must be a signed integer", failure);
        }
    }

    static CaveState caveState(
            String id,
            String state,
            String fluidId,
            boolean air,
            boolean water,
            boolean source,
            int amount,
            String collision) {
        String category =
                "unknown".equals(collision)
                        ? "uncertain"
                        : air
                                ? "air"
                                : water && "minecraft:water".equals(id)
                                        ? "plain-water"
                                        : water
                                                ? "waterlogged"
                                                : fluidId != null
                                                                && !"minecraft:empty"
                                                                        .equals(fluidId)
                                                        ? "other-fluid"
                                                        : "full".equals(collision)
                                                                ? "solid"
                                                                : "uncertain";
        return new CaveState(id, state, category, fluidId, source, amount, collision);
    }

    /** Owns compact vertical runs and strings only; no world or block-state reference survives. */
    static CaveSnapshot snapshotCaves(
            ServerLevel level, JsonObject region, int tick, long gameTime) {
        if (!level.getServer().isSameThread()) {
            throw new IllegalStateException("Cave capture requires server thread");
        }
        if (level.getServer().getTickCount() != tick || level.getGameTime() != gameTime) {
            throw new IllegalStateException(
                    "Cave capture clock differs from common observation phase");
        }
        JsonObject interior = region.getAsJsonObject("interior"),
                observed = region.getAsJsonObject("halo");
        int minY = level.getMinY(), maxY = minY + level.getHeight();
        CaveCosts cost = caveCosts(observed, minY, maxY);
        var generator =
                (net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator)
                        level.getChunkSource().getGenerator();
        var profile =
                ((com.github.intplex.earth.biome.EcoregionBiomeSource) generator.getBiomeSource())
                        .generationProfile();
        boolean inland =
                com.github.intplex.earth.terrain.InlandWaterChunkPostProcessor.shouldProcess(
                        generator);
        List<CaveColumn> columns = new ArrayList<>((int) cost.columns());
        Map<CaveState, Integer> palette = new LinkedHashMap<>();
        Map<BlockState, Map<String, CaveState>> states = new IdentityHashMap<>();
        var collisionView = new CaveBlockView(level, observed);
        // Collision shapes may depend on neighbours, so evaluate at the actual observed position.
        BlockPos.MutableBlockPos pos = new BlockPos.MutableBlockPos();
        for (int z = caveInteger(observed, "minZ");
                z < caveInteger(observed, "maxZExclusive");
                z++) {
            for (int x = caveInteger(observed, "minX");
                    x < caveInteger(observed, "maxXExclusive");
                    x++) {
                LevelChunk chunk =
                        level.getChunkSource()
                                .getChunkNow(Math.floorDiv(x, 16), Math.floorDiv(z, 16));
                requireFull(chunk, x, z);
                var view = com.github.intplex.earth.terrain.TerrainService.chunkViewAt(x, z);
                var mapped =
                        TerrainInvestigationEvidence.mappedColumn(
                                view, x, z, inland, profile.seaLevel(), minY, maxY);
                CaveRuns runs = new CaveRuns(minY, maxY);
                for (int y = minY; y < maxY; y++) {
                    BlockState block = chunk.getBlockState(pos.set(x, y, z));
                    var fluid = block.getFluidState();
                    String collision;
                    try {
                        // The bounded view supplies actual neighbours without causing chunk
                        // generation.
                        var shape = block.getCollisionShape(collisionView, pos);
                        collision =
                                shape.isEmpty()
                                        ? "empty"
                                        : Block.isShapeFullBlock(shape) ? "full" : "partial";
                    } catch (RuntimeException ambiguous) {
                        collision = "unknown";
                    }
                    var variants = states.computeIfAbsent(block, ignored -> new LinkedHashMap<>());
                    CaveState state = variants.get(collision);
                    if (state == null) {
                        state =
                                caveState(
                                        BuiltInRegistries.BLOCK.getKey(block.getBlock()).toString(),
                                        block.toString(),
                                        BuiltInRegistries.FLUID.getKey(fluid.getType()).toString(),
                                        block.isAir(),
                                        fluid.is(FluidTags.WATER),
                                        !fluid.isEmpty() && fluid.isSource(),
                                        fluid.isEmpty() ? 0 : fluid.getAmount(),
                                        collision);
                        variants.put(collision, state);
                    }
                    Integer index = palette.get(state);
                    if (index == null) {
                        if (palette.size() >= MAX_CAVE_PALETTE || state.state().length() > 4096) {
                            throw new IllegalStateException(
                                    "Cave state palette exceeds its retained budget");
                        }
                        index = palette.size();
                        palette.put(state, index);
                    }
                    runs.accept(y, index);
                }
                columns.add(new CaveColumn(x, z, mapped, runs.finish()));
            }
        }
        return new CaveSnapshot(
                interior,
                observed,
                caveInteger(region, "halo_chunks"),
                minY,
                maxY,
                tick,
                gameTime,
                new ArrayList<>(palette.keySet()),
                columns);
    }

    /**
     * Unknown neighbours become uncertain collisions rather than causing extra generation or
     * inferred air.
     */
    private static final class CaveBlockView implements net.minecraft.world.level.BlockGetter {
        private final ServerLevel level;
        private final int minX, minZ, maxX, maxZ;

        CaveBlockView(ServerLevel level, JsonObject bounds) {
            this.level = level;
            minX = caveInteger(bounds, "minX");
            minZ = caveInteger(bounds, "minZ");
            maxX = caveInteger(bounds, "maxXExclusive");
            maxZ = caveInteger(bounds, "maxZExclusive");
        }

        private LevelChunk chunk(BlockPos position) {
            if (position.getX() < minX
                    || position.getX() >= maxX
                    || position.getZ() < minZ
                    || position.getZ() >= maxZ) {
                throw new IllegalStateException("Collision requires an unobserved neighbour");
            }
            LevelChunk chunk =
                    level.getChunkSource()
                            .getChunkNow(
                                    Math.floorDiv(position.getX(), 16),
                                    Math.floorDiv(position.getZ(), 16));
            requireFull(chunk, position.getX(), position.getZ());
            return chunk;
        }

        @Override
        public BlockState getBlockState(BlockPos position) {
            return chunk(position).getBlockState(position);
        }

        @Override
        public net.minecraft.world.level.material.FluidState getFluidState(BlockPos position) {
            return chunk(position).getFluidState(position);
        }

        @Override
        public net.minecraft.world.level.block.entity.BlockEntity getBlockEntity(
                BlockPos position) {
            return chunk(position).getBlockEntity(position, LevelChunk.EntityCreationType.CHECK);
        }

        @Override
        public int getMinY() {
            return level.getMinY();
        }

        @Override
        public int getHeight() {
            return level.getHeight();
        }
    }

    /** Consecutive states coalesce, while every block's exact state remains replayable. */
    static final class CaveRuns {
        private final int minY, maxY;
        private final int[] values;
        private int nextY, used;

        CaveRuns(int minY, int maxY) {
            if (minY >= maxY) {
                throw new IllegalArgumentException("Empty cave run height");
            }
            this.minY = minY;
            this.maxY = maxY;
            nextY = minY;
            values = new int[Math.multiplyExact(maxY - minY, 3)];
        }

        void accept(int y, int palette) {
            if (y != nextY || y >= maxY || palette < 0) {
                throw new IllegalArgumentException("Cave run is out of sequence");
            }
            if (used > 0 && values[used - 1] == palette) {
                values[used - 2] = y + 1;
            } else {
                values[used++] = y;
                values[used++] = y + 1;
                values[used++] = palette;
            }
            nextY++;
        }

        int[] finish() {
            if (nextY != maxY) {
                throw new IllegalStateException("Cave run leaves unobserved height at " + nextY);
            }
            return Arrays.copyOf(values, used);
        }
    }

    static JsonObject caveMetadata(CaveSnapshot s) {
        JsonObject record = new JsonObject();
        record.addProperty("schemaVersion", 1);
        record.addProperty("kind", "cave-volume-evidence");
        record.addProperty("policyVersion", CAVE_VOLUME_POLICY);
        record.addProperty("tick", s.tick);
        record.addProperty("gameTime", s.gameTime);
        record.add("blockBounds", caveBounds(s.interior));
        record.add("observedBounds", caveBounds(s.observed));
        record.addProperty("haloChunks", s.haloChunks);
        record.addProperty("minY", s.minY);
        record.addProperty("maxYExclusive", s.maxYExclusive);
        record.addProperty("columnCount", s.columns.size());
        record.addProperty("voxelCount", (long) s.columns.size() * (s.maxYExclusive - s.minY));
        record.addProperty(
                "sourceReferencePolicyVersion",
                TerrainInvestigationEvidence.SOURCE_REFERENCE_POLICY);
        return record;
    }

    static JsonObject caveBounds(JsonObject bounds) {
        JsonObject result = new JsonObject();
        for (String key : List.of("minX", "minZ", "maxXExclusive", "maxZExclusive")) {
            result.add(key, bounds.get(key).deepCopy());
        }
        return result;
    }

    /** Called only on the coordinator after all probes copied their common-tick observations. */
    static JsonObject writeCaves(CaveSnapshot s, Path run) throws IOException {
        Path output = run.resolve("verification/caves/volume.json.gz");
        Files.createDirectories(output.getParent());
        if (Files.exists(output)) {
            throw new IOException("Cave volume already exists");
        }
        Path temporary = output.resolveSibling("volume.json.gz.partial");
        JsonObject metadata = caveMetadata(s);
        BoundedStream decoded;
        try (var compressed =
                        new BoundedStream(
                                Files.newOutputStream(temporary, StandardOpenOption.CREATE_NEW),
                                MAX_CAVE_COMPRESSED_BYTES);
                var gzip = new GZIPOutputStream(compressed)) {
            decoded = new BoundedStream(gzip, MAX_CAVE_DECODED_BYTES);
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
                writer.name("kind").value("cave-volume-v1");
                writer.name("palette");
                GSON.toJson(s.palette, List.class, writer);
                writer.name("columns").beginArray();
                for (CaveColumn column : s.columns) {
                    writer.beginObject();
                    writer.name("x").value(column.x);
                    writer.name("z").value(column.z);
                    JsonObject mapped = GSON.toJsonTree(column.mapped).getAsJsonObject();
                    for (var entry : mapped.entrySet()) {
                        writer.name(entry.getKey());
                        GSON.toJson(entry.getValue(), writer);
                    }
                    writer.name("runs").beginArray();
                    for (int i = 0; i < column.runs.length; i += 3) {
                        writer.beginArray()
                                .value(column.runs[i])
                                .value(column.runs[i + 1])
                                .value(column.runs[i + 2])
                                .endArray();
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
        reference.addProperty("path", "verification/caves/volume.json.gz");
        reference.addProperty("sha256", FoundationFiles.sha256(output));
        reference.addProperty("bytes", Files.size(output));
        reference.addProperty("decodedBytes", decoded.count);
        metadata.add("volume", reference);
        return metadata;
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
                throw new IOException("Cave encoded output exceeds byte budget");
            }
            count += length;
        }
    }

    /** Extra vanilla cover rules include non-replaceable rooted vegetation and snow cover. */
    static boolean vanillaCover(String id) {
        return id.endsWith("_leaves")
                || id.endsWith("_log")
                || id.endsWith("_wood")
                || id.endsWith("_stem")
                || id.endsWith("_hyphae")
                || id.endsWith("_sapling")
                || id.endsWith("_roots")
                || EXTRA_COVER_NAMES.contains(id);
    }

    private static final List<String> EXTRA_COVER_NAMES =
            List.of(
                    "snow",
                    "snow_block",
                    "powder_snow",
                    "moss_carpet",
                    "pale_moss_carpet",
                    "leaf_litter",
                    "short_grass",
                    "tall_grass",
                    "fern",
                    "large_fern",
                    "dead_bush",
                    "bush",
                    "firefly_bush",
                    "cactus",
                    "sugar_cane",
                    "bamboo",
                    "bamboo_sapling",
                    "kelp",
                    "kelp_plant",
                    "seagrass",
                    "tall_seagrass",
                    "lily_pad",
                    "vine",
                    "glow_lichen",
                    "hanging_roots",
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
                    "twisting_vines_plant");

    /** Streaming descending-column policy, exercised without bootstrapping Minecraft. */
    static final class ColumnScan {
        private final int minY, maxY;
        private Integer visibleY, groundY, waterTopY, iceY, floorY, runBottomY;
        private Traits visible, ground, topWater, previousFluid;
        private String surface;
        private int intervalTop, intervalBottom, floorAirGaps, floorOtherFluid, floorWaterlogged;
        private boolean treeCover, contiguousWater = true;
        private final List<FluidInterval> intervals = new ArrayList<>();
        private final VegetationDiagnostics.Accumulator vegetation;

        ColumnScan(int minY, int maxY) {
            this(minY, maxY, null);
        }

        ColumnScan(int minY, int maxY, VegetationDiagnostics.Accumulator vegetation) {
            this.minY = minY;
            this.maxY = maxY;
            this.vegetation = vegetation;
        }

        void accept(int y, Traits t) {
            if (visibleY == null && !t.air) {
                visibleY = y;
                visible = t;
            }
            if (vegetation != null && groundY == null && !t.ground) {
                vegetation.accept(y, t);
            }
            if (groundY == null && t.ground) {
                groundY = y;
                ground = t;
            }
            if (t.cover
                    && (t.blockId.endsWith("_log")
                            || t.blockId.endsWith("_leaves")
                            || t.blockId.endsWith("_wood"))) {
                treeCover = true;
            }
            if (surface == null && !t.air) {
                if (t.water) {
                    surface = t.waterlogged ? "waterlogged-cover" : "open-water";
                    waterTopY = y;
                    topWater = t;
                } else if (t.ice) {
                    surface = "ice";
                    iceY = y;
                } else if (!t.cover) {
                    surface = t.ground ? "dry-ground" : "unresolved";
                }
            } else if ("ice".equals(surface)) {
                if (t.water) {
                    surface = "ice-covered-water";
                    waterTopY = y;
                    topWater = t;
                } else if (!t.ice && !t.air && !t.cover) {
                    surface = "ice-without-selected-water";
                }
            }
            if (waterTopY != null && y <= waterTopY && floorY == null) {
                if (contiguousWater && t.water) {
                    runBottomY = y;
                } else {
                    contiguousWater = false;
                }
                if (y < waterTopY) {
                    if (t.ground) {
                        floorY = y;
                    } else if (t.air) {
                        floorAirGaps++;
                    } else if (t.fluidId != null && !t.water) {
                        floorOtherFluid++;
                    }
                    if (t.waterlogged) {
                        floorWaterlogged++;
                    }
                }
            }
            if (t.fluidId == null) {
                flushInterval();
            } else if (previousFluid != null
                    && sameFluid(previousFluid, t)
                    && intervalBottom == y + 1) {
                intervalBottom = y;
            } else {
                flushInterval();
                previousFluid = t;
                intervalTop = y + 1;
                intervalBottom = y;
            }
        }

        int sampleY() {
            return Math.clamp(
                    waterTopY != null
                            ? waterTopY
                            : groundY != null
                                    ? groundY + 1
                                    : visibleY != null ? visibleY + 1 : minY,
                    minY,
                    maxY - 1);
        }

        Column finish(int x, int z, String biomeId, int sampleY, boolean eligible, boolean ocean) {
            flushInterval();
            return new Column(
                    x,
                    z,
                    visibleY,
                    visible == null ? null : visible.blockId,
                    visible != null && visible.fluidId != null,
                    groundY,
                    ground == null ? null : ground.blockId,
                    groundY == null,
                    surface == null ? "unresolved" : surface,
                    waterTopY,
                    topWater == null ? null : topWater.source,
                    topWater == null ? null : topWater.amount,
                    iceY,
                    runBottomY,
                    floorY,
                    floorY == null || waterTopY == null ? null : waterTopY - floorY,
                    floorAirGaps,
                    floorOtherFluid,
                    floorWaterlogged,
                    biomeId,
                    sampleY,
                    eligible,
                    ocean,
                    treeCover,
                    List.copyOf(intervals));
        }

        private void flushInterval() {
            if (previousFluid != null) {
                intervals.add(
                        new FluidInterval(
                                intervalBottom,
                                intervalTop,
                                previousFluid.blockId,
                                previousFluid.fluidId,
                                previousFluid.source,
                                previousFluid.amount,
                                previousFluid.waterlogged));
            }
            previousFluid = null;
        }

        private static boolean sameFluid(Traits a, Traits b) {
            return a.blockId.equals(b.blockId)
                    && a.fluidId.equals(b.fluidId)
                    && a.source == b.source
                    && a.amount == b.amount
                    && a.waterlogged == b.waterlogged;
        }
    }

    /** Encodes owned values without consulting world state. Run this on an encoding worker. */
    static JsonObject write(Snapshot s, Path run) throws IOException {
        Instant started = Instant.now();
        Path images = run.resolve("images"),
                data = run.resolve("data"),
                caves = data.resolve("cave-slices");
        Files.createDirectories(images);
        Files.createDirectories(caves);
        int width = s.bounds.maxXExclusive() - s.bounds.minX(),
                depth = s.bounds.maxZExclusive() - s.bounds.minZ();
        Map<String, String> colors = new TreeMap<>();
        s.columns.forEach(c -> colors.computeIfAbsent(c.biomeId, WorldDiagnostics::biomeColor));
        JsonObject palette = new JsonObject();
        palette.addProperty("version", PALETTE_VERSION);
        palette.add("colors", GSON.toJsonTree(colors));
        FoundationFiles.writeRecord(data.resolve("biome-palette.json"), palette);
        try (var out =
                new JsonWriter(
                        new OutputStreamWriter(
                                new GZIPOutputStream(
                                        Files.newOutputStream(data.resolve("columns.json.gz"))),
                                StandardCharsets.UTF_8))) {
            out.beginObject();
            out.name("schemaVersion").value(1);
            out.name("extractionPolicyVersion").value(EXTRACTION_VERSION);
            out.name("bounds");
            GSON.toJson(s.bounds.toJson().get("interior"), out);
            out.name("order")
                    .value(
                            "z-major/x-minor; one record per column; null means unknown or inapplicable");
            out.name("snapshotTick").value(s.serverTick);
            out.name("snapshotGameTime").value(s.gameTime);
            out.name("columns").beginArray();
            for (Column c : s.columns) {
                GSON.toJson(c, Column.class, out);
            }
            out.endArray();
            out.endObject();
        }
        String[] names = {
            "visible-height",
            "ground-height",
            "height-hillshade",
            "surface-water",
            "water-surface-height",
            "water-floor-height",
            "surface-biomes",
            "unknown-ground"
        };
        BufferedImage[] layers =
                Arrays.stream(names)
                        .map(ignored ->
                                new BufferedImage(width, depth, BufferedImage.TYPE_INT_ARGB))
                        .toArray(BufferedImage[]::new);
        for (int i = 0; i < s.columns.size(); i++) {
            Column c = s.columns.get(i);
            int u = i % width, v = i / width;
            layers[0].setRGB(u, v, heightColor(c.visibleY, s.minY, s.maxY));
            layers[1].setRGB(u, v, heightColor(c.groundY, s.minY, s.maxY));
            layers[2].setRGB(u, v, hillshade(s, u, v, width, depth));
            layers[3].setRGB(u, v, waterColor(c.surfaceWater));
            layers[4].setRGB(u, v, heightColor(c.waterTopY, s.minY, s.maxY));
            layers[5].setRGB(u, v, heightColor(c.waterFloorY, s.minY, s.maxY));
            layers[6].setRGB(
                    u, v, 0xff000000 | Integer.parseInt(colors.get(c.biomeId).substring(1), 16));
            layers[7].setRGB(u, v, c.unknownGround ? 0xffffffff : 0xff000000);
        }
        for (int i = 0; i < layers.length; i++) {
            writePng(images.resolve(names[i] + ".png"), layers[i]);
        }
        JsonObject structures = StructuresDiagnostics.records(s.bounds, s.structures);
        FoundationFiles.writeRecord(data.resolve("structures.json"), structures);
        BufferedImage structureImage = copy(layers[6]);
        Graphics2D g = structureImage.createGraphics();
        g.setColor(Color.WHITE);
        for (Structure start : s.structures) {
            Box b = start.bounds;
            g.drawRect(
                    b.minX - s.bounds.minX(),
                    b.minZ - s.bounds.minZ(),
                    b.maxXInclusive - b.minX,
                    b.maxZInclusive - b.minZ);
            int u = start.startChunkX * 16 - s.bounds.minX(),
                    v = start.startChunkZ * 16 - s.bounds.minZ();
            g.drawLine(u - 2, v, u + 2, v);
            g.drawLine(u, v - 2, u, v + 2);
        }
        g.dispose();
        writePng(images.resolve("structure-starts.png"), structureImage);
        BufferedImage surface =
                Files.isRegularFile(images.resolve("surface.png"))
                        ? ImageIO.read(images.resolve("surface.png").toFile())
                        : null;
        BufferedImage grid =
                copy(
                        surface != null
                                        && surface.getWidth() == width
                                        && surface.getHeight() == depth
                                ? surface
                                : layers[1]);
        g = grid.createGraphics();
        for (int x = Math.floorDiv(s.bounds.minX(), 16) * 16;
                x < s.bounds.maxXExclusive();
                x += 16) {
            int u = x - s.bounds.minX();
            if (u < 0) {
                continue;
            }
            g.setColor(new Color(255, 255, 255, 170));
            g.drawLine(u, 0, u, depth - 1);
            if (Math.floorMod(x, 64) == 0) {
                g.setColor(Color.RED);
                g.drawString(Integer.toString(x), u + 1, 12);
            }
        }
        for (int z = Math.floorDiv(s.bounds.minZ(), 16) * 16;
                z < s.bounds.maxZExclusive();
                z += 16) {
            int v = z - s.bounds.minZ();
            if (v < 0) {
                continue;
            }
            g.setColor(new Color(255, 255, 255, 170));
            g.drawLine(0, v, width - 1, v);
            if (Math.floorMod(z, 64) == 0) {
                g.setColor(Color.RED);
                g.drawString(Integer.toString(z), 1, v + 12);
            }
        }
        g.dispose();
        writePng(images.resolve("chunk-grid.png"), grid);
        for (var entry : s.caveSlices.entrySet()) {
            Path path = caves.resolve("y-" + entry.getKey());
            Files.write(path.resolveSibling(path.getFileName() + ".bin"), entry.getValue());
            writePng(
                    path.resolveSibling(path.getFileName() + ".png"),
                    maskImage(entry.getValue(), width, depth));
        }
        Files.write(data.resolve("vertical-section.bin"), s.section);
        writePng(
                data.resolve("vertical-section.png"), maskImage(s.section, width, s.maxY - s.minY));
        JsonObject policies = policies(s);
        FoundationFiles.writeRecord(caves.resolve("policy.json"), policies);
        JsonObject metadata = new JsonObject();
        metadata.addProperty("extractionPolicyVersion", EXTRACTION_VERSION);
        metadata.addProperty("paletteVersion", PALETTE_VERSION);
        metadata.add("bounds", s.bounds.toJson().get("interior"));
        metadata.add("policies", policies);
        metadata.addProperty("snapshotTick", s.serverTick);
        metadata.addProperty("snapshotGameTime", s.gameTime);
        metadata.addProperty("snapshotMillis", s.snapshotMillis);
        metadata.addProperty("encodingMillis", Duration.between(started, Instant.now()).toMillis());
        metadata.add("measurements", measurements(s));
        metadata.add("assertions", assertions(s));
        metadata.addProperty("columnsPath", "data/columns.json.gz");
        metadata.addProperty("palettePath", "data/biome-palette.json");
        metadata.addProperty("structuresPath", "data/structures.json");
        FoundationFiles.writeRecord(data.resolve("diagnostics.json"), metadata);
        return metadata;
    }

    private static JsonObject policies(Snapshot s) {
        JsonObject p = new JsonObject();
        p.addProperty("version", EXTRACTION_VERSION);
        p.addProperty(
                "coordinates",
                "pixel(u,v)=(minX+u,minZ+v); east right; south down; north up; raw layers one pixel per column");
        p.addProperty(
                "visible", "highest non-air voxel, including fluids, canopy, cover and structures");
        p.addProperty(
                "ground",
                "highest solid voxel with empty fluid, excluding logs/leaves/flowers/saplings tags, replaceable blocks, ice and explicit vanillaCover list; full list versioned in WorldDiagnostics.vanillaCover; structures can still be accepted and are ambiguous");
        p.add("extraCoverBlockNames", GSON.toJsonTree(EXTRA_COVER_NAMES));
        p.add(
                "coverBlockNameSuffixes",
                GSON.toJsonTree(
                        List.of(
                                "_leaves",
                                "_log",
                                "_wood",
                                "_stem",
                                "_hyphae",
                                "_sapling",
                                "_roots")));
        p.add(
                "coverTags",
                GSON.toJsonTree(
                        List.of(
                                "minecraft:logs",
                                "minecraft:leaves",
                                "minecraft:flowers",
                                "minecraft:saplings")));
        p.addProperty("groundBuildMinY", s.minY);
        p.addProperty("groundBuildMaxYExclusive", s.maxY);
        p.addProperty(
                "unknownGround",
                "white mask: no accepted ground found; numeric Y=null, never zero substitution");
        p.addProperty(
                "water",
                "first non-cover surface selects water, waterlogged cover, ice or dry/unknown; solid roof prevents selection of buried water; selected ice searches through ice/air/cover to first water or blocking solid");
        p.addProperty(
                "waterFloor",
                "first accepted ground below selected water top; contiguous waterRunBottomY and air/other-fluid/waterlogged counts preserve interruptions; depth is voxel difference, not fractional fluid rendering height");
        p.addProperty(
                "fluidIntervals",
                "all nonempty fluids over entire build range, descending runs with identical blockId/fluidId/source/amount/waterlogged; interval maxima exclusive");
        p.addProperty(
                "biomes",
                "completed chunk getNoiseBiome at floorDiv coordinates; dry land groundY+1, selected water waterTopY, unknown fallback visibleY+1 or minY; clamped to build range");
        p.addProperty(
                "heightColors",
                "fixed build-limit linear scale; null transparent; no per-image min/max normalization");
        p.addProperty(
                "hillshade",
                "ground central differences (one-sided at bounds); voxel scale 1; light azimuth 315 degrees, altitude 45 degrees; unknown neighbor falls back to center; unknown center transparent");
        p.addProperty(
                "waterLegend",
                "open-water=#2379dc; waterlogged-cover=#28b5c5; ice-covered-water=#bce9ff; ice/ice-without-selected-water=#dceeff; dry-ground=#705c39; unresolved=#ff00ff");
        p.addProperty(
                "maskEncoding",
                "unsigned byte, z-major/x-minor; 0=air/#eeeeee,1=accepted-solid/#373737,2=water/#2379dc,3=lava/#ff7020,4=other-fluid/#b44fd3,5=other-cover/#6a9c48; waterlogged voxels classified by fluid; not connectivity labels");
        p.add("sliceY", GSON.toJsonTree(s.caveSlices.keySet().stream().sorted().toList()));
        p.addProperty("sectionAxis", "X");
        p.addProperty(
                "sectionZ", s.bounds.minZ() + (s.bounds.maxZExclusive() - s.bounds.minZ()) / 2);
        p.addProperty("sectionMinX", s.bounds.minX());
        p.addProperty("sectionMaxXExclusive", s.bounds.maxXExclusive());
        p.addProperty("sectionMinY", s.minY);
        p.addProperty("sectionMaxYExclusive", s.maxY);
        p.addProperty(
                "sectionPixel", "pixel(u,v)=(minX+u,maxYExclusive-1-v,sectionZ); top is world up");
        return p;
    }

    static JsonObject measurements(Snapshot s) {
        JsonObject m = new JsonObject();
        m.addProperty("totalColumns", s.columns.size());
        m.addProperty(
                "unknownGroundColumns", s.columns.stream().filter(Column::unknownGround).count());
        m.addProperty(
                "canopyColumns",
                s.columns.stream()
                        .filter(c ->
                                c.treeCover
                                        && c.visibleY != null
                                        && c.groundY != null
                                        && c.visibleY > c.groundY)
                        .count());
        m.addProperty("treeCoverColumns", s.columns.stream().filter(Column::treeCover).count());
        m.addProperty("waterColumns", s.columns.stream().filter(c -> c.waterTopY != null).count());
        m.addProperty(
                "nonVanillaBiomeColumns",
                s.columns.stream().filter(c -> !c.biomeId.startsWith("minecraft:")).count());
        m.addProperty(
                "oceanMonumentBiomeEligibleColumns",
                s.columns.stream().filter(Column::oceanMonumentBiomeEligible).count());
        m.addProperty("oceanBiomeColumns", s.columns.stream().filter(Column::oceanBiome).count());
        m.addProperty("validUniqueStructureStarts", s.structures.size());
        Map<String, Long> biomeCounts = new TreeMap<>(),
                waterCounts = new TreeMap<>(),
                structureCounts = new TreeMap<>();
        s.columns.forEach(c -> {
            biomeCounts.merge(c.biomeId, 1L, Long::sum);
            waterCounts.merge(c.surfaceWater, 1L, Long::sum);
        });
        s.structures.forEach(t -> structureCounts.merge(t.id, 1L, Long::sum));
        m.add("biomeColumnCounts", GSON.toJsonTree(biomeCounts));
        m.add("surfaceWaterCounts", GSON.toJsonTree(waterCounts));
        m.add("surfaceBiomeIds", GSON.toJsonTree(biomeCounts.keySet()));
        m.add("structureCounts", GSON.toJsonTree(structureCounts));
        var heights =
                s.columns.stream()
                        .filter(c -> c.groundY != null)
                        .mapToInt(c -> c.groundY)
                        .summaryStatistics();
        m.add(
                "minGroundY",
                heights.getCount() == 0
                        ? com.google.gson.JsonNull.INSTANCE
                        : GSON.toJsonTree(heights.getMin()));
        m.add(
                "maxGroundY",
                heights.getCount() == 0
                        ? com.google.gson.JsonNull.INSTANCE
                        : GSON.toJsonTree(heights.getMax()));
        int width = s.bounds.maxXExclusive() - s.bounds.minX(),
                depth = s.bounds.maxZExclusive() - s.bounds.minZ();
        int maxStep = 0, maxBoundaryStep = 0, groundPairs = 0, boundaryPairs = 0;
        JsonObject location = new JsonObject();
        for (int v = 0; v < depth; v++) {
            for (int u = 0; u < width; u++) {
                Column a = s.columns.get(v * width + u);
                for (int next :
                        new int[] {
                            u + 1 < width ? v * width + u + 1 : -1,
                            v + 1 < depth ? (v + 1) * width + u : -1
                        }) {
                    if (next < 0) {
                        continue;
                    }
                    Column b = s.columns.get(next);
                    if (a.groundY == null || b.groundY == null) {
                        continue;
                    }
                    groundPairs++;
                    int step = Math.abs(a.groundY - b.groundY);
                    if (step > maxStep) {
                        maxStep = step;
                        location.addProperty("x", a.x);
                        location.addProperty("z", a.z);
                        location.addProperty("neighborX", b.x);
                        location.addProperty("neighborZ", b.z);
                    }
                    if (Math.floorDiv(a.x, 16) != Math.floorDiv(b.x, 16)
                            || Math.floorDiv(a.z, 16) != Math.floorDiv(b.z, 16)) {
                        boundaryPairs++;
                        maxBoundaryStep = Math.max(maxBoundaryStep, step);
                    }
                }
            }
        }
        m.addProperty("measuredNeighborGroundPairs", groundPairs);
        m.addProperty("measuredChunkBoundaryGroundPairs", boundaryPairs);
        m.add(
                "maxNeighborGroundStep",
                groundPairs == 0 ? com.google.gson.JsonNull.INSTANCE : GSON.toJsonTree(maxStep));
        m.add("maxStepLocation", location);
        m.add(
                "maxChunkBoundaryGroundStep",
                boundaryPairs == 0
                        ? com.google.gson.JsonNull.INSTANCE
                        : GSON.toJsonTree(maxBoundaryStep));
        m.addProperty(
                "continuityInterpretation",
                "measurements only; no universal cliff threshold asserted; scenario expectations may supply geographic tolerances");
        return m;
    }

    private static JsonArray assertions(Snapshot s) {
        JsonArray a = new JsonArray();
        check(
                a,
                "diagnostics:vanilla-surface-biomes",
                s.columns.stream().allMatch(c -> c.biomeId.startsWith("minecraft:")),
                "all actual biome IDs minecraft:",
                s.columns.stream().map(Column::biomeId).distinct().sorted().toList(),
                "images/surface-biomes.png");
        check(
                a,
                "diagnostics:aligned-column-coverage",
                s.columns.size()
                        == (s.bounds.maxXExclusive() - s.bounds.minX())
                                * (s.bounds.maxZExclusive() - s.bounds.minZ()),
                "one actual column per interior pixel",
                s.columns.size(),
                "data/columns.json.gz");
        check(
                a,
                "diagnostics:water-height-consistency",
                s.columns.stream()
                        .allMatch(c ->
                                c.waterFloorY == null
                                        || c.waterTopY != null && c.waterFloorY < c.waterTopY),
                "each selected water floor below its top",
                s.columns.stream().filter(c -> c.waterTopY != null).count(),
                "images/water-floor-height.png");
        check(
                a,
                "diagnostics:biome-sample-height",
                s.columns.stream().allMatch(c -> c.sampleY >= s.minY && c.sampleY < s.maxY),
                "all samples within actual build limits",
                List.of(s.minY, s.maxY),
                "data/columns.json.gz");
        check(
                a,
                "diagnostics:vanilla-structure-starts",
                s.structures.stream().allMatch(t -> t.id.startsWith("minecraft:")),
                "all valid structure start types minecraft:",
                s.structures.stream().map(Structure::id).distinct().sorted().toList(),
                "data/structures.json");
        return a;
    }

    private static void check(
            JsonArray a, String id, boolean pass, Object expected, Object observed, String path) {
        JsonObject item = new JsonObject();
        item.addProperty("id", id);
        item.addProperty("status", pass ? "passed" : "failed");
        item.add("expected", GSON.toJsonTree(expected));
        item.add("observed", GSON.toJsonTree(observed));
        item.addProperty("tolerance", 0);
        item.addProperty("evidence", path);
        a.add(item);
    }

    static String biomeColor(String id) {
        return BiomePalette.color(id);
    }

    private static int heightColor(Integer y, int min, int max) {
        if (y == null) {
            return 0;
        }
        int gray = 16 + (int) (223L * (y - min) / Math.max(1, max - min - 1));
        return 0xff000000 | gray << 16 | gray << 8 | gray;
    }

    private static int waterColor(String kind) {
        return switch (kind) {
            case "open-water" -> 0xff2379dc;
            case "waterlogged-cover" -> 0xff28b5c5;
            case "ice-covered-water" -> 0xffbce9ff;
            case "ice", "ice-without-selected-water" -> 0xffdceeff;
            case "dry-ground" -> 0xff705c39;
            default -> 0xffff00ff;
        };
    }

    private static int hillshade(Snapshot s, int u, int v, int width, int depth) {
        Integer y = s.columns.get(v * width + u).groundY;
        if (y == null) {
            return 0;
        }
        int left = ground(s, Math.max(0, u - 1), v, width, y),
                right = ground(s, Math.min(width - 1, u + 1), v, width, y);
        int north = ground(s, u, Math.max(0, v - 1), width, y),
                south = ground(s, u, Math.min(depth - 1, v + 1), width, y);
        double dx = (right - left) / (u > 0 && u < width - 1 ? 2.0 : 1),
                dz = (south - north) / (v > 0 && v < depth - 1 ? 2.0 : 1);
        int gray = ReliefMath.diagnosticGray(dx, dz);
        return 0xff000000 | gray << 16 | gray << 8 | gray;
    }

    private static int ground(Snapshot s, int u, int v, int width, int fallback) {
        Integer y = s.columns.get(v * width + u).groundY;
        return y == null ? fallback : y;
    }

    private static BufferedImage maskImage(byte[] mask, int width, int height) {
        BufferedImage image = new BufferedImage(width, height, BufferedImage.TYPE_INT_ARGB);
        for (int i = 0; i < mask.length; i++) {
            image.setRGB(i % width, i / width, MASK_COLORS[mask[i] & 255]);
        }
        return image;
    }

    private static BufferedImage copy(BufferedImage source) {
        BufferedImage image =
                new BufferedImage(
                        source.getWidth(), source.getHeight(), BufferedImage.TYPE_INT_ARGB);
        Graphics2D g = image.createGraphics();
        g.drawImage(source, 0, 0, null);
        g.dispose();
        return image;
    }

    private static void writePng(Path path, BufferedImage image) throws IOException {
        if (!ImageIO.write(image, "PNG", path.toFile())) {
            throw new IOException("No PNG writer for " + path);
        }
    }
}
