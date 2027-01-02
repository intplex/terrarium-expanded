package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;

import net.minecraft.server.level.ChunkResult;

import org.junit.jupiter.api.Test;

import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;

class TileGenerationFailureTest {
    @Test
    void recognizesTheExplicitFailureType() {
        var unavailable = new TileUnavailableException("tile unavailable");
        assertSame(unavailable, TileGenerationFailure.fromException(unavailable).exception());
        assertNull(TileGenerationFailure.fromException(null));
    }

    @Test
    void unpacksTheCompletableFutureTransportWrapper() {
        var unavailable = new TileUnavailableException("tile unavailable");
        var future = CompletableFuture.failedFuture(unavailable).thenApply(value -> value);
        CompletionException failure = assertThrows(CompletionException.class, future::join);
        assertSame(unavailable, TileGenerationFailure.fromException(failure).exception());
    }

    @Test
    void doesNotSearchArbitraryCauses() {
        var unavailable = new TileUnavailableException("tile unavailable");
        assertNull(
                TileGenerationFailure.fromException(
                        new IllegalStateException("unrelated failure", unavailable)));
        assertNull(
                TileGenerationFailure.fromException(
                        new RuntimeException() {
                            @Override
                            public Throwable getCause() {
                                throw new AssertionError(
                                        "must not inspect an unrelated exception's cause");
                            }
                        }));
    }

    @Test
    void vanillaFailedResultKeepsTypedDataWhenMapped() {
        var failure = new TileGenerationFailure(new TileUnavailableException("tile unavailable"));
        ChunkResult<Integer> result =
                failure.<String>result()
                        .map(value -> {
                            throw new AssertionError("mapping must not run on a failed chunk");
                        });
        assertInstanceOf(ChunkResult.Fail.class, result);
        assertFalse(result.isSuccess());
        assertSame(failure, TileGenerationFailure.fromResult(result));
        assertEquals("tile unavailable", result.getError());
    }

    @Test
    void identicalErrorTextDoesNotIdentifyATileFailure() {
        var failure =
                new TileGenerationFailure(
                        new TileUnavailableException("Terrarium tile unavailable: test"));
        assertNull(TileGenerationFailure.fromResult(ChunkResult.error(failure.get())));
        assertNull(TileGenerationFailure.fromResult(ChunkResult.of("chunk")));
        assertNull(TileGenerationFailure.fromResult(null));
    }
}
