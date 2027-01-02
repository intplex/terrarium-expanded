package com.github.intplex.visualtest;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import net.fabricmc.loader.api.FabricLoader;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.BooleanSupplier;

import javax.imageio.ImageIO;

/**
 * The sole pinned-version access to squaremap internals; completed maps remain inspectable live.
 */
final class SquaremapCollector {
    static final String VERSION = "1.3.2";
    static final String SHA256 = "adf6a7d326b0956b3897b8df538c5e33440ee794e359be0bed2d86011e077c5c";
    static final String POLICY = "squaremap-" + VERSION + "-full-detail-v1";
    private static final String PREFIX = "xyz.jpenilla.squaremap.";

    private SquaremapCollector() {}

    /** Before server creation: newly loaded world configs inherit this exact rectangle. */
    static void configure(RegionBounds bounds, Path run) throws Exception {
        require(
                FabricLoader.getInstance()
                        .getModContainer("squaremap")
                        .orElseThrow()
                        .getMetadata()
                        .getVersion()
                        .getFriendlyString()
                        .equals(VERSION),
                "Pinned squaremap version differs");
        Object config =
                Class.forName(PREFIX + "common.config.Config").getMethod("config").invoke(null);
        Method set =
                config.getClass()
                        .getSuperclass()
                        .getDeclaredMethod("set", String.class, Object.class);
        set.setAccessible(true);
        set.invoke(config, "world-settings.minecraft:overworld.map.enabled", true);
        set.invoke(
                config,
                "world-settings.minecraft:overworld.map.visibility-limits",
                List.of(
                        Map.of(
                                "type",
                                "rectangle",
                                "min-x",
                                bounds.minX(),
                                "min-z",
                                bounds.minZ(),
                                "max-x",
                                bounds.maxXExclusive() - 1,
                                "max-z",
                                bounds.maxZExclusive() - 1)));
        call(config, "save");
        Files.createDirectories(run.resolve("configuration/squaremap"));
        Path generated = run.resolve("runtime/squaremap/config.yml");
        require(Files.isRegularFile(generated), "Squaremap effective configuration missing");
        Files.copy(generated, run.resolve("configuration/squaremap/config.yml"));
    }

    static JsonObject collect(
            ServerExecution server, RegionBounds bounds, Path run, int timeoutTicks)
            throws Exception {
        return collect(server, bounds, bounds, run, timeoutTicks);
    }

