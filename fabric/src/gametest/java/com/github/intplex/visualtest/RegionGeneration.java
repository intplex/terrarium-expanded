package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

import net.minecraft.server.level.ChunkResult;
import net.minecraft.server.level.TicketType;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.status.ChunkStatus;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;

/** Ordered, bounded FULL requests shared by graphical and headless observations. */
final class RegionGeneration {
    private RegionGeneration() {}

    /**
     * Tickets remain held on success or failure; the caller must release them in its outer finally.
     */
    static void generate(
            ServerExecution execution,
            List<ChunkPos> chunks,
            int concurrency,
            int timeoutTicks,
            JsonObject region)
            throws Exception {
        if (chunks.isEmpty() || concurrency < 1 || concurrency > 8 || timeoutTicks <= 0) {
            throw new IllegalArgumentException(
                    "Generation requires chunks, concurrency 1..8 and a positive timeout");
        }
        int startedTick = execution.compute(server -> server.getTickCount());
        long started = System.nanoTime();
        OperationDeadline deadline = new OperationDeadline(startedTick, timeoutTicks);
        var source = execution.compute(server -> server.overworld().getChunkSource());
        Throwable error = null;
        try {
            for (int offset = 0; offset < chunks.size(); offset += concurrency) {
                deadline.checkWall();
                List<ChunkPos> positions =
                        chunks.subList(offset, Math.min(offset + concurrency, chunks.size()));
                execution.run(server ->
                        positions.forEach(
                                pos -> source.addRegionTicket(TicketType.FORCED, pos, 0, pos)));
                List<CompletableFuture<ChunkResult<ChunkAccess>>> batch = new ArrayList<>();
                // This asynchronous API marshals requests itself. Calling it on the server thread
                // can
                // synchronously wait for generation, preventing the coordinator from enforcing
                // deadlines.
                for (ChunkPos pos : positions) {
                    batch.add(source.getChunkFuture(pos.x, pos.z, ChunkStatus.FULL, true));
                }
                int remaining =
                        deadline.remaining(execution.compute(server -> server.getTickCount()));
                execution.await(
                        () -> {
                            deadline.checkWall();
                            return batchComplete(batch);
                        },
                        remaining);
            }
        } catch (Throwable failure) {
            error = failure;
            throw failure;
        } finally {
            region.addProperty("startedTick", startedTick);
            region.addProperty("durationMillis", (System.nanoTime() - started) / 1_000_000);
            try {
                region.add(
                        "completion",
                        execution.compute(
                                server -> EarthWorldEvidence.inspectFootprint(server, chunks)));
                region.addProperty(
                        "completedTick", (int) execution.compute(server -> server.getTickCount()));
            } catch (Throwable failure) {
                region.addProperty("completionFailure", failure.toString());
                if (error == null) {
                    throw failure;
                }
                error.addSuppressed(failure);
            }
        }
        require(
                region.getAsJsonObject("completion").get("complete").getAsBoolean(),
                "Region contains missing, non-FULL or failed Earth chunks");
    }

    /**
     * Inspect every completed request, so one failed chunk cannot hide behind another pending
     * future.
     */
    static boolean batchComplete(
            List<? extends CompletableFuture<? extends ChunkResult<?>>> batch) {
        boolean complete = true;
        for (var future : batch) {
            if (!future.isDone()) {
                complete = false;
                continue;
            }
            ChunkResult<?> result = future.join();
            require(result != null, "FULL chunk request returned no result");
            require(result.isSuccess(), "FULL chunk request failed: " + result.getError());
        }
        return complete;
    }

    static void release(ServerExecution execution, List<ChunkPos> chunks) {
        execution.run(server ->
                chunks.forEach(pos ->
                        server.overworld()
                                .getChunkSource()
                                .removeRegionTicket(TicketType.FORCED, pos, 0, pos)));
    }

    private static void require(boolean complete, String message) {
        if (!complete) {
            throw new IllegalStateException(message);
        }
    }
}
