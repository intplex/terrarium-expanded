package com.github.intplex.mixin;

import com.github.intplex.earth.terrain.FailedChunkGeneration;
import com.github.intplex.earth.terrain.TileGenerationFailure;

import net.minecraft.server.level.ChunkMap;
import net.minecraft.server.level.ChunkResult;
import net.minecraft.server.level.GeneratingChunkMap;
import net.minecraft.server.level.GenerationChunkHolder;
import net.minecraft.util.StaticCache2D;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.chunk.status.ChunkStep;

import org.spongepowered.asm.mixin.Final;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.Unique;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.Redirect;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicReference;
import java.util.concurrent.atomic.AtomicReferenceArray;
import java.util.function.BiFunction;

@Mixin(GenerationChunkHolder.class)
abstract class GenerationChunkHolderMixin implements FailedChunkGeneration {
    @Shadow @Final private AtomicReference<ChunkStatus> startedWork;

    @Shadow @Final
    private AtomicReferenceArray<CompletableFuture<ChunkResult<ChunkAccess>>> futures;

    @Unique private volatile TileGenerationFailure terrariumExpanded$failure;
    @Unique private volatile ChunkStatus terrariumExpanded$failedStep;

    @Redirect(
            method = "applyStep",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Ljava/util/concurrent/CompletableFuture;handle(Ljava/util/function/BiFunction;)Ljava/util/concurrent/CompletableFuture;"))
    private CompletableFuture<ChunkResult<ChunkAccess>> terrariumExpanded$failWithoutCrashing(
            CompletableFuture<ChunkAccess> future,
            BiFunction<ChunkAccess, Throwable, ChunkResult<ChunkAccess>> vanillaHandler,
            ChunkStep step,
            GeneratingChunkMap map,
            StaticCache2D<GenerationChunkHolder> cache) {
        return future.handle((chunk, failure) -> {
            TileGenerationFailure unavailable = TileGenerationFailure.fromException(failure);
            if (unavailable == null) {
                return vanillaHandler.apply(chunk, failure);
            }
            terrariumExpanded$failedStep = step.targetStatus();
            terrariumExpanded$failure = unavailable;
            terrariumExpanded$completeFailedFutures(step.targetStatus().getIndex(), unavailable);
            return unavailable.result();
        });
    }

    @Override
    public void terrariumExpanded$failPendingGeneration(TileGenerationFailure failure) {
        terrariumExpanded$failure = failure;
        ChunkStatus running = startedWork.get();
        // Do not complete an in-flight step owned by another task: its success
        // handler must still be able to complete its own future normally.
        terrariumExpanded$completeFailedFutures(
                running == null ? 0 : running.getIndex() + 1, failure);
    }

    @Unique
    private void terrariumExpanded$completeFailedFutures(
            int fromIndex, TileGenerationFailure failure) {
        for (int index = fromIndex; index < futures.length(); index++) {
            CompletableFuture<ChunkResult<ChunkAccess>> pending = futures.get(index);
            if (pending != null) {
                pending.complete(failure.result());
            }
        }
    }

    @Inject(method = "getOrCreateFuture", at = @At("RETURN"))
    private void terrariumExpanded$closeRacingRequest(
            ChunkStatus status,
            CallbackInfoReturnable<CompletableFuture<ChunkResult<ChunkAccess>>> cir) {
        TileGenerationFailure failure = terrariumExpanded$failure;
        ChunkStatus running = startedWork.get();
        ChunkStatus failedStep = terrariumExpanded$failedStep;
        if (failure != null
                && (running == null
                        || status.isAfter(running)
                        || failedStep != null && status.isOrAfter(failedStep))) {
            cir.getReturnValue().complete(failure.result());
        }
    }

    @Inject(method = "scheduleChunkGenerationTask", at = @At("HEAD"), cancellable = true)
    private void terrariumExpanded$rejectFailedHolder(
            ChunkStatus status,
            ChunkMap map,
            CallbackInfoReturnable<CompletableFuture<ChunkResult<ChunkAccess>>> cir) {
        if (terrariumExpanded$failure != null) {
            cir.setReturnValue(
                    CompletableFuture.completedFuture(terrariumExpanded$failure.result()));
        }
    }

    @Inject(method = "applyStep", at = @At("HEAD"), cancellable = true)
    private void terrariumExpanded$rejectFailedStep(
            ChunkStep step,
            GeneratingChunkMap map,
            StaticCache2D<GenerationChunkHolder> cache,
            CallbackInfoReturnable<CompletableFuture<ChunkResult<ChunkAccess>>> cir) {
        if (terrariumExpanded$failure != null) {
            cir.setReturnValue(
                    CompletableFuture.completedFuture(terrariumExpanded$failure.result()));
        }
    }
}
