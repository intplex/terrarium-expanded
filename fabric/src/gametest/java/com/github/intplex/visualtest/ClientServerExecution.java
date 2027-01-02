package com.github.intplex.visualtest;

import net.fabricmc.fabric.api.client.gametest.v1.context.ClientGameTestContext;
import net.fabricmc.fabric.api.client.gametest.v1.context.TestDedicatedServerContext;
import net.minecraft.server.MinecraftServer;

import java.util.function.BooleanSupplier;
import java.util.function.Consumer;
import java.util.function.Function;

/** Advances the official client test while the dedicated world performs asynchronous work. */
final class ClientServerExecution implements ServerExecution {
    private final ClientGameTestContext context;
    private final TestDedicatedServerContext server;

    ClientServerExecution(ClientGameTestContext context, TestDedicatedServerContext server) {
        this.context = context;
        this.server = server;
    }

    @Override
    public <T> T compute(Function<MinecraftServer, T> action) {
        return server.computeOnServer(action::apply);
    }

    @Override
    public void run(Consumer<MinecraftServer> action) {
        server.runOnServer(action::accept);
    }

    @Override
    public void await(BooleanSupplier complete, int ticks) {
        if (ticks <= 0) {
            throw new IllegalArgumentException("Operation timeout must be positive");
        }
        long deadline = System.nanoTime() + Math.multiplyExact((long) ticks, 50_000_000L);
        context.waitFor(
                client -> {
                    if (complete.getAsBoolean()) {
                        return true;
                    }
                    if (System.nanoTime() - deadline >= 0) {
                        throw new IllegalStateException(
                                "Visual operation exceeded wall deadline (" + ticks + " ticks)");
                    }
                    return false;
                },
                ticks);
    }
}
