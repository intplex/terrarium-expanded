package com.github.intplex.visualtest;

import com.github.intplex.visualtest.mixin.ChunkMapAccess;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import net.minecraft.server.MinecraftServer;
import net.minecraft.world.level.chunk.status.ChunkStatus;

/**
 * Actual loaded FULL holders, including incidental client/startup generation outside the requested
 * region.
 */
final class LiveChunkEvidence {
    private LiveChunkEvidence() {}

    static JsonObject snapshot(MinecraftServer server) {
        if (!server.isSameThread()) {
            throw new IllegalStateException("Chunk inventory needs the server thread");
        }
        JsonObject result = new JsonObject();
        result.addProperty("serverTick", server.getTickCount());
        result.addProperty(
                "policy",
                "All current overworld holders at FULL; a newly observed holder may be loaded from disk or newly generated. Unloaded chunks are outside this live observation.");
        JsonArray positions = new JsonArray();
        var source = server.overworld().getChunkSource();
        try (var stream =
                ((ChunkMapAccess) source.chunkMap).terrarium$chunksAtStatus(ChunkStatus.FULL)) {
            // The vanilla enumeration filters ticket levels, not completed status.
            stream.map(holder -> holder.getPos())
                    .filter(pos -> {
                        var chunk = source.getChunkNow(pos.x, pos.z);
                        return chunk != null
                                && chunk.getPersistedStatus() == ChunkStatus.FULL
                                && !((com.github.intplex.earth.terrain.IncompleteEarthChunk) chunk)
                                        .terrariumExpanded$generationFailed();
                    })
                    .sorted(
                            java.util.Comparator.comparingInt(
                                            (net.minecraft.world.level.ChunkPos p) -> p.z)
                                    .thenComparingInt(p -> p.x))
                    .forEach(pos -> {
                        JsonObject p = new JsonObject();
                        p.addProperty("x", pos.x);
                        p.addProperty("z", pos.z);
                        positions.add(p);
                    });
        }
        result.add("fullChunks", positions);
        result.addProperty(
                "loadedChunkCount", server.overworld().getChunkSource().getLoadedChunksCount());
        return result;
    }
}
