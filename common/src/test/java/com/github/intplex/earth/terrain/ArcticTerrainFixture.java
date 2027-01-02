package com.github.intplex.earth.terrain;

import com.github.intplex.TerrariumExpanded;
import com.github.intplex.earth.EarthGenConfig;
import com.google.gson.JsonParser;
import com.mojang.serialization.JsonOps;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.Executors;
import java.util.zip.GZIPOutputStream;

import javax.imageio.ImageIO;

/** Offline decoded-source fixtures shared by Minecraft block tests and cold preview processes. */
public final class ArcticTerrainFixture {
    private static final String COASTLINE_URL = "http://127.0.0.1:1/arctic-generation-test";
    private static final int[][] OCEAN_COLUMNS = {
        {-13308, -29503}, {-11787, -26759}, {-12459, -25504}
    };
    private static final int[][] LAND_COLUMNS = {
        {-13514, -29295}, {-12165, -26103}, {-12099, -26318}, {-12744, -26931}, {-11610, -26656}
    };
    private static final int[] RECOVERED_LAND_COLUMN = {-11665, -26526};
    private static final int[] NEGATIVE_GAP_COLUMN = {-6938, -19328};

    private ArcticTerrainFixture() {}

    public static List<int[]> oceanColumns() {
        return Arrays.stream(OCEAN_COLUMNS).map(int[]::clone).toList();
    }

    public static List<int[]> landColumns() {
        return Arrays.stream(LAND_COLUMNS).map(int[]::clone).toList();
    }

    public static int[] recoveredLandColumn() {
        return RECOVERED_LAND_COLUMN.clone();
    }

    public static int[] negativeGapColumn() {
        return NEGATIVE_GAP_COLUMN.clone();
    }

    public static void install(Path gameDirectory) throws IOException {
        Path config = Files.createDirectories(gameDirectory.resolve("config"));
        Files.writeString(
                config.resolve(TerrariumRuntimeConfig.FILE_NAME),
                "tiles.coastline.base_url=" + COASTLINE_URL);
        Set<TileKey> regions = new LinkedHashSet<>();
        List<int[]> columns = new ArrayList<>(classifiedLandColumns());
        columns.addAll(Arrays.asList(OCEAN_COLUMNS));
        for (int[] column : columns) {
            for (int dx : new int[] {-64, 0, 64}) {
                for (int dz : new int[] {-64, 0, 64}) {
                    regions.add(
                            new TileKey(
                                    (column[0] + dx + 32768) >> 10,
                                    (column[1] + dz + 32768) >> 10));
                }
            }
        }
        for (TileKey region : regions) {
            Path file =
                    OsmCoastlineResolver.cacheRoot(gameDirectory, COASTLINE_URL)
                            .resolve(region.x() + "/" + region.y() + ".bin.gz");
            Files.createDirectories(file.getParent());
            Files.write(file, syntheticCoastline(region));
        }
        // Use the installed mod's initializer. Only tile transports are replaced;
        // the bundled recovery registry remains untouched.
        TerrariumExpanded.init(gameDirectory);
        var profile =
                EarthGenerationProfile.CODEC
                        .codec()
                        .parse(
                                JsonOps.INSTANCE,
                                JsonParser.parseString(
                                        "{\"zoom\":8,\"inland_water\":{\"enabled\":false}}"))
                        .getOrThrow();
        TerrainServices.syncEarthProfile(profile);
        byte[] zeroElevation = png(256, BufferedImage.TYPE_INT_RGB, 0x800000);
        byte[] depth = png(256, BufferedImage.TYPE_INT_RGB, (32768 - 200) << 8);
        Map<Integer, TerrariumTileService> sources = new LinkedHashMap<>();
        sources.put(6, terrainService(gameDirectory, "coarse-depth", 6, depth));
        sources.put(7, terrainService(gameDirectory, "legacy-zero-depth", 7, zeroElevation));
        for (int zoom = 9; zoom <= 12; zoom++) {
            int sourceZoom = zoom;
            sources.put(
                    zoom,
                    TerrariumTileService.forTesting(
                            new TerrariumTileService.Config(
                                    gameDirectory.resolve("finer-" + zoom),
                                    Executors.newSingleThreadExecutor(),
                                    key -> finerLandTile(key, sourceZoom),
                                    8,
                                    0,
                                    zoom)));
        }
        byte[] ecoregions = png(1024, BufferedImage.TYPE_INT_RGB, 0x112233);
        byte[] dryWater = png(256, BufferedImage.TYPE_INT_ARGB, 0xFFFFFFFF);
        TerrainServices.overrideSupplementalTerrainServicesForTesting(
                TerrariumTileService.forTesting(
                        new TerrariumTileService.Config(
                                gameDirectory.resolve("primary"),
                                Executors.newSingleThreadExecutor(),
                                ArcticTerrainFixture::primaryTerrainTile,
                                8,
                                0,
                                8)),
                sources,
                EcoregionTileService.forTesting(
                        new EcoregionTileService.Config(
                                gameDirectory.resolve("ecoregions"),
                                Executors.newSingleThreadExecutor(),
                                key -> ecoregions,
                                8,
                                0)),
                SurfaceWaterTileService.forTesting(
                        new SurfaceWaterTileService.Config(
                                gameDirectory.resolve("water"),
                                Executors.newSingleThreadExecutor(),
                                key -> dryWater,
                                8,
                                0,
                                EarthGenConfig.waterSourceZoomForWorldZoom(8))));
    }

