package com.github.intplex.visualtest;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.BlockStateProperties;
import net.minecraft.world.level.chunk.status.ChunkStatus;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.TreeSet;

import javax.imageio.ImageIO;

/**
 * Explicit synthetic renderer observation in the northwest halo, outside every scored terrain
 * column.
 */
final class RendererCalibration {
    static final String POLICY = "squaremap-material-calibration-v1";
    private static final String PURPOSE =
            "synthetic calibration outside scored interior, not generated terrain";

    private RendererCalibration() {}

    /**
     * Only the renderer extent changes; the caller keeps the original scored interior and generated
     * halo.
     */
    static RegionBounds renderBounds(RegionBounds interior) {
        if (interior.haloChunks() < 1) {
            throw new IllegalArgumentException(
                    "Renderer calibration requires at least one generated halo chunk");
        }
        if ((long) interior.maxXExclusive() - interior.minX() > 496
                || (long) interior.maxZExclusive() - interior.minZ() > 496) {
            throw new IllegalArgumentException(
                    "Renderer calibration requires interior width/depth at most 496 blocks");
        }
        return new RegionBounds(
                Math.subtractExact(interior.minX(), 16),
                Math.subtractExact(interior.minZ(), 16),
                interior.maxXExclusive(),
                interior.maxZExclusive(),
                interior.haloChunks(),
                interior.zoom(),
                interior.anchorX(),
                interior.anchorZ(),
                interior.selection());
    }

    static RegionBounds fixtureBounds(RegionBounds interior) {
        RegionBounds padded = renderBounds(interior);
        return new RegionBounds(
                padded.minX(),
                padded.minZ(),
                interior.minX(),
                Math.subtractExact(interior.minZ(), 8),
                0,
                interior.zoom(),
                interior.anchorX(),
                interior.anchorZ(),
                "synthetic-renderer-calibration");
    }

    record Swatch(
            String id, String blockId, int minX, int minZ, int maxXExclusive, int maxZExclusive) {}

    /**
     * Pure placement plan shared by the server writer, raster sampler and coordinate safety tests.
     */
    static List<Swatch> swatches(RegionBounds interior) {
        fixtureBounds(interior);
        String[] names = {
            "grass_block", "oak_leaves", "water", "ice", "snow_block", "sand", "stone"
        };
        List<Swatch> result = new ArrayList<>();
        for (int i = 0; i < names.length; i++) {
            int x = Math.addExact(Math.subtractExact(interior.minX(), 15), 2 * i),
                    z = Math.subtractExact(interior.minZ(), 14);
            result.add(new Swatch(names[i], "minecraft:" + names[i], x, z, x + 2, z + 2));
        }
        return List.copyOf(result);
    }

