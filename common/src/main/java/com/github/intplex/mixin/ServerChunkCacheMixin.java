package com.github.intplex.mixin;

import com.github.intplex.earth.terrain.TileGenerationFailure;

import net.minecraft.server.level.ChunkResult;
import net.minecraft.server.level.ServerChunkCache;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.status.ChunkStatus;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;

@Mixin(ServerChunkCache.class)
abstract class ServerChunkCacheMixin {
    @Redirect(
            method = "getChunk",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/server/level/ChunkResult;orElse(Ljava/lang/Object;)Ljava/lang/Object;"))
    private Object terrariumExpanded$preserveUnavailableReason(
            ChunkResult<ChunkAccess> result,
            Object fallback,
            int x,
            int z,
            ChunkStatus status,
            boolean required) {
        ChunkAccess chunk = result.orElse(null);
        TileGenerationFailure failure = TileGenerationFailure.fromResult(result);
        if (chunk == null && required && failure != null) {
            // Required synchronous callers otherwise turn our normal failure into
            // a generic "Chunk not there when requested" crash on the server thread.
            throw failure.exception();
        }
        return chunk == null ? fallback : chunk;
    }
}
