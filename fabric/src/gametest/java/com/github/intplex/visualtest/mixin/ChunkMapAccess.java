package com.github.intplex.visualtest.mixin;

import net.minecraft.server.level.ChunkHolder;
import net.minecraft.server.level.ChunkMap;
import net.minecraft.world.level.chunk.status.ChunkStatus;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Invoker;

import java.util.stream.Stream;

/** Test-only enumeration of the actual live chunk holders for observation provenance. */
@Mixin(ChunkMap.class)
public interface ChunkMapAccess {
    @Invoker("allChunksWithAtLeastStatus")
    Stream<ChunkHolder> terrarium$chunksAtStatus(ChunkStatus status);
}
