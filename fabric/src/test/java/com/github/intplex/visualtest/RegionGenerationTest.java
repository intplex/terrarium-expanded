package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import net.minecraft.server.level.ChunkResult;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;

class RegionGenerationTest {
    @Test
    void aFailedFullResultIsReportedWhileAnotherChunkIsStillPending() {
        var pending = new CompletableFuture<ChunkResult<String>>();
        var failed =
                CompletableFuture.completedFuture(
                        ChunkResult.<String>error("missing geographic input"));
        IllegalStateException failure =
                assertThrows(
                        IllegalStateException.class,
                        () -> RegionGeneration.batchComplete(List.of(pending, failed)));
        assertTrue(failure.getMessage().contains("missing geographic input"));
        assertFalse(pending.isDone());
    }

    @Test
    void exceptionalChunkRequestCannotHideBehindAnotherPendingChunk() {
        var pending = new CompletableFuture<ChunkResult<String>>();
        var original = new IllegalStateException("chunk worker failed");
        var failed = CompletableFuture.<ChunkResult<String>>failedFuture(original);
        CompletionException failure =
                assertThrows(
                        CompletionException.class,
                        () -> RegionGeneration.batchComplete(List.of(pending, failed)));
        assertSame(original, failure.getCause());
    }

    @Test
    void fullBatchRequiresEverySuccessfulRequest() {
        var complete = CompletableFuture.completedFuture(ChunkResult.of("chunk"));
        var pending = new CompletableFuture<ChunkResult<String>>();
        assertFalse(RegionGeneration.batchComplete(List.of(complete, pending)));
        pending.complete(ChunkResult.of("second chunk"));
        assertTrue(RegionGeneration.batchComplete(List.of(complete, pending)));
    }
}
