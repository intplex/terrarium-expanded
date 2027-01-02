package com.github.intplex.test;

import com.github.intplex.earth.terrain.IncompleteEarthChunk;
import com.github.intplex.earth.terrain.TileGenerationFailure;
import com.github.intplex.earth.terrain.TileUnavailableException;
import com.llamalad7.mixinextras.injector.wrapoperation.Operation;
import com.mojang.serialization.Lifecycle;

import net.minecraft.CrashReport;
import net.minecraft.ReportedException;
import net.minecraft.core.MappedRegistry;
import net.minecraft.core.Registry;
import net.minecraft.core.RegistryAccess;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.Bootstrap;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.dedicated.DedicatedServer;
import net.minecraft.server.level.ChunkGenerationTask;
import net.minecraft.server.level.ChunkMap;
import net.minecraft.server.level.ChunkResult;
import net.minecraft.server.level.GeneratingChunkMap;
import net.minecraft.server.level.GenerationChunkHolder;
import net.minecraft.server.level.ServerChunkCache;
import net.minecraft.util.StaticCache2D;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.LevelHeightAccessor;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.biome.BiomeGenerationSettings;
import net.minecraft.world.level.biome.BiomeSpecialEffects;
import net.minecraft.world.level.biome.Biomes;
import net.minecraft.world.level.biome.MobSpawnSettings;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.PalettedContainerFactory;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.UpgradeData;
import net.minecraft.world.level.chunk.status.ChunkPyramid;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.chunk.status.ChunkStep;
import net.minecraft.world.level.chunk.status.WorldGenContext;

import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.function.BooleanSupplier;

/** Runs against transformed Minecraft classes, before starting a server or opening a save. */
public final class OutageIntegrationChecks {
    public static void run() {
        try {
            Bootstrap.bootStrap();
            Class.forName(
                    ChunkMap.class.getName()); // Validate the interception and save guard too.
            checkGenerationBoundary();
            checkRequiredChunkBoundary();
            checkServerTickBoundary();
            checkCancellation(false);
            checkCancellation(true);
            checkRestartRecovery(ChunkStatus.EMPTY);
            checkRestartRecovery(ChunkStatus.STRUCTURE_REFERENCES);
            System.out.println("TERRARIUM_OUTAGE_TEST_PASSED");
            System.exit(0);
        } catch (Throwable failure) {
            failure.printStackTrace();
            System.exit(1);
        }
    }

