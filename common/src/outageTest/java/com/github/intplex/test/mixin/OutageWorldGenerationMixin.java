package com.github.intplex.test.mixin;

import com.github.intplex.test.WorldOutageRegression;

import net.minecraft.server.level.GenerationChunkHolder;
import net.minecraft.util.StaticCache2D;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.status.ChunkStatusTasks;
import net.minecraft.world.level.chunk.status.ChunkStep;
import net.minecraft.world.level.chunk.status.WorldGenContext;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

import java.util.concurrent.CompletableFuture;

/** Test-only tile dependency in one distant chunk of a disposable flat world. */
@Mixin(ChunkStatusTasks.class)
abstract class OutageWorldGenerationMixin {
    @Inject(method = "generateNoise", at = @At("HEAD"))
    private static void requireTestTile(
            WorldGenContext context,
            ChunkStep step,
            StaticCache2D<GenerationChunkHolder> cache,
            ChunkAccess chunk,
            CallbackInfoReturnable<CompletableFuture<ChunkAccess>> cir) {
        WorldOutageRegression.beforeNoise(chunk);
    }
}