    private static TerrariumTileService terrainService(
            Path gameDirectory, String name, int zoom, byte[] bytes) {
        return TerrariumTileService.forTesting(
                new TerrariumTileService.Config(
                        gameDirectory.resolve(name),
                        Executors.newSingleThreadExecutor(),
                        key -> bytes,
                        8,
                        0,
                        zoom));
    }

    private static byte[] png(int edge, int type, int color) throws IOException {
        BufferedImage image = new BufferedImage(edge, edge, type);
        int[] pixels = new int[edge * edge];
        Arrays.fill(pixels, color);
        image.setRGB(0, 0, edge, edge, pixels, 0, edge);
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        ImageIO.write(image, "png", bytes);
        return bytes.toByteArray();
    }

    private static byte[] syntheticCoastline(TileKey region) throws IOException {
        byte[] flags = new byte[256 * 256];
        Map<Integer, byte[]> patches = new LinkedHashMap<>();
        // Synthetic 17x17-block land controls surrounded by sea exercise the
        // real decoder and sampler without downloading geographic fixtures.
        for (int[] column : classifiedLandColumns()) {
            int radius = column == RECOVERED_LAND_COLUMN ? 32 : 8;
            int left = Math.max(0, ((column[0] + 32768 - radius) << 4) - (region.x() << 14));
            int right =
                    Math.min(16384, ((column[0] + 32768 + radius + 1) << 4) - (region.x() << 14));
            int top = Math.max(0, ((column[1] + 32768 - radius) << 4) - (region.y() << 14));
            int bottom =
                    Math.min(16384, ((column[1] + 32768 + radius + 1) << 4) - (region.y() << 14));
            for (int y = top; y < bottom; y++) {
                for (int x = left; x < right; x++) {
                    int index = (y >> 6) * 256 + (x >> 6);
                    byte[] bits = patches.computeIfAbsent(index, ignored -> new byte[512]);
                    flags[index] = 2;
                    int bit = (y & 63) * 64 + (x & 63);
                    bits[bit >> 3] |= (byte) (0x80 >> (bit & 7));
                }
            }
        }
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (DataOutputStream output = new DataOutputStream(new GZIPOutputStream(bytes))) {
            output.writeInt(0x54584331);
            output.writeByte(region.x());
            output.writeByte(region.y());
            output.write(flags);
            for (int i = 0; i < flags.length; i++) {
                if (flags[i] == 2) {
                    output.write(patches.get(i));
                }
            }
        }
        return bytes.toByteArray();
    }

    private static List<int[]> classifiedLandColumns() {
        List<int[]> columns = new ArrayList<>(Arrays.asList(LAND_COLUMNS));
        columns.add(RECOVERED_LAND_COLUMN);
        columns.add(NEGATIVE_GAP_COLUMN);
        return columns;
    }