    private static void checkGenerationBoundary() throws Exception {
        // The guarded methods don't touch ChunkMap fields. Bypass its constructor
        // here so this test cannot open a region file or start a server.
        ChunkMap map = allocateWithoutConstructor(ChunkMap.class);
        TestMap fixture = new TestMap(false);
        ProtoChunk chunk =
                new ProtoChunk(
                        new ChunkPos(0, 0),
                        UpgradeData.EMPTY,
                        LevelHeightAccessor.create(0, 16),
                        fixture.palettes,
                        null);
        chunk.setPersistedStatus(ChunkStatus.STRUCTURE_STARTS);
        ChunkStep template =
                ChunkPyramid.GENERATION_PYRAMID.getStepTo(ChunkStatus.STRUCTURE_STARTS);
        Method boundary =
                Arrays.stream(ChunkMap.class.getDeclaredMethods())
                        .filter(method ->
                                method.getName().contains("containTileFailure")
                                        && method.getParameterCount() == 4)
                        .findFirst()
                        .orElseThrow();
        boundary.setAccessible(true);
        Method save = ChunkMap.class.getDeclaredMethod("save", ChunkAccess.class);
        save.setAccessible(true);
        for (boolean async : new boolean[] {false, true}) {
            CompletableFuture<ChunkAccess> pending = new CompletableFuture<>();
            ChunkStep failed =
                    new ChunkStep(
                            template.targetStatus(),
                            template.directDependencies(),
                            template.accumulatedDependencies(),
                            template.blockStateWriteRadius(),
                            (context, step, cache, current) -> {
                                if (!async) {
                                    throw new ReportedException(
                                            CrashReport.forThrowable(
                                                    new TileUnavailableException(
                                                            "synchronous tile outage"),
                                                    "generating structures"));
                                }
                                return pending;
                            });
            @SuppressWarnings("unchecked")
            CompletableFuture<ChunkAccess> result =
                    (CompletableFuture<ChunkAccess>)
                            boundary.invoke(map, failed, (WorldGenContext) null, null, chunk);
            pending.completeExceptionally(
                    new CompletionException(
                            new TileUnavailableException("asynchronous tile outage")));
            require(
                    result.isCompletedExceptionally(),
                    "generation failure was converted to a successful chunk");
            require(
                    ((IncompleteEarthChunk) chunk).terrariumExpanded$generationFailed(),
                    "partial chunk was not flagged");
            require(
                    Boolean.FALSE.equals(save.invoke(map, chunk)),
                    "failed chunk reached region persistence");
        }
        IllegalStateException bug =
                new IllegalStateException(
                        "worldgen programming error",
                        new TileUnavailableException("earlier unrelated outage"));
        ChunkAccess existing =
                allocateWithoutConstructor(net.minecraft.world.level.chunk.LevelChunk.class);
        ChunkStep loadingFailure =
                new ChunkStep(
                        template.targetStatus(),
                        template.directDependencies(),
                        template.accumulatedDependencies(),
                        template.blockStateWriteRadius(),
                        (context, step, cache, current) -> {
                            throw new TileUnavailableException("loading an existing chunk");
                        });
        boundary.invoke(map, loadingFailure, null, null, existing);
        require(
                !((IncompleteEarthChunk) existing).terrariumExpanded$generationFailed(),
                "an existing player-built chunk must not be excluded from saving");
        ChunkStep broken =
                new ChunkStep(
                        template.targetStatus(),
                        template.directDependencies(),
                        template.accumulatedDependencies(),
                        template.blockStateWriteRadius(),
                        (context, step, cache, current) -> {
                            throw bug;
                        });
        try {
            boundary.invoke(map, broken, null, null, chunk);
            throw new AssertionError("programming error was swallowed");
        } catch (InvocationTargetException expected) {
            require(expected.getCause() == bug, "programming error was replaced");
        }
    }

    private static void checkServerTickBoundary() throws Exception {
        MinecraftServer server = allocateWithoutConstructor(DedicatedServer.class);
        Method guard =
                Arrays.stream(MinecraftServer.class.getDeclaredMethods())
                        .filter(method ->
                                method.getName().contains("handleUnavailableRequiredChunk")
                                        && method.getParameterCount() == 3)
                        .findFirst()
                        .orElseThrow();
        guard.setAccessible(true);
        Operation<Void> unavailable =
                args -> {
                    throw new ReportedException(
                            CrashReport.forThrowable(
                                    new TileUnavailableException("required chunk is unavailable"),
                                    "ticking entity"));
                };
        guard.invoke(server, null, (BooleanSupplier) () -> true, unavailable);
        IllegalStateException bug =
                new IllegalStateException(
                        "tick programming error",
                        new TileUnavailableException("earlier unrelated outage"));
        Operation<Void> broken =
                args -> {
                    throw bug;
                };
        try {
            guard.invoke(server, null, (BooleanSupplier) () -> true, broken);
            throw new AssertionError("unrelated tick error was swallowed");
        } catch (InvocationTargetException expected) {
            require(expected.getCause() == bug, "tick programming error was replaced");
        }
    }

    private static void checkRequiredChunkBoundary() throws Exception {
        ServerChunkCache source = allocateWithoutConstructor(ServerChunkCache.class);
        Method guard =
                Arrays.stream(ServerChunkCache.class.getDeclaredMethods())
                        .filter(method -> method.getName().contains("preserveUnavailableReason"))
                        .findFirst()
                        .orElseThrow();
        guard.setAccessible(true);
        TileUnavailableException cause = new TileUnavailableException("test");
        ChunkResult<ChunkAccess> unavailable = new TileGenerationFailure(cause).result();
        require(
                guard.invoke(source, unavailable, null, 0, 0, ChunkStatus.FULL, false) == null,
                "optional chunk lookup must still return null");
        try {
            guard.invoke(source, unavailable, null, 0, 0, ChunkStatus.FULL, true);
            throw new AssertionError("required chunk lookup lost its recoverable error");
        } catch (InvocationTargetException expected) {
            require(expected.getCause() == cause, "required lookup lost its typed failure");
        }
        require(
                guard.invoke(
                                source,
                                ChunkResult.error(unavailable.getError()),
                                null,
                                0,
                                0,
                                ChunkStatus.FULL,
                                true)
                        == null,
                "ordinary vanilla errors must not be classified by matching their text");
    }