    /**
     * Render may include a recorded calibration/padding area; the scored raster always keeps
     * original interior bounds.
     */
    static JsonObject collect(
            ServerExecution server,
            RegionBounds bounds,
            RegionBounds renderBounds,
            Path run,
            int timeoutTicks)
            throws Exception {
        require(timeoutTicks > 0, "Squaremap timeout must be positive");
        require(
                renderBounds.minX() <= bounds.minX()
                        && renderBounds.minZ() <= bounds.minZ()
                        && renderBounds.maxXExclusive() >= bounds.maxXExclusive()
                        && renderBounds.maxZExclusive() >= bounds.maxZExclusive(),
                "Squaremap render bounds must contain the scored interior");
        JsonObject evidence = new JsonObject();
        Path record = run.resolve("configuration/squaremap/render.json");
        evidence.addProperty("status", "incomplete");
        evidence.addProperty("version", VERSION);
        evidence.addProperty("artifactSha256", SHA256);
        evidence.addProperty("samplePolicyVersion", POLICY);
        evidence.addProperty("dimension", "minecraft:overworld");
        evidence.add("bounds", bounds.toJson().get("interior"));
        evidence.add("renderBounds", renderBounds.toJson().get("interior"));
        long interiorColumns =
                (long) (bounds.maxXExclusive() - bounds.minX())
                        * (bounds.maxZExclusive() - bounds.minZ());
        long renderedColumns =
                (long) (renderBounds.maxXExclusive() - renderBounds.minX())
                        * (renderBounds.maxZExclusive() - renderBounds.minZ());
        evidence.addProperty("paddedColumns", renderedColumns - interiorColumns);
        evidence.addProperty(
                "paddingPolicy",
                "Render extent may include explicitly declared observation calibration; surface.png crops to unchanged scored interior");
        evidence.addProperty("startedAt", Instant.now().toString());
        int startedTick = server.compute(s -> s.getTickCount());
        evidence.addProperty("startServerTick", startedTick);
        OperationDeadline deadline = new OperationDeadline(startedTick, timeoutTicks);
        long started = System.nanoTime();
        RenderLog renderLog = null;
        Throwable error = null;
        try {
            renderLog = new RenderLog();
            Object world =
                    server.compute(s -> {
                        try {
                            Object api =
                                    Class.forName(PREFIX + "api.SquaremapProvider")
                                            .getMethod("get")
                                            .invoke(null);
                            return ((Collection<?>) call(api, "mapWorlds"))
                                    .stream()
                                            .filter(w -> {
                                                try {
                                                    return "minecraft:overworld"
                                                            .equals(
                                                                    call(
                                                                            call(w, "identifier"),
                                                                            "asString"));
                                                } catch (Exception failure) {
                                                    throw new IllegalStateException(failure);
                                                }
                                            })
                                            .findFirst()
                                            .orElseThrow(() ->
                                                    new IllegalStateException(
                                                            "Squaremap overworld not enabled"));
                        } catch (Exception failure) {
                            throw new IllegalStateException(
                                    "Cannot resolve squaremap dimension", failure);
                        }
                    });
            Object config = call(world, "config");
            require(
                    !(boolean) field(config, "BACKGROUND_RENDER_ENABLED"),
                    "Background rendering must be disabled");
            require(
                    !(boolean) field(config, "PLAYER_TRACKER_ENABLED"),
                    "Player overlays must be disabled");
            require(
                    !(boolean) field(config, "SPAWN_MARKER_ICON_ENABLED"),
                    "Spawn overlays must be disabled");
            int zoom = (int) field(config, "ZOOM_MAX");
            Path tiles = ((Path) call(world, "tilesPath")).toAbsolutePath().normalize();
            require(
                    tiles.startsWith(run.resolve("runtime/squaremap").toAbsolutePath().normalize()),
                    "Map tiles escaped owned run");
            assertFreshTiles(tiles);
            evidence.addProperty("tilesPath", relative(run, tiles));
            evidence.addProperty("fullDetailZoom", zoom);
            JsonObject settings = new JsonObject();
            for (String name :
                    List.of(
                            "MAP_ENABLED",
                            "MAP_MAX_HEIGHT",
                            "MAP_ITERATE_UP",
                            "MAP_BIOMES",
                            "MAP_BIOMES_BLEND",
                            "MAP_GLASS_CLEAR",
                            "MAP_WATER_CLEAR",
                            "MAP_WATER_CHECKERBOARD",
                            "MAP_LAVA_CHECKERBOARD",
                            "ZOOM_MAX",
                            "BACKGROUND_RENDER_ENABLED",
                            "PLAYER_TRACKER_ENABLED",
                            "SPAWN_MARKER_ICON_ENABLED",
                            "MAX_RENDER_THREADS")) {
                settings.add(name, new com.google.gson.Gson().toJsonTree(field(config, name)));
            }
            settings.addProperty(
                    "shading",
                    "squaremap vanilla north-neighbor slope and water-depth shading; no color overrides");
            settings.addProperty("heightPolicy", "actual world build limits; MAP_MAX_HEIGHT=-1");
            evidence.add("effectiveSettings", settings);
            Object manager = call(world, "renderManager");
            require(
                    !(boolean) call(manager, "isRendering"),
                    "Unrelated squaremap render already active");
            // FullRender enumerates disk region files; save generated chunks before scanning.
            server.run(
                    s -> require(s.saveEverything(true, true, true), "Pre-map server save failed"));
            evidence.addProperty("preRenderSaveCompleted", true);
            FoundationFiles.writeRecord(record, evidence);
            String command = "squaremap fullrender minecraft:overworld";
            Object[] active =
                    server.compute(s -> {
                        s.getCommands()
                                .performPrefixedCommand(s.createCommandSourceStack(), command);
                        try {
                            Object pair = field(manager, "activeRender");
                            require(pair != null, "Squaremap command did not start a render");
                            return new Object[] {call(pair, "left"), call(pair, "right")};
                        } catch (Exception failure) {
                            throw new IllegalStateException("Squaremap command failed", failure);
                        }
                    });
            Object render = active[0];
            Future<?> renderFuture = (Future<?>) active[1];
            require(
                    render.getClass().getName().equals(PREFIX + "common.task.render.FullRender"),
                    "Unexpected render type");
            evidence.addProperty("command", command);
            evidence.addProperty("renderStarted", true);
            FoundationFiles.writeRecord(record, evidence);
            await(server, renderFuture::isDone, deadline);
            renderFuture.get();
            require(
                    !(boolean) call(manager, "isRendering"),
                    "Completed Future with active manager");
            int processedChunks = (int) call(render, "processedChunks"),
                    totalChunks = (int) call(render, "totalChunks");
            int processedRegions = (int) call(render, "processedRegions"),
                    totalRegions = (int) call(render, "totalRegions");
            evidence.addProperty("processedChunks", processedChunks);
            evidence.addProperty("totalChunks", totalChunks);
            evidence.addProperty("processedRegions", processedRegions);
            evidence.addProperty("totalRegions", totalRegions);
            validateRenderCounters(
                    renderBounds, totalChunks, processedChunks, totalRegions, processedRegions);
            evidence.addProperty(
                    "processedChunksSemantics",
                    "Pinned AbstractRender.mapChunkColumn also increments processedChunks for a null north-neighbor sentinel in each of 32 X columns per tile, including X columns outside visibility. totalChunks is exact render-extent containing chunks; processedChunks may include up to 32 sentinels per tile. Exact scored column coverage is independently verified from decoded PNGs.");
            require(
                    "RUNNING".equals(field(render, "state").toString()),
                    "Render was stopped/cancelled");
            evidence.addProperty("renderCompleted", true);
            evidence.addProperty(
                    "renderEndServerTick", (int) server.compute(s -> s.getTickCount()));
            Object imageIo = field(world, "imageIOExecutor");
            CompletableFuture<Void> barrier =
                    enqueueWriteBarrier((ExecutorService) field(imageIo, "executor"));
            await(server, barrier::isDone, deadline);
            barrier.join();
            long submitted = ((AtomicLong) field(imageIo, "submittedTasks")).get();
            long executed = ((AtomicLong) field(imageIo, "executedTasks")).get();
            require(
                    submitted == executed && submitted == totalRegions,
                    "Image write queue not fully drained");
            require(
                    renderLog.failures.isEmpty(),
                    "Squaremap logged renderer/image-write failures: " + renderLog.failures);
            require(
                    renderLog.messages.stream()
                            .anyMatch(m ->
                                    m.contains("Finished rendering map for minecraft:overworld")),
                    "Missing squaremap terminal completion log");
            evidence.addProperty("imageWritesSubmitted", submitted);
            evidence.addProperty("imageWritesExecuted", executed);
            evidence.addProperty(
                    "writeBarrier",
                    "FIFO sentinel on pinned single-thread ImageIOExecutor after render Future; counters equal");
            evidence.addProperty(
                    "writeBarrierServerTick", (int) server.compute(s -> s.getTickCount()));
            FoundationFiles.writeRecord(record, evidence);
            CompletableFuture<JsonObject> encoded =
                    CompletableFuture.supplyAsync(() -> {
                        try {
                            return stitch(
                                    tiles, zoom, bounds, run.resolve("images/surface.png"), run);
                        } catch (IOException failure) {
                            throw new java.io.UncheckedIOException(failure);
                        }
                    });
            await(server, encoded::isDone, deadline);
            evidence.add("raster", encoded.join());
            evidence.addProperty("status", "complete");
            return evidence;
        } catch (Throwable failure) {
            error = failure;
            evidence.addProperty("failure", failure.toString());
            throw failure;
        } finally {
            Throwable finalizationError = null;
            JsonArray messages = new JsonArray(), failures = new JsonArray();
            if (renderLog != null) {
                try {
                    renderLog.close();
                } catch (Throwable failure) {
                    finalizationError = failure;
                }
                renderLog.messages.forEach(messages::add);
                renderLog.failures.forEach(failures::add);
            }
            evidence.add("rendererMessages", messages);
            evidence.add("rendererFailures", failures);
            evidence.addProperty("finishedAt", Instant.now().toString());
            evidence.addProperty("durationMillis", (System.nanoTime() - started) / 1_000_000);
            try {
                evidence.addProperty("endServerTick", (int) server.compute(s -> s.getTickCount()));
            } catch (Throwable failure) {
                evidence.addProperty("endServerTickUnavailable", failure.toString());
                finalizationError = retainFailure(finalizationError, failure);
            }
            if (finalizationError != null) {
                evidence.addProperty("finalizationFailure", finalizationError.toString());
            }
            try {
                FoundationFiles.writeRecord(record, evidence);
            } catch (Throwable failure) {
                finalizationError = retainFailure(finalizationError, failure);
            }
            if (finalizationError != null) {
                if (error != null) {
                    error.addSuppressed(finalizationError);
                } else {
                    throw new IllegalStateException(
                            "Could not finalize Squaremap evidence", finalizationError);
                }
            }
        }
    }

