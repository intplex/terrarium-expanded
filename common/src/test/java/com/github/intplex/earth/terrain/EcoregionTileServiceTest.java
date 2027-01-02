package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;
import com.sun.net.httpserver.HttpServer;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import javax.imageio.ImageIO;

class EcoregionTileServiceTest {
    @Test
    void reducedTileValidatorUses64By64GridBounds() {
        int max = EarthGenConfig.ECOREGION_REDUCED_TILE_COUNT_PER_AXIS - 1;
        assertTrue(EcoregionTileService.isValidReducedTileKey(new TileKey(0, 0)));
        assertTrue(EcoregionTileService.isValidReducedTileKey(new TileKey(max, max)));
        assertFalse(EcoregionTileService.isValidReducedTileKey(new TileKey(-1, 0)));
        assertFalse(EcoregionTileService.isValidReducedTileKey(new TileKey(0, -1)));
        assertFalse(EcoregionTileService.isValidReducedTileKey(new TileKey(max + 1, 0)));
        assertFalse(EcoregionTileService.isValidReducedTileKey(new TileKey(0, max + 1)));
    }

    @Test
    void uriBuilderTargetsReducedPath() {
        URI uri = EcoregionTileService.buildTileUri(new TileKey(12, 34));
        assertEquals(
                "https://d127t6piqu53ls.cloudfront.net/tiles-reduced/8/12/34.png", uri.toString());
        URI customUri =
                EcoregionTileService.buildTileUri(
                        "https://example.com/biomes/", new TileKey(12, 34));
        assertEquals("https://example.com/biomes/8/12/34.png", customUri.toString());
    }

    @Test
    void defaultMemoryCacheIsReducedForLargerTiles() {
        assertTrue(EcoregionTileService.DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES > 0L);
        assertTrue(
                EcoregionTileService.DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES
                        < TerrariumTileService.DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES);
    }

    @Test
    void productionServicesReuseOfflineTilesAcrossSourceUrls(@TempDir Path gameDir)
            throws Exception {
        Path tilePath = gameDir.resolve("cache/terrarium_expanded/ecoregions/8/12/34.png");
        Files.createDirectories(tilePath.getParent());
        int size = EarthGenConfig.ECOREGION_REDUCED_TILE_SIZE;
        BufferedImage image = new BufferedImage(size, size, BufferedImage.TYPE_INT_RGB);
        image.setRGB(17, 29, 0x123456);
        assertTrue(ImageIO.write(image, "png", tilePath.toFile()));

        AtomicInteger requests = new AtomicInteger();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext(
                "/",
                exchange -> {
                    try (exchange) {
                        requests.incrementAndGet();
                        exchange.sendResponseHeaders(404, -1);
                    }
                });
        server.start();
        ExecutorService executor = Executors.newSingleThreadExecutor();
        try {
            for (String sourcePath : new String[] {"/first", "/second"}) {
                String baseUrl = "http://127.0.0.1:" + server.getAddress().getPort() + sourcePath;
                try (EcoregionTileService service =
                        EcoregionTileService.create(
                                gameDir,
                                baseUrl,
                                new TerrariumRuntimeConfig.TileLayerConfig(0),
                                EcoregionTileService.DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES,
                                0,
                                executor,
                                false)) {
                    EcoregionTile tile =
                            service.requireTileAsync(new TileKey(12, 34))
                                    .toCompletableFuture()
                                    .get(5, TimeUnit.SECONDS);
                    assertEquals(0x123456, tile.sampleColorRgb(17, 29));
                }
            }
            assertEquals(
                    0,
                    requests.get(),
                    "offline tiles must be reused without downloading from either source");
        } finally {
            executor.shutdownNow();
            server.stop(0);
        }
    }
}