    private static <T> T allocateWithoutConstructor(Class<T> type) throws Exception {
        var field = sun.misc.Unsafe.class.getDeclaredField("theUnsafe");
        field.setAccessible(true);
        return type.cast(((sun.misc.Unsafe) field.get(null)).allocateInstance(type));
    }

    private static void checkCancellation(boolean asynchronous) throws Exception {
        TestMap map = new TestMap(asynchronous);
        ChunkPos centerPos = new ChunkPos(0, 0);
        ChunkGenerationTask task = ChunkGenerationTask.create(map, ChunkStatus.BIOMES, centerPos);
        TestHolder center = map.holders.get(centerPos.toLong());
        Method getFuture =
                GenerationChunkHolder.class.getDeclaredMethod(
                        "getOrCreateFuture", ChunkStatus.class);
        getFuture.setAccessible(true);
        @SuppressWarnings("unchecked")
        CompletableFuture<ChunkResult<ChunkAccess>> requested =
                (CompletableFuture<ChunkResult<ChunkAccess>>)
                        getFuture.invoke(center, ChunkStatus.BIOMES);

        CompletableFuture<?> wait = task.runUntilWait();
        if (asynchronous) {
            require(
                    wait != null && !wait.isDone(),
                    "task should be waiting for the in-flight tile");
            require(!requested.isDone(), "a pending download must not complete the chunk");
            require(
                    map.holders.values().stream()
                            .flatMap(holder -> holder.generationSaveDependencies.stream())
                            .anyMatch(dependency -> !dependency.isDone()),
                    "in-flight generation must retain its save dependency");
            map.failedStep.completeExceptionally(
                    new TileUnavailableException("synthetic DNS outage"));
            wait.join();
            wait = task.runUntilWait();
        }
        require(wait == null, "failed generation should cancel rather than wait forever");
        require(requested.isDone(), "dependent chunk request was left hanging");
        require(!requested.join().isSuccess(), "failed generation was reported as successful");
        require(
                TileGenerationFailure.fromResult(requested.join()) != null,
                "typed failure reason was lost");
        require(
                map.holders.values().stream()
                        .anyMatch(holder -> !holder.generationSaveDependencies.isEmpty()),
                "generation did not register save synchronization");
        for (TestHolder holder : map.holders.values()) {
            require(
                    holder.generationSaveDependencies.stream().allMatch(CompletableFuture::isDone),
                    "generation claim leaked: " + holder.getPos());
        }
        TestHolder failed = map.holders.get(new ChunkPos(1, 0).toLong());
        require(failed.getLatestStatus() == ChunkStatus.EMPTY, "failed step advanced chunk status");
        // Reproduce a waiter publishing its status future after failure cleanup.
        CompletableFuture<?> late =
                (CompletableFuture<?>) getFuture.invoke(failed, ChunkStatus.STRUCTURE_STARTS);
        require(
                late.isDone() && !((ChunkResult<?>) late.join()).isSuccess(),
                "late waiter for the failed step was left hanging");
        MinecraftServer.throwIfFatalException();
    }

