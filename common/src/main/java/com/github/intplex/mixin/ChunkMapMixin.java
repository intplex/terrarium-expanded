package com.github.intplex.mixin;

import com.github.intplex.earth.terrain.IncompleteEarthChunk;
import com.github.intplex.earth.terrain.TileGenerationFailure;

import net.minecraft.server.level.ChunkMap;
import net.minecraft.server.level.GenerationChunkHolder;
import net.minecraft.util.StaticCache2D;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.ImposterProtoChunk;
import net.minecraft.world.level.chunk.ProtoChunk;
import net.minecraft.world.level.chunk.status.ChunkStep;
import net.minecraft.world.level.chunk.status.WorldGenContext;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.Redirect;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

import java.util.concurrent.CompletableFuture;

@Mixin(ChunkMap.class)
abstract class ChunkMapMixin {
    @Redirect(
            method = "applyStep",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/world/level/chunk/status/ChunkStep;apply(Lnet/minecraft/world/level/chunk/status/WorldGenContext;Lnet/minecraft/util/StaticCache2D;Lnet/minecraft/world/level/chunk/ChunkAccess;)Ljava/util/concurrent/CompletableFuture;"))
    private CompletableFuture<ChunkAccess> terrariumExpanded$containTileFailure(
            ChunkStep step,
            WorldGenContext context,
            StaticCache2D<GenerationChunkHolder> cache,
            ChunkAccess chunk) {
        CompletableFuture<ChunkAccess> result;
        try {
            result = step.apply(context, cache, chunk);
        } catch (RuntimeException failure) {
            if (TileGenerationFailure.fromException(failure) == null) {
                throw failure;
            }
            // Bypass ChunkMap's synchronous fatal-error handler. The holder turns
            // this specific failure into a normal unsuccessful ChunkResult.
            result = CompletableFuture.failedFuture(failure);
        }
        return result.whenComplete((ignored, failure) -> {
            if (TileGenerationFailure.fromException(failure) != null
                    && chunk instanceof ProtoChunk
                    && !(chunk instanceof ImposterProtoChunk)) {
                ((IncompleteEarthChunk) chunk).terrariumExpanded$markGenerationFailed();
            }
        });
    }

    @Inject(method = "save", at = @At("HEAD"), cancellable = true)
    private void terrariumExpanded$discardFailedGeneration(
            ChunkAccess chunk, CallbackInfoReturnable<Boolean> cir) {
        if (((IncompleteEarthChunk) chunk).terrariumExpanded$generationFailed()) {
            cir.setReturnValue(false);
        }
    }
}