    private static void await(
            ServerExecution server, BooleanSupplier complete, OperationDeadline deadline)
            throws Exception {
        int remaining = deadline.remaining(server.compute(s -> s.getTickCount()));
        server.await(
                () -> {
                    deadline.checkWall();
                    return complete.getAsBoolean();
                },
                remaining);
    }

    private static Throwable retainFailure(Throwable original, Throwable additional) {
        if (original == null) {
            return additional;
        }
        original.addSuppressed(additional);
        return original;
    }

    /** Keep log4j implementation access version-isolated without adding a production dependency. */
    private static final class RenderLog implements AutoCloseable {
        private final CopyOnWriteArrayList<String> messages = new CopyOnWriteArrayList<>();
        private final CopyOnWriteArrayList<String> failures = new CopyOnWriteArrayList<>();
        private final Object logger;
        private final Object appender;
        private final Class<?> appenderType;

        @SuppressWarnings({"unchecked", "rawtypes"})
        RenderLog() throws Exception {
            logger =
                    Class.forName("org.apache.logging.log4j.LogManager")
                            .getMethod("getLogger", String.class)
                            .invoke(null, "squaremap");
            appenderType = Class.forName("org.apache.logging.log4j.core.Appender");
            String name = "terrarium-squaremap-evidence-" + java.util.UUID.randomUUID();
            appender =
                    Proxy.newProxyInstance(
                            appenderType.getClassLoader(),
                            new Class<?>[] {appenderType},
                            (proxy, method, args) -> {
                                return switch (method.getName()) {
                                    case "getName", "toString" -> name;
                                    case "hashCode" -> System.identityHashCode(proxy);
                                    case "equals" -> proxy == args[0];
                                    case "isStarted", "ignoreExceptions" -> true;
                                    case "isStopped" -> false;
                                    case "getState" ->
                                            Enum.valueOf(
                                                    (Class<Enum>) method.getReturnType(),
                                                    "STARTED");
                                    case "append" -> {
                                        Object event = args[0];
                                        String level = call(event, "getLevel").toString();
                                        String message =
                                                (String)
                                                        call(
                                                                call(event, "getMessage"),
                                                                "getFormattedMessage");
                                        Object thrown = call(event, "getThrown");
                                        messages.add(level + ": " + message);
                                        if (List.of("WARN", "ERROR", "FATAL").contains(level)
                                                || thrown != null) {
                                            failures.add(
                                                    level
                                                            + ": "
                                                            + message
                                                            + (thrown == null ? "" : " " + thrown));
                                        }
                                        yield null;
                                    }
                                    default -> null;
                                };
                            });
            logger.getClass().getMethod("addAppender", appenderType).invoke(logger, appender);
        }

