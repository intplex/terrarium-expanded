package com.github.intplex.mixin;

import com.github.intplex.earth.terrain.IncompleteEarthChunk;

import net.minecraft.world.level.chunk.ChunkAccess;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Unique;

@Mixin(ChunkAccess.class)
abstract class ChunkAccessMixin implements IncompleteEarthChunk {
    @Unique private volatile boolean terrariumExpanded$generationFailed;

    @Override
    public void terrariumExpanded$markGenerationFailed() {
        terrariumExpanded$generationFailed = true;
    }

    @Override
    public boolean terrariumExpanded$generationFailed() {
        return terrariumExpanded$generationFailed;
    }
}
