package com.github.intplex.test;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.terrain.IncompleteEarthChunk;
import com.github.intplex.earth.terrain.TileGenerationFailure;

import dev.architectury.event.events.common.LifecycleEvent;
import dev.architectury.event.events.common.TickEvent;

import net.minecraft.core.BlockPos;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.NbtIo;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ChunkMap;
import net.minecraft.server.level.ChunkResult;
import net.minecraft.server.level.TicketType;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.chunk.storage.RegionFile;
import net.minecraft.world.level.chunk.storage.RegionStorageInfo;
import net.minecraft.world.level.storage.LevelResource;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Properties;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;

/** Two separate server processes reopen the same on-disk world. */
public final class WorldOutageRegression {
    private static final ChunkPos TARGET = new ChunkPos(128, 128);
    private static final BlockPos PARTIAL_WRITE =
            new BlockPos(TARGET.getMinBlockX(), 64, TARGET.getMinBlockZ());
    private static final BlockPos SENTINEL = new BlockPos(0, 64, 0);
    private static final AtomicInteger generationAttempts = new AtomicInteger();
    private static String phase;
    private static OutageTileFixture tiles;
    private static volatile ChunkAccess attemptedChunk;
    private static CompletableFuture<ChunkResult<ChunkAccess>> request;
    private static Path world;
    private static int completedAt = -1;
    private static boolean stopping;
    private static boolean passed;
    private static Throwable error;

    public static boolean installIfRequested() {
        phase = System.getProperty("terrarium.outageWorldPhase");
        if (phase == null) {
            return false;
        }
        require(phase.equals("outage") || phase.equals("reload"), "Unknown test phase: " + phase);
        LifecycleEvent.SERVER_STARTED.register(server -> guarded(server, () -> start(server)));
        TickEvent.SERVER_POST.register(server -> guarded(server, () -> tick(server)));
        LifecycleEvent.SERVER_STOPPED.register(WorldOutageRegression::stopped);
        Thread watchdog =
                new Thread(
                        () -> {
                            try {
                                Thread.sleep(120_000);
                                System.err.println("WORLD_OUTAGE_TEST_TIMEOUT");
                                // A regressed generation future can also deadlock Minecraft's
                                // shutdown hook. Bound only this disposable test JVM's lifetime.
                                Runtime.getRuntime().halt(2);
                            } catch (InterruptedException ignored) {
                                Thread.currentThread().interrupt();
                            }
                        },
                        "outage-test-timeout");
        watchdog.setDaemon(true);
        watchdog.start();
        return true;
    }

    private static void start(MinecraftServer server) throws Exception {
        world = server.getWorldPath(LevelResource.ROOT).toAbsolutePath().normalize();
        var level = server.overworld();
        var chunks = level.getChunkSource();
        if (phase.equals("outage")) {
            level.getChunk(0, 0)
                    .setBlockState(SENTINEL, Blocks.DIAMOND_BLOCK.defaultBlockState(), 0);
            ChunkAccess saved = chunks.getChunk(TARGET.x, TARGET.z, ChunkStatus.BIOMES, true);
            saved.markUnsaved();
            var save = ChunkMap.class.getDeclaredMethod("save", ChunkAccess.class);
            save.setAccessible(true);
            require(
                    Boolean.TRUE.equals(save.invoke(chunks.chunkMap, saved)),
                    "Could not save initial BIOMES stage");
            server.saveEverything(true, true, true);
            CompoundTag baseline = chunks.chunkMap.read(TARGET).join().orElseThrow();
            require(
                    baseline.getString("Status").orElseThrow().equals("minecraft:biomes"),
                    "Unexpected baseline stage");
            try (var output =
                    new DataOutputStream(Files.newOutputStream(Path.of("baseline-target.nbt")))) {
                NbtIo.write(baseline, output);
            }
        } else {
            require(
                    Files.isRegularFile(world.resolve("level.dat")),
                    "Reload did not open the saved world");
            require(
                    readTargetFromDisk().equals(readBaseline()),
                    "Failed generation changed the saved chunk");
            require(
                    level.getBlockState(SENTINEL).is(Blocks.DIAMOND_BLOCK),
                    "Existing world edit was not preserved");
        }
        tiles = new OutageTileFixture(Path.of("tile-fixture-cache"), phase.equals("outage"));
        // UNKNOWN lookup tickets expire after only a few ticks. Keep the chunk
        // requested throughout the real backoff, as a nearby player would.
        chunks.addTicketWithRadius(TicketType.FORCED, TARGET, 0);
        // Submit from outside the server thread: it must keep ticking while the
        // real ChunkMap/holder/task pipeline resolves the request.
        request =
                CompletableFuture.supplyAsync(() ->
                                chunks.getChunkFuture(TARGET.x, TARGET.z, ChunkStatus.FULL, true))
                        .thenCompose(future -> future);
    }

    public static void beforeNoise(ChunkAccess chunk) {
        if (tiles == null || !chunk.getPos().equals(TARGET)) {
            return;
        }
        generationAttempts.incrementAndGet();
        attemptedChunk = chunk;
        require(
                !chunk.getBlockState(PARTIAL_WRITE).is(Blocks.GOLD_BLOCK),
                "Partial failed-stage edit survived reload");
        if (phase.equals("outage")) {
            // Make a real partial mutation before fetching, so persistence tests
            // detect an incorrectly saved failed stage rather than just a label.
            chunk.setBlockState(PARTIAL_WRITE, Blocks.GOLD_BLOCK.defaultBlockState(), 0);
        }
        int height = tiles.sample(TARGET.getMinBlockX(), TARGET.getMinBlockZ());
        require(
                height == EarthGenConfig.mapMetersToTerrainY(1000.0),
                "Recovery used placeholder elevation");
    }