        @Override
        public void close() throws Exception {
            logger.getClass().getMethod("removeAppender", appenderType).invoke(logger, appender);
        }
    }

    static CompletableFuture<Void> enqueueWriteBarrier(ExecutorService executor) {
        CompletableFuture<Void> barrier = new CompletableFuture<>();
        executor.execute(() -> barrier.complete(null));
        return barrier;
    }

    static void validateRenderCounters(
            RegionBounds bounds,
            int totalChunks,
            int processedChunks,
            int totalRegions,
            int processedRegions) {
        require(
                totalRegions == requiredTileCount(bounds) && processedRegions == totalRegions,
                "Bounded render region coverage differs");
        require(
                totalChunks == bounds.interiorChunkCount()
                        && processedChunks >= totalChunks
                        && processedChunks <= totalChunks + 32 * totalRegions,
                "Bounded render chunk coverage differs");
    }

    static void assertFreshTiles(Path tiles) throws IOException {
        if (!Files.isDirectory(tiles)) {
            throw new IOException("Missing squaremap tiles: " + tiles);
        }
        try (var walk = Files.walk(tiles)) {
            if (walk.anyMatch(
                    p -> Files.isRegularFile(p) && p.getFileName().toString().endsWith(".png"))) {
                throw new IOException("Refusing stale squaremap tiles: " + tiles);
            }
        }
    }