    private static byte[] finerLandTile(TileKey key, int zoom) throws IOException {
        BufferedImage image = new BufferedImage(256, 256, BufferedImage.TYPE_INT_RGB);
        for (int y = 0; y < 256; y++) {
            for (int x = 0; x < 256; x++) {
                int worldX = ((key.x() * 256 + x) >> (zoom - 8)) - 32768;
                int worldZ = ((key.y() * 256 + y) >> (zoom - 8)) - 32768;
                double meters;
                if (insideGapSupport(worldX, worldZ)) {
                    meters = gapSourceMeters(zoom, worldX, worldZ);
                } else {
                    meters = zoom == 10 && insideRecoveredLand(worldX, worldZ) ? 900 : 0;
                }
                image.setRGB(x, y, (int) Math.round((32768.0 + meters) * 256.0));
            }
        }
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        ImageIO.write(image, "png", bytes);
        return bytes.toByteArray();
    }

    private static byte[] primaryTerrainTile(TileKey key) throws IOException {
        BufferedImage image = new BufferedImage(256, 256, BufferedImage.TYPE_INT_RGB);
        for (int y = 0; y < 256; y++) {
            for (int x = 0; x < 256; x++) {
                int worldX = key.x() * 256 + x - 32768;
                int worldZ = key.y() * 256 + y - 32768;
                boolean primaryLand =
                        insideRecoveredLand(worldX, worldZ)
                                && (worldX >= RECOVERED_LAND_COLUMN[0] + 14
                                        || worldZ >= RECOVERED_LAND_COLUMN[1] + 12);
                double meters =
                        insideGapSupport(worldX, worldZ)
                                ? worldX == NEGATIVE_GAP_COLUMN[0]
                                                && worldZ == NEGATIVE_GAP_COLUMN[1]
                                        ? -33.97265625
                                        : worldX == NEGATIVE_GAP_COLUMN[0] + 1
                                                        && worldZ == NEGATIVE_GAP_COLUMN[1]
                                                ? -32.109375
                                                : -30
                                : primaryLand ? 600 : 0;
                image.setRGB(x, y, (int) Math.round((32768.0 + meters) * 256.0));
            }
        }
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        ImageIO.write(image, "png", bytes);
        return bytes.toByteArray();
    }

    private static boolean insideRecoveredLand(int x, int z) {
        return Math.abs(x - RECOVERED_LAND_COLUMN[0]) <= 32
                && Math.abs(z - RECOVERED_LAND_COLUMN[1]) <= 32;
    }

    private static boolean insideNegativeGap(int x, int z) {
        return x >= NEGATIVE_GAP_COLUMN[0] - 5
                && x <= NEGATIVE_GAP_COLUMN[0]
                && z >= NEGATIVE_GAP_COLUMN[1] - 3
                && z <= NEGATIVE_GAP_COLUMN[1];
    }

    private static double gapSourceMeters(int zoom, int x, int z) {
        int gx = NEGATIVE_GAP_COLUMN[0], gz = NEGATIVE_GAP_COLUMN[1];
        // Exact decoded Terrarium pixels retained by the 2027-01-02 Greenland
        // investigation. The nearest anchors first become positive at different
        // source levels; their common zoom-twelve values must be sampled again.
        if (x == gx && z == gz) {
            return switch (zoom) {
                case 9 -> -34.07421875;
                case 10 -> -33.71484375;
                case 11 -> -33.46484375;
                default -> -33.47265625;
            };
        }
        if (x == gx && z == gz - 4) {
            return switch (zoom) {
                case 9 -> -22.8515625;
                case 10 -> 3249.234375;
                case 11 -> 3249.3671875;
                default -> 3249.4375;
            };
        }
        if (x == gx && z == gz + 1) {
            return switch (zoom) {
                case 9 -> -36.3203125;
                case 10 -> -36.0390625;
                case 11 -> -35.8359375;
                default -> 3248.46484375;
            };
        }
        if (x == gx + 1 && z == gz) {
            return switch (zoom) {
                case 9 -> -32.265625;
                case 10 -> 3248.82421875;
                case 11 -> 3248.8515625;
                default -> 3248.87109375;
            };
        }
        return insideNegativeGap(x, z) || z == gz + 1 && x <= gx && zoom < 12
                ? -30.0
                : zoom >= 10 ? 3248.82421875 : -30.0;
    }

    private static boolean insideGapSupport(int x, int z) {
        return Math.abs(x - NEGATIVE_GAP_COLUMN[0]) <= 8
                && Math.abs(z - NEGATIVE_GAP_COLUMN[1]) <= 8;
    }
}
