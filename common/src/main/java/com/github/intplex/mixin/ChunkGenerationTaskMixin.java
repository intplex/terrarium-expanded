package com.github.intplex.mixin;

import com.github.intplex.earth.terrain.FailedChunkGeneration;
import com.github.intplex.earth.terrain.TileGenerationFailure;

import net.minecraft.server.level.ChunkGenerationTask;
import net.minecraft.server.level.ChunkResult;
import net.minecraft.server.level.GenerationChunkHolder;
import net.minecraft.world.level.chunk.ChunkAccess;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;

import java.util.concurrent.CompletableFuture;

@Mixin(ChunkGenerationTask.class)
abstract class ChunkGenerationTaskMixin {
    @Shadow
    public abstract GenerationChunkHolder getCenter();

    @Redirect(
            method = {"scheduleChunkInLayer", "waitForScheduledLayer"},
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Ljava/util/concurrent/CompletableFuture;getNow(Ljava/lang/Object;)Ljava/lang/Object;"))
    private Object terrariumExpanded$propagateUnavailableDependency(
            CompletableFuture<ChunkResult<ChunkAccess>> future, Object fallback) {
        ChunkResult<ChunkAccess> result = future.getNow(null);
        TileGenerationFailure failure = TileGenerationFailure.fromResult(result);
        if (failure != null) {
            ((FailedChunkGeneration) getCenter()).terrariumExpanded$failPendingGeneration(failure);
        }
        // Vanilla cancels the task on this unsuccessful result and releases all
        // generation claims. Complete its callers too, so none remain parked.
        return result == null ? fallback : result;
    }
}