    static JsonObject stitch(Path tiles, int zoom, RegionBounds bounds, Path output, Path run)
            throws IOException {
        BufferedImage raster =
                new BufferedImage(
                        bounds.maxXExclusive() - bounds.minX(),
                        bounds.maxZExclusive() - bounds.minZ(),
                        BufferedImage.TYPE_INT_ARGB);
        JsonArray inventory = new JsonArray();
        for (int rz = Math.floorDiv(bounds.minZ(), 512);
                rz <= Math.floorDiv(bounds.maxZExclusive() - 1, 512);
                rz++) {
            for (int rx = Math.floorDiv(bounds.minX(), 512);
                    rx <= Math.floorDiv(bounds.maxXExclusive() - 1, 512);
                    rx++) {
                Path tile = tiles.resolve(Integer.toString(zoom)).resolve(rx + "_" + rz + ".png");
                if (!Files.isRegularFile(tile)) {
                    throw new IOException("Missing full-detail tile: " + tile);
                }
                BufferedImage decoded = ImageIO.read(tile.toFile());
                if (decoded == null || decoded.getWidth() != 512 || decoded.getHeight() != 512) {
                    throw new IOException("Invalid squaremap tile: " + tile);
                }
                for (int z = Math.max(bounds.minZ(), rz * 512);
                        z < Math.min(bounds.maxZExclusive(), (rz + 1) * 512);
                        z++) {
                    for (int x = Math.max(bounds.minX(), rx * 512);
                            x < Math.min(bounds.maxXExclusive(), (rx + 1) * 512);
                            x++) {
                        int argb = decoded.getRGB(Math.floorMod(x, 512), Math.floorMod(z, 512));
                        if ((argb >>> 24) != 255) {
                            throw new IOException(
                                    "Uncovered/translucent squaremap column ("
                                            + x
                                            + ","
                                            + z
                                            + ") in "
                                            + tile);
                        }
                        raster.setRGB(x - bounds.minX(), z - bounds.minZ(), argb);
                    }
                }
                JsonObject item = new JsonObject();
                item.addProperty("regionX", rx);
                item.addProperty("regionZ", rz);
                item.addProperty("path", relative(run, tile));
                item.addProperty("sha256", FoundationFiles.sha256(tile));
                item.addProperty("bytes", Files.size(tile));
                inventory.add(item);
            }
        }
        Files.createDirectories(output.getParent());
        if (!ImageIO.write(raster, "PNG", output.toFile())) {
            throw new IOException("No PNG encoder");
        }
        JsonObject result = new JsonObject();
        result.addProperty("path", relative(run, output));
        result.addProperty("sha256", FoundationFiles.sha256(output));
        result.addProperty("width", raster.getWidth());
        result.addProperty("height", raster.getHeight());
        result.addProperty("coveredColumns", (long) raster.getWidth() * raster.getHeight());
        result.addProperty("complete", true);
        result.add("tiles", inventory);
        result.addProperty(
                "coordinates",
                "pixel(u,v)=(minX+u,minZ+v); east right; south down; north up; one pixel per column");
        return result;
    }

    private static int requiredTileCount(RegionBounds b) {
        return (Math.floorDiv(b.maxXExclusive() - 1, 512) - Math.floorDiv(b.minX(), 512) + 1)
                * (Math.floorDiv(b.maxZExclusive() - 1, 512) - Math.floorDiv(b.minZ(), 512) + 1);
    }

    private static Object call(Object receiver, String name) throws Exception {
        Method method = receiver.getClass().getMethod(name);
        method.setAccessible(true);
        return method.invoke(receiver);
    }

    private static Object field(Object receiver, String name) throws Exception {
        for (Class<?> type = receiver.getClass(); type != null; type = type.getSuperclass()) {
            try {
                Field field = type.getDeclaredField(name);
                field.setAccessible(true);
                return field.get(receiver);
            } catch (NoSuchFieldException ignored) {
            }
        }
        throw new NoSuchFieldException(receiver.getClass().getName() + "." + name);
    }

    private static String relative(Path run, Path file) {
        return run.toAbsolutePath()
                .normalize()
                .relativize(file.toAbsolutePath().normalize())
                .toString()
                .replace('\\', '/');
    }

    private static void require(boolean valid, String message) {
        if (!valid) {
            throw new IllegalStateException(message);
        }
    }
}
