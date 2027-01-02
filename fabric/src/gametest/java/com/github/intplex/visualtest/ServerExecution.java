package com.github.intplex.visualtest;

import net.minecraft.server.MinecraftServer;

import java.util.function.BooleanSupplier;
import java.util.function.Consumer;
import java.util.function.Function;

/** World access is marshalled to the server thread; waits advance elsewhere. */
interface ServerExecution {
    <T> T compute(Function<MinecraftServer, T> action);

    void run(Consumer<MinecraftServer> action);

    /** Wait until complete, enforcing both the tick and wall-clock operation limits. */
    void await(BooleanSupplier complete, int timeoutTicks) throws Exception;
}
