package com.github.intplex.mixin;

import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.InlandWaterChunkPostProcessor;
import com.github.intplex.earth.terrain.TerrainService;

import net.minecraft.server.level.GenerationChunkHolder;
import net.minecraft.util.StaticCache2D;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.ChunkGenerator;
import net.minecraft.world.level.chunk.ImposterProtoChunk;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.chunk.status.ChunkStatusTasks;
import net.minecraft.world.level.chunk.status.ChunkStep;
import net.minecraft.world.level.chunk.status.WorldGenContext;
import net.minecraft.world.level.levelgen.NoiseBasedChunkGenerator;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

import java.util.concurrent.CompletableFuture;

/** Run supported lake cave infill after feature neighbors finish, before lighting. */
@Mixin(ChunkStatusTasks.class)
abstract class ChunkStatusTasksMixin {
    @Inject(
            method =
                    "light(Lnet/minecraft/world/level/chunk/status/WorldGenContext;Lnet/minecraft/world/level/chunk/status/ChunkStep;Lnet/minecraft/util/StaticCache2D;Lnet/minecraft/world/level/chunk/ChunkAccess;)Ljava/util/concurrent/CompletableFuture;",
            at = @At("HEAD"))
    private static void terrariumExpanded$infillCompleteLakeCavesBeforeLighting(
            WorldGenContext context,
            ChunkStep step,
            StaticCache2D<GenerationChunkHolder> cache,
            ChunkAccess chunk,
            CallbackInfoReturnable<CompletableFuture<ChunkAccess>> cir) {
        // LIGHT also serves loaded chunks. Only unfinished generation may change.
        boolean freshProtoChunk =
                chunk instanceof ProtoChunk && !(chunk instanceof ImposterProtoChunk);
        boolean initializingLight = chunk.getPersistedStatus() == ChunkStatus.INITIALIZE_LIGHT;
        if (!freshProtoChunk || !initializingLight) {
            return;
        }

        ChunkGenerator generator = context.generator();
        if (!(generator instanceof NoiseBasedChunkGenerator noiseGenerator)) {
            return;
        }
        if (!(noiseGenerator.getBiomeSource() instanceof EcoregionBiomeSource)) {
            return;
        }
        boolean earthWaterPlacement = InlandWaterChunkPostProcessor.shouldProcess(noiseGenerator);
        boolean lakeInfillEnabled = TerrainService.waterInfillEnabled();
        if (!earthWaterPlacement || !lakeInfillEnabled) {
            return;
        }

        // The LIGHT dependency includes INITIALIZE_LIGHT radius one. All feature
        // write-neighbors have finished decoration before this owned-chunk pass.
        InlandWaterChunkPostProcessor.infillCompleteLakeCavesBeforeLighting(chunk);
    }
}