    /**
     * The caller runs this on the server thread after the original interior/halo chunks are FULL.
     */
    static JsonObject place(ServerLevel level, RegionBounds interior) {
        if (!level.getServer().isSameThread()) {
            throw new IllegalStateException(
                    "Renderer calibration placement requires the server thread");
        }
        RegionBounds fixture = fixtureBounds(interior);
        int maxY = Math.addExact(level.getMinY(), level.getHeight()),
                y = Math.subtractExact(maxY, 16);
        require(
                y - 1 >= level.getMinY(),
                "Dimension is too short for renderer calibration support");
        require(
                fixture.minX() >= -29_999_984
                        && fixture.minZ() >= -29_999_984
                        && fixture.maxXExclusive() <= 29_999_984
                        && fixture.maxZExclusive() <= 29_999_984,
                "Renderer calibration must remain inside the world coordinate limit");
        // Check every containing chunk before making the first mutation. Never generate a new chunk
        // for this fixture.
        for (int z = fixture.minChunkZ(); z < fixture.maxChunkZExclusive(); z++) {
            for (int x = fixture.minChunkX(); x < fixture.maxChunkXExclusive(); x++) {
                var chunk = level.getChunkSource().getChunkNow(x, z);
                require(
                        chunk != null && chunk.getPersistedStatus() == ChunkStatus.FULL,
                        "Renderer calibration halo is not FULL");
            }
        }
        for (int z = fixture.minZ(); z < fixture.maxZExclusive(); z++) {
            for (int x = fixture.minX(); x < fixture.maxXExclusive(); x++) {
                set(level, x, y - 1, z, Blocks.STONE.defaultBlockState());
                for (int clearY = y; clearY < maxY; clearY++) {
                    set(level, x, clearY, z, Blocks.AIR.defaultBlockState());
                }
            }
        }
        // One-block stone rim around the contiguous 14x2 material row contains its source-water
        // swatch.
        for (int z = interior.minZ() - 15; z <= interior.minZ() - 12; z++) {
            for (int x = fixture.minX(); x < fixture.maxXExclusive(); x++) {
                if (z == interior.minZ() - 15
                        || z == interior.minZ() - 12
                        || x == fixture.minX()
                        || x == fixture.maxXExclusive() - 1) {
                    set(level, x, y, z, Blocks.STONE.defaultBlockState());
                }
            }
        }
        List<Swatch> swatches = swatches(interior);
        for (Swatch swatch : swatches) {
            BlockState state = state(swatch.id);
            for (int z = swatch.minZ; z < swatch.maxZExclusive; z++) {
                for (int x = swatch.minX; x < swatch.maxXExclusive; x++) {
                    set(level, x, y, z, state);
                }
            }
        }
        JsonObject result = new JsonObject();
        result.addProperty("schemaVersion", 1);
        result.addProperty("policyVersion", POLICY);
        result.addProperty("samplePolicyVersion", POLICY);
        result.addProperty("status", "incomplete");
        result.addProperty("synthetic", true);
        result.addProperty("purpose", PURPOSE);
        result.addProperty("dimension", level.dimension().identifier().toString());
        result.add("primaryInteriorBounds", interior.toJson().get("interior"));
        result.add("fixtureBounds", fixture.toJson().get("interior"));
        result.add("bounds", fixture.toJson().get("interior"));
        result.add("renderBounds", renderBounds(interior).toJson().get("interior"));
        result.addProperty("voxelY", y);
        result.addProperty("supportVoxelY", y - 1);
        result.addProperty("buildMaxYExclusive", maxY);
        result.addProperty("placementServerTick", level.getServer().getTickCount());
        result.addProperty("placementGameTime", level.getGameTime());
        result.addProperty("gapToScoredInteriorBlocks", 8);
        result.addProperty(
                "placementPolicy",
                "Stone support at maxYExclusive-17; material row at maxYExclusive-16; stone rim; air cleared above the fixture only. Oak leaves persistent=true and waterlogged=false, water is a source. Client-update placement flags avoid explicitly requesting neighbor updates; normal world ticks continue. No player profile, generator or scored-interior voxel is changed.");
        JsonArray materials = new JsonArray();
        for (Swatch swatch : swatches) {
            JsonObject material = describe(swatch);
            JsonArray voxels = new JsonArray();
            for (int z = swatch.minZ; z < swatch.maxZExclusive; z++) {
                for (int x = swatch.minX; x < swatch.maxXExclusive; x++) {
                    BlockPos pos = new BlockPos(x, y, z);
                    BlockState actual = level.getBlockState(pos);
                    var fluid = actual.getFluidState();
                    JsonObject voxel = new JsonObject();
                    voxel.addProperty("x", x);
                    voxel.addProperty("y", y);
                    voxel.addProperty("z", z);
                    voxel.addProperty(
                            "blockId",
                            BuiltInRegistries.BLOCK.getKey(actual.getBlock()).toString());
                    voxel.addProperty("blockState", actual.toString());
                    voxel.addProperty(
                            "biomeId",
                            level.getBiome(pos).unwrapKey().orElseThrow().identifier().toString());
                    voxel.addProperty("fluidPresent", !fluid.isEmpty());
                    voxel.addProperty("fluidSource", !fluid.isEmpty() && fluid.isSource());
                    voxel.addProperty("fluidAmount", fluid.isEmpty() ? 0 : fluid.getAmount());
                    if (!fluid.isEmpty()) {
                        voxel.addProperty(
                                "fluidId",
                                BuiltInRegistries.FLUID.getKey(fluid.getType()).toString());
                    }
                    require(
                            swatch.blockId.equals(voxel.get("blockId").getAsString()),
                            "Renderer calibration block placement differs");
                    if (swatch.id.equals("water")) {
                        require(fluid.isSource(), "Renderer calibration water must be a source");
                    }
                    voxels.add(voxel);
                }
            }
            material.add("voxels", voxels);
            materials.add(material);
        }
        result.add("swatches", materials);
        return result;
    }

