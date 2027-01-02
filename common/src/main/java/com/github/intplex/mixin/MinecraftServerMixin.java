package com.github.intplex.mixin;

import com.github.intplex.earth.terrain.TileGenerationFailure;
import com.llamalad7.mixinextras.injector.wrapoperation.Operation;
import com.llamalad7.mixinextras.injector.wrapoperation.WrapOperation;

import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Unique;
import org.spongepowered.asm.mixin.injection.At;

import java.util.function.BooleanSupplier;

@Mixin(MinecraftServer.class)
abstract class MinecraftServerMixin {
    @Unique
    private static final Logger terrariumExpanded$logger =
            LoggerFactory.getLogger("terrarium_expanded.worldgen");

    @Unique private long terrariumExpanded$lastUnavailableWarning;

    @WrapOperation(
            method = "tickChildren",
            at =
                    @At(
                            value = "INVOKE",
                            target =
                                    "Lnet/minecraft/server/level/ServerLevel;tick(Ljava/util/function/BooleanSupplier;)V"))
    private void terrariumExpanded$handleUnavailableRequiredChunk(
            ServerLevel level, BooleanSupplier hasTimeLeft, Operation<Void> original) {
        try {
            original.call(level, hasTimeLeft);
        } catch (RuntimeException failure) {
            TileGenerationFailure unavailable = TileGenerationFailure.fromException(failure);
            if (unavailable == null) {
                throw failure;
            }
            // Abort only this dimension's operation, not the whole server tick.
            // Other dimensions, network handling, console commands and saving
            // must still execute even when the same chunk fails every tick.
            long now = System.nanoTime();
            if (terrariumExpanded$lastUnavailableWarning == 0
                    || now - terrariumExpanded$lastUnavailableWarning >= 30_000_000_000L) {
                terrariumExpanded$lastUnavailableWarning = now;
                terrariumExpanded$logger.warn(
                        "Earth chunk unavailable; skipping the remaining dimension tick work. "
                                + "Restore tile connectivity, then unload/reload the affected area or reload the world. {}",
                        unavailable.get());
            }
        }
    }
}
