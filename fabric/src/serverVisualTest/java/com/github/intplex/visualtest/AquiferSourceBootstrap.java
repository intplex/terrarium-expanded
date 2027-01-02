package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.SourceInputInventory;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import net.fabricmc.loader.api.entrypoint.PreLaunchEntrypoint;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

/**
 * Installs the opt-in decoder observer before ordinary mod initialization loads source resources.
 */
public final class AquiferSourceBootstrap implements PreLaunchEntrypoint {
    private static final Scope SHARED = new Scope();

    @Override
    public void onPreLaunch() {
        try {
            sources();
        } catch (IOException failure) {
            throw new IllegalStateException(
                    "Could not prepare aquifer source observation", failure);
        }
    }

    static SourceInputInventory sources() throws IOException {
        String input = System.getProperty("terrarium.visualTest.verificationRequest");
        if (input == null) {
            DiagnosticSourceInventory.startGeneration();
        }
        return SHARED.start(input == null ? null : Path.of(input));
    }

    /**
     * Pure file/Gson setup: this class and its callers must not resolve game classes during
     * pre-launch.
     */
    static final class Scope {
        private SourceInputInventory inventory;

        synchronized SourceInputInventory start(Path input) throws IOException {
            if (inventory != null || input == null) {
                return inventory;
            }
            if (Files.size(input) > 1024 * 1024) {
                throw new IOException("Verification request exceeds its bootstrap byte budget");
            }
            JsonObject request = JsonParser.parseString(Files.readString(input)).getAsJsonObject();
            if (request.has("probes")) {
                for (var value : request.getAsJsonArray("probes")) {
                    if ("aquifers".equals(value.getAsString())
                            || "water-placement".equals(value.getAsString())) {
                        inventory = SourceInputInventory.start("minecraft-generation");
                        return inventory;
                    }
                }
            }
            return null;
        }
    }
}