    /**
     * Called only after the live map render/write barrier. Fixture crop never substitutes for a
     * scored surface image.
     */
    static JsonObject collect(
            Path runDirectory, RegionBounds interior, JsonObject placement, JsonObject squaremap)
            throws IOException {
        RegionBounds fixture = fixtureBounds(interior);
        require(
                "complete".equals(text(squaremap, "status"))
                        && squaremap.has("writeBarrierServerTick")
                        && squaremap.has("imageWritesSubmitted")
                        && squaremap.has("imageWritesExecuted")
                        && squaremap.get("imageWritesSubmitted").getAsLong()
                                == squaremap.get("imageWritesExecuted").getAsLong(),
                "Renderer calibration requires the completed live map/write barrier");
        require(
                SquaremapCollector.VERSION.equals(text(squaremap, "version")),
                "Renderer calibration squaremap version differs");
        require(
                POLICY.equals(text(placement, "policyVersion"))
                        && placement.has("fixtureBounds")
                        && placement.get("fixtureBounds").equals(fixture.toJson().get("interior"))
                        && placement.has("primaryInteriorBounds")
                        && placement
                                .get("primaryInteriorBounds")
                                .equals(interior.toJson().get("interior")),
                "Renderer calibration placement bounds differ from this scored interior");
        Path run = runDirectory.toAbsolutePath().normalize();
        String tilesPath = text(squaremap, "tilesPath");
        require(
                !tilesPath.isBlank() && !tilesPath.contains("\\") && !tilesPath.contains(":"),
                "Renderer calibration tile path must be bundle-relative");
        Path tiles = run.resolve(tilesPath).normalize();
        require(
                tiles.startsWith(run.resolve("runtime/squaremap"))
                        && Files.isDirectory(tiles, LinkOption.NOFOLLOW_LINKS)
                        && tiles.toRealPath().equals(tiles),
                "Renderer calibration tiles must remain inside the owned squaremap runtime");
        JsonObject result = placement.deepCopy();
        result.addProperty("status", "incomplete");
        result.addProperty("samplePolicyVersion", POLICY);
        result.addProperty("squaremapVersion", SquaremapCollector.VERSION);
        result.addProperty(
                "squaremapWriteBarrierServerTick",
                squaremap.get("writeBarrierServerTick").getAsInt());
        JsonObject raster =
                SquaremapCollector.stitch(
                        tiles,
                        squaremap.get("fullDetailZoom").getAsInt(),
                        fixture,
                        run.resolve("images/renderer-calibration.png"),
                        run);
        BufferedImage image = ImageIO.read(run.resolve("images/renderer-calibration.png").toFile());
        require(
                image != null && image.getWidth() == 16 && image.getHeight() == 8,
                "Renderer calibration crop must be 16x8");
        JsonArray materials = new JsonArray();
        TreeSet<String> allColors = new TreeSet<>();
        for (Swatch swatch : swatches(interior)) {
            JsonObject material = describe(swatch);
            JsonArray samples = new JsonArray();
            TreeSet<String> colors = new TreeSet<>();
            for (int z = swatch.minZ; z < swatch.maxZExclusive; z++) {
                for (int x = swatch.minX; x < swatch.maxXExclusive; x++) {
                    int u = x - fixture.minX(), v = z - fixture.minZ(), argb = image.getRGB(u, v);
                    require(
                            (argb >>> 24) == 255,
                            "Renderer calibration contains an uncovered material pixel");
                    String rgb = String.format("#%06x", argb & 0xffffff);
                    colors.add(rgb);
                    allColors.add(rgb);
                    JsonObject sample = new JsonObject();
                    sample.addProperty("x", x);
                    sample.addProperty("z", z);
                    sample.addProperty("pixelU", u);
                    sample.addProperty("pixelV", v);
                    sample.addProperty("argb", String.format("#%08x", argb));
                    sample.addProperty("rgb", rgb);
                    sample.addProperty("alpha", argb >>> 24);
                    samples.add(sample);
                }
            }
            JsonArray distinct = new JsonArray();
            colors.forEach(distinct::add);
            material.add("sampleColors", samples);
            material.add("distinctRgb", distinct);
            materials.add(material);
        }
        result.add("colorSamples", materials);
        result.addProperty("distinctRgbCount", allColors.size());
        result.add("raster", raster);
        result.addProperty(
                "coordinateMapping",
                "Calibration pixel(u,v)=(fixture.minX+u,fixture.minZ+v); one pixel per column; north up; east right; south down. Own 16x8 bounds, never the scored interior bounds.");
        result.addProperty(
                "appearanceAcceptance",
                "Measured vanilla material renderer colors for explicit review; no image baseline is approved or automatically accepted.");
        result.addProperty("status", "complete");
        Files.createDirectories(run.resolve("data"));
        FoundationFiles.writeRecord(run.resolve("data/renderer-calibration.json"), result);
        return result;
    }