    private static void tick(MinecraftServer server) throws Exception {
        if (request == null || !request.isDone() || stopping) {
            return;
        }
        if (completedAt < 0) {
            ChunkResult<ChunkAccess> result = request.join();
            require(generationAttempts.get() == 1, "Unexpected generation attempt count");
            if (phase.equals("outage")) {
                require(
                        !result.isSuccess() && TileGenerationFailure.fromResult(result) != null,
                        "Outage did not complete as a typed failed request");
                require(
                        tiles.requests.get() == 6 && tiles.usedFiveBackoffs(),
                        "Expected an initial request plus five retries");
                require(
                        attemptedChunk.getPersistedStatus() == ChunkStatus.BIOMES,
                        "Failed step advanced status");
                require(
                        ((IncompleteEarthChunk) attemptedChunk)
                                .terrariumExpanded$generationFailed(),
                        "Partially changed chunk was not excluded from saving");
                require(
                        attemptedChunk.getBlockState(PARTIAL_WRITE).is(Blocks.GOLD_BLOCK),
                        "Test did not mutate the chunk");
            } else {
                require(
                        result.isSuccess()
                                && result.orElse(null).getPersistedStatus() == ChunkStatus.FULL,
                        "Reloaded chunk failed to finish generation");
                require(tiles.requests.get() >= 1, "Reload did not fetch fresh tile data");
                require(
                        !result.orElse(null).getBlockState(PARTIAL_WRITE).is(Blocks.GOLD_BLOCK),
                        "Recovered chunk contains the failed attempt's partial edit");
            }
            MinecraftServer.throwIfFatalException();
            completedAt = server.getTickCount();
        }
        if (server.getTickCount() - completedAt >= 20) {
            require(server.isRunning(), "Server stopped after generation failure");
            require(generationAttempts.get() == 1, "Failed holder retried in place");
            server.saveEverything(true, true, true);
            passed = true;
            stopping = true;
            server.overworld()
                    .getChunkSource()
                    .removeTicketWithRadius(TicketType.FORCED, TARGET, 0);
            server.halt(false);
        }
    }

    private static void stopped(MinecraftServer server) {
        try {
            require(passed && error == null, "Server stopped before the test completed: " + error);
            CompoundTag stored = readTargetFromDisk();
            if (phase.equals("outage")) {
                require(
                        stored.equals(readBaseline()),
                        "Shutdown saved partial failed terrain over the prior stage");
            } else {
                require(
                        stored.getString("Status").orElseThrow().equals("minecraft:full"),
                        "Recovered chunk was not saved as FULL");
            }
            Properties result = new Properties();
            result.setProperty("phase", phase);
            result.setProperty("world", world.toString());
            result.setProperty("httpRequests", Integer.toString(tiles.requests.get()));
            result.setProperty("generationAttempts", Integer.toString(generationAttempts.get()));
            result.setProperty("savedStatus", stored.getString("Status").orElseThrow());
            result.setProperty(
                    "ticksAfterCompletion", Integer.toString(server.getTickCount() - completedAt));
            try (var output = Files.newOutputStream(Path.of(phase + "-passed.properties"))) {
                result.store(output, "Real world outage/reload regression");
            }
            System.out.println("WORLD_OUTAGE_TEST_PASSED phase=" + phase);
        } catch (Throwable failure) {
            failure.printStackTrace();
            error = failure;
        } finally {
            if (tiles != null) {
                tiles.close();
            }
            // Architectury's development launcher has non-daemon worker pools.
            // Exit only after the actual server thread has finished shutdown.
            Thread serverThread = Thread.currentThread();
            new Thread(
                            () -> {
                                try {
                                    serverThread.join(10_000);
                                    if (serverThread.isAlive()) {
                                        Runtime.getRuntime().halt(2);
                                    }
                                    System.exit(error == null ? 0 : 1);
                                } catch (InterruptedException interrupted) {
                                    Thread.currentThread().interrupt();
                                    Runtime.getRuntime().halt(2);
                                }
                            },
                            "outage-test-exit")
                    .start();
        }
    }

    private static CompoundTag readBaseline() throws Exception {
        try (var input =
                new DataInputStream(Files.newInputStream(Path.of("baseline-target.nbt")))) {
            return NbtIo.read(input);
        }
    }

    private static CompoundTag readTargetFromDisk() throws Exception {
        Path directory = world.resolve("region");
        Path file =
                directory.resolve("r." + TARGET.getRegionX() + "." + TARGET.getRegionZ() + ".mca");
        require(Files.isRegularFile(file), "Saved region is missing");
        try (var region =
                        new RegionFile(
                                new RegionStorageInfo("outage-test", Level.OVERWORLD, "chunk"),
                                file,
                                directory,
                                true);
                var input = region.getChunkDataInputStream(TARGET)) {
            require(input != null, "Saved target chunk is missing");
            return NbtIo.read(input);
        }
    }

    private static void guarded(MinecraftServer server, CheckedAction action) {
        try {
            action.run();
        } catch (Throwable failure) {
            failure.printStackTrace();
            error = failure;
            stopping = true;
            server.halt(false);
        }
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError(message);
        }
    }

    @FunctionalInterface
    private interface CheckedAction {
        void run() throws Exception;
    }
}
