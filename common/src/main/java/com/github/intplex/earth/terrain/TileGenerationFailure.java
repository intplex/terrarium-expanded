package com.github.intplex.earth.terrain;

import net.minecraft.ReportedException;
import net.minecraft.server.level.ChunkResult;

import java.util.concurrent.CompletionException;
import java.util.function.Supplier;

/** Typed error data carried by vanilla ChunkResult.Fail, including through map(). */
public record TileGenerationFailure(TileUnavailableException exception)
        implements Supplier<String> {
    @Override
    public String get() {
        return exception.getMessage();
    }

    public <T> ChunkResult<T> result() {
        return ChunkResult.error(this);
    }

    public static TileGenerationFailure fromResult(ChunkResult<?> result) {
        return result instanceof ChunkResult.Fail<?> failed
                        && failed.error() instanceof TileGenerationFailure failure
                ? failure
                : null;
    }

    public static TileGenerationFailure fromException(Throwable failure) {
        // Unpack the known transport containers at the generation/tick boundary.
        // Do not search arbitrary exception causes or interpret error messages.
        if (failure instanceof CompletionException) {
            failure = failure.getCause();
        }
        if (failure instanceof ReportedException reported) {
            failure = reported.getReport().getException();
        }
        return failure instanceof TileUnavailableException unavailable
                ? new TileGenerationFailure(unavailable)
                : null;
    }
}
