package com.github.intplex.mixin;

import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.llamalad7.mixinextras.injector.wrapoperation.Operation;
import com.llamalad7.mixinextras.injector.wrapoperation.WrapOperation;

import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.chunk.ChunkGeneratorStructureState;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;

@Mixin(ServerLevel.class)
abstract class ServerLevelMixin {
    @WrapOperation(
            method = "<init>",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/world/level/chunk/ChunkGeneratorStructureState;ensureStructuresGenerated()V"))
    private void terrariumExpanded$deferUnusedStructureSearch(
            ChunkGeneratorStructureState state, Operation<Void> original) {
        ServerLevel level = (ServerLevel) (Object) this;
        // Precomputing stronghold rings probes distant biomes, which can require remote terrain.
        // Explicit placement queries still initialize the structure state lazily in vanilla.
        if (level.getChunkSource().getGenerator().getBiomeSource() instanceof EcoregionBiomeSource
                && !level.getServer().getWorldData().worldGenOptions().generateStructures()) {
            return;
        }
        original.call(state);
    }
}
