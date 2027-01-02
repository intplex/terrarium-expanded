package com.github.intplex.test;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.terrain.EcoregionTileService;
import com.github.intplex.earth.terrain.SurfaceWaterTileService;
import com.github.intplex.earth.terrain.TerrainService;
import com.github.intplex.earth.terrain.TerrainServices;
import com.github.intplex.earth.terrain.TerrariumTileService;
import com.github.intplex.earth.terrain.TileUnavailableException;
import com.sun.net.httpserver.HttpServer;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicInteger;

import javax.imageio.ImageIO;

/** Real HTTP/retry/PNG/cache pipeline, with an entirely local tile endpoint. */
public final class OutageTileFixture implements AutoCloseable {
    public final AtomicInteger requests = new AtomicInteger();
    private final List<Long> requestTimes = new CopyOnWriteArrayList<>();
    private final HttpServer endpoint;
    private final TerrariumTileService tiles;

    public OutageTileFixture(Path directory, boolean unavailable) throws Exception {
        BufferedImage image = new BufferedImage(256, 256, BufferedImage.TYPE_INT_RGB);
        for (int x = 0; x < 256; x++) {
            for (int z = 0; z < 256; z++) {
                image.setRGB(x, z, (32768 + 1000) << 8);
            }
        }
        ByteArrayOutputStream encoded = new ByteArrayOutputStream();
        if (!ImageIO.write(image, "png", encoded)) {
            throw new IOException("PNG writer unavailable");
        }
        byte[] png = encoded.toByteArray();
        endpoint = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        endpoint.createContext(
                "/",
                exchange -> {
                    requestTimes.add(System.nanoTime());
                    requests.incrementAndGet();
                    byte[] body = unavailable ? new byte[] {0} : png;
                    try (exchange) {
                        exchange.sendResponseHeaders(unavailable ? 503 : 200, body.length);
                        exchange.getResponseBody().write(body);
                    }
                });
        endpoint.start();
        String address = "http://127.0.0.1:" + endpoint.getAddress().getPort();
        // Keep the fixture in its own package: NeoForge forbids split packages
        // across the production and test modules. Reflection accesses only the
        // existing service factory and service-override seam.
        var create =
                TerrariumTileService.class.getDeclaredMethod(
                        "create", Path.class, int.class, String.class);
        create.setAccessible(true);
        tiles =
                (TerrariumTileService)
                        create.invoke(null, directory, EarthGenConfig.DEFAULT_ZOOM, address);
        var override =
                TerrainServices.class.getDeclaredMethod(
                        "overrideServicesForTesting",
                        TerrariumTileService.class,
                        TerrariumTileService.class,
                        EcoregionTileService.class,
                        SurfaceWaterTileService.class);
        override.setAccessible(true);
        override.invoke(null, tiles, null, null, null);
    }

    public int sample(int blockX, int blockZ) {
        try {
            return TerrainService.terrainYAtXZ(blockX, blockZ);
        } catch (TileUnavailableException failure) {
            System.out.println("WORLD_OUTAGE_FETCH_EXHAUSTED requests=" + requests.get());
            throw failure;
        }
    }

    public boolean usedFiveBackoffs() {
        if (requestTimes.size() != 6) {
            return false;
        }
        for (int attempt = 1; attempt <= 5; attempt++) {
            long elapsedMillis =
                    (requestTimes.get(attempt) - requestTimes.get(attempt - 1)) / 1_000_000L;
            if (elapsedMillis < (500L << (attempt - 1)) - 25) {
                return false;
            }
        }
        return true;
    }

    @Override
    public void close() {
        endpoint.stop(0);
        tiles.close();
    }
}