    private static void checkRestartRecovery(ChunkStatus savedStatus) {
        // A restart drops failed holders and reloads the last safely saved stage.
        // The vanilla scheduler then generates only the remaining stages.
        ChunkPos centerPos = new ChunkPos(0, 0);
        TestMap recovered = new TestMap(false);
        recovered.outage = false;
        recovered.savedStatus = savedStatus;
        ChunkGenerationTask retry =
                ChunkGenerationTask.create(recovered, ChunkStatus.BIOMES, centerPos);
        require(retry.runUntilWait() == null, "recovered generation did not finish");
        require(
                recovered.holders.get(centerPos.toLong()).getLatestStatus() == ChunkStatus.BIOMES,
                "reloaded chunk did not recover");
        require(
                recovered.generatedStages.contains(ChunkStatus.BIOMES),
                "missing stage was not generated");
        require(
                recovered.generatedStages.stream().allMatch(status -> status.isAfter(savedStatus)),
                "a safely saved stage was unnecessarily regenerated");
        MinecraftServer.throwIfFatalException();
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError(message);
        }
    }

    private static final class TestHolder extends GenerationChunkHolder {
        private final List<CompletableFuture<?>> generationSaveDependencies =
                new CopyOnWriteArrayList<>();

        TestHolder(ChunkPos pos) {
            super(pos);
            updateHighestAllowedStatus(null);
        }

        @Override
        public int getTicketLevel() {
            return 33;
        }

        @Override
        public int getQueueLevel() {
            return 33;
        }

        @Override
        protected void addSaveDependency(CompletableFuture<?> dependency) {
            // Vanilla completes this dependency when the generation reference count reaches zero.
            generationSaveDependencies.add(dependency);
        }
    }

    private static final class TestMap implements GeneratingChunkMap {
        final Map<Long, TestHolder> holders = new HashMap<>();
        final Map<Long, ProtoChunk> chunks = new HashMap<>();
        final CompletableFuture<ChunkAccess> failedStep = new CompletableFuture<>();
        final boolean asynchronous;
        final PalettedContainerFactory palettes;
        final Set<ChunkStatus> generatedStages = new HashSet<>();
        ChunkStatus savedStatus = ChunkStatus.EMPTY;
        boolean outage = true;

        TestMap(boolean asynchronous) {
            this.asynchronous = asynchronous;
            MappedRegistry<Biome> registry =
                    new MappedRegistry<>(Registries.BIOME, Lifecycle.stable());
            Registry.register(
                    registry,
                    Biomes.PLAINS,
                    new Biome.BiomeBuilder()
                            .hasPrecipitation(false)
                            .temperature(0.5F)
                            .downfall(0)
                            .specialEffects(new BiomeSpecialEffects.Builder().waterColor(0).build())
                            .mobSpawnSettings(MobSpawnSettings.EMPTY)
                            .generationSettings(BiomeGenerationSettings.EMPTY)
                            .build());
            palettes =
                    PalettedContainerFactory.create(
                            new RegistryAccess.ImmutableRegistryAccess(List.of(registry.freeze())));
        }

        @Override
        public GenerationChunkHolder acquireGeneration(long pos) {
            TestHolder holder =
                    holders.computeIfAbsent(pos, key -> new TestHolder(new ChunkPos(key)));
            holder.increaseGenerationRefCount();
            return holder;
        }

        @Override
        public void releaseGeneration(GenerationChunkHolder holder) {
            holder.decreaseGenerationRefCount();
        }

        @Override
        public CompletableFuture<ChunkAccess> applyStep(
                GenerationChunkHolder holder,
                ChunkStep step,
                StaticCache2D<GenerationChunkHolder> cache) {
            ProtoChunk chunk =
                    chunks.computeIfAbsent(
                            holder.getPos().toLong(),
                            key -> {
                                ProtoChunk loaded =
                                        new ProtoChunk(
                                                holder.getPos(),
                                                UpgradeData.EMPTY,
                                                LevelHeightAccessor.create(0, 16),
                                                palettes,
                                                null);
                                loaded.setPersistedStatus(savedStatus);
                                return loaded;
                            });
            require(chunk instanceof IncompleteEarthChunk, "chunk save guard Mixin did not apply");
            if (outage
                    && holder.getPos().equals(new ChunkPos(1, 0))
                    && step.targetStatus() == ChunkStatus.STRUCTURE_STARTS) {
                if (!asynchronous) {
                    failedStep.completeExceptionally(
                            new TileUnavailableException("synthetic DNS outage"));
                }
                return failedStep;
            }
            if (step.targetStatus().isAfter(chunk.getPersistedStatus())) {
                generatedStages.add(step.targetStatus());
                chunk.setPersistedStatus(step.targetStatus());
            }
            return CompletableFuture.completedFuture(chunk);
        }

        @Override
        public ChunkGenerationTask scheduleGenerationTask(ChunkStatus status, ChunkPos pos) {
            throw new AssertionError("unexpected reschedule");
        }

        @Override
        public void runGenerationTasks() {}
    }
}
