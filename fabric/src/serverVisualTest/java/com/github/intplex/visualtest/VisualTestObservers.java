package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.server.MinecraftServer;

import java.nio.file.Path;
import java.util.List;

/**
 * Test-only extension point for bounded verification; this API is never included in player JARs.
 */
public final class VisualTestObservers {
    private VisualTestObservers() {}

    public interface Observer {
        /**
         * Called before vanilla opens a world, allowing tick/event observers to be installed early.
         */
        default void beforeWorldLoad(Path run, JsonObject scenario, JsonObject resolvedPreset)
                throws Exception {}

        /**
         * Runs on the server thread after the entire FULL footprint is checked, with tickets held.
         */
        default JsonObject afterFull(MinecraftServer server, Path run, JsonObject region)
                throws Exception {
            return new JsonObject();
        }
    }

    static List<Observer> discover() {
        return List.copyOf(
                FabricLoader.getInstance()
                        .getEntrypoints("terrarium-visual-observer", Observer.class));
    }
}
