package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.SourceInputInventory;
import com.google.gson.JsonObject;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

/** Keeps diagnostic generation and the later supporting reference sampling in separate scopes. */
public final class DiagnosticSourceInventory {
    private static SourceInputInventory generation;

    private DiagnosticSourceInventory() {}

    public static synchronized void startGeneration() {
        if (generation == null
                && !Boolean.getBoolean("terrarium.visualTest.mapOnly")
                && System.getProperty("terrarium.visualTest.scenario") != null
                && System.getProperty("terrarium.visualTest.verificationRequest") == null) {
            generation = SourceInputInventory.start("diagnostic-generation");
        }
    }

    public static synchronized JsonObject finishGeneration(Path run) throws IOException {
        if (generation == null) {
            return null;
        }
        SourceInputInventory completed = generation;
        generation = null;
        completed.close();
        Path path = run.resolve("data/generation-source-inventory.json");
        Files.createDirectories(path.getParent());
        FoundationFiles.writeRecord(path, completed.toJson());
        return reference(run, path);
    }

    /** Idempotent failure cleanup: never leave the JVM-global decoder observer installed. */
    public static synchronized void closeGeneration() {
        if (generation != null) {
            generation.close();
            generation = null;
        }
    }

    public static JsonObject reference(Path run, Path path) throws IOException {
        JsonObject result = new JsonObject();
        result.addProperty("path", run.relativize(path).toString().replace('\\', '/'));
        result.addProperty("sha256", FoundationFiles.sha256(path));
        result.addProperty("bytes", Files.size(path));
        return result;
    }
}
