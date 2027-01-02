package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

import net.fabricmc.fabric.api.client.gametest.v1.context.ClientGameTestContext;
import net.fabricmc.fabric.api.client.gametest.v1.context.TestDedicatedServerContext;

import java.nio.file.Path;

/** Client GameTest adapter, deliberately absent from the dedicated-server test mod. */
final class SquaremapClientCollector {
    private SquaremapClientCollector() {}

    static JsonObject collect(
            ClientGameTestContext context,
            TestDedicatedServerContext server,
            RegionBounds bounds,
            Path run,
            int timeoutTicks)
            throws Exception {
        return collect(context, server, bounds, bounds, run, timeoutTicks);
    }

    static JsonObject collect(
            ClientGameTestContext context,
            TestDedicatedServerContext server,
            RegionBounds bounds,
            RegionBounds renderBounds,
            Path run,
            int timeoutTicks)
            throws Exception {
        return SquaremapCollector.collect(
                new ClientServerExecution(context, server),
                bounds,
                renderBounds,
                run,
                timeoutTicks);
    }
}
