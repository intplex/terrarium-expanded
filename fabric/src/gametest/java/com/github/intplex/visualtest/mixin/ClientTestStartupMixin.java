package com.github.intplex.visualtest.mixin;

import com.github.intplex.visualtest.StartupRegistration;

import net.fabricmc.fabric.impl.client.gametest.threading.ThreadingImpl;

import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

import java.time.Duration;

/**
 * Fabric client GameTest 4.3.5+bfe9fcf43e publishes testThread before its new thread registers with
 * PHASER. A fast client can otherwise reach its task semaphore as the only registered party,
 * stranding the new test thread at its first phase. Keep the client at the startup call until
 * registration; all official phases, tick waits, task handoffs and world lifecycle remain
 * implemented by Fabric.
 */
@Mixin(value = ThreadingImpl.class, remap = false)
abstract class ClientTestStartupMixin {
    @Inject(method = "runTestThread", at = @At("RETURN"), remap = false)
    private static void terrarium$awaitTestThreadRegistration(
            Runnable runner, CallbackInfo callback) {
        StartupRegistration.awaitTestParty(
                ThreadingImpl.PHASER, ThreadingImpl.testThread, Duration.ofSeconds(10));
    }
}