    private static JsonObject describe(Swatch swatch) {
        JsonObject result = new JsonObject();
        result.addProperty("id", swatch.id);
        result.addProperty("blockId", swatch.blockId);
        result.addProperty("minX", swatch.minX);
        result.addProperty("minZ", swatch.minZ);
        result.addProperty("maxXExclusive", swatch.maxXExclusive);
        result.addProperty("maxZExclusive", swatch.maxZExclusive);
        if (swatch.id.equals("oak_leaves")) {
            result.addProperty("persistent", true);
            result.addProperty("waterlogged", false);
        }
        if (swatch.id.equals("water")) {
            result.addProperty("source", true);
        }
        return result;
    }

    private static BlockState state(String id) {
        return switch (id) {
            case "grass_block" -> Blocks.GRASS_BLOCK.defaultBlockState();
            case "oak_leaves" ->
                    Blocks.OAK_LEAVES
                            .defaultBlockState()
                            .setValue(BlockStateProperties.PERSISTENT, true)
                            .setValue(BlockStateProperties.WATERLOGGED, false);
            case "water" -> Blocks.WATER.defaultBlockState();
            case "ice" -> Blocks.ICE.defaultBlockState();
            case "snow_block" -> Blocks.SNOW_BLOCK.defaultBlockState();
            case "sand" -> Blocks.SAND.defaultBlockState();
            case "stone" -> Blocks.STONE.defaultBlockState();
            default -> throw new IllegalArgumentException("Unknown renderer calibration material");
        };
    }

    private static void set(ServerLevel level, int x, int y, int z, BlockState state) {
        BlockPos pos = new BlockPos(x, y, z);
        require(
                level.setBlock(pos, state, Block.UPDATE_CLIENTS)
                        || level.getBlockState(pos).equals(state),
                "Renderer calibration block write failed");
    }

    private static String text(JsonObject value, String key) {
        return value != null && value.has(key) && value.get(key).isJsonPrimitive()
                ? value.get(key).getAsString()
                : "";
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalStateException(message);
        }
    }
}
