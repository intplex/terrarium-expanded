package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.terrain.MappedWaterPolicy;
import com.github.intplex.earth.terrain.TerrainSampleProvenance;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.TimeUnit;

class PreviewBootstrapTest {
    @TempDir Path temporary;

    @Test
    void coldTerrainProcessesPreserveRecoveryDensityWaterAndSourcesWithoutRegistries()
            throws Exception {
        JsonObject full = run("full"), terrain = run("terrain");
        assertTrue(full.get("registriesBootstrapped").getAsBoolean());
        assertFalse(terrain.get("registriesBootstrapped").getAsBoolean());
        assertEquals(full.get("minecraftVersion"), terrain.get("minecraftVersion"));
        assertEquals(full.get("columns"), terrain.get("columns"));
        assertEquals(full.get("sources"), terrain.get("sources"));
        JsonArray columns = terrain.getAsJsonArray("columns");
        for (int index = 0; index < 3; index++) {
            JsonObject ocean = columns.get(index).getAsJsonObject();
            assertTrue(ocean.get("ocean").getAsBoolean());
            assertTrue(ocean.get("bed").getAsInt() < 62);
            assertEquals(62, ocean.get("waterSurface").getAsInt());
        }
        for (int index = 3; index < 8; index++) {
            JsonObject land = columns.get(index).getAsJsonObject();
            assertFalse(land.get("ocean").getAsBoolean());
            assertEquals(62, land.get("bed").getAsInt());
            assertEquals(MappedWaterPolicy.NO_SURFACE_WATER, land.get("waterSurface").getAsInt());
        }
        assertEquals(
                EarthGenConfig.mapMetersToTerrainY(900),
                columns.get(8).getAsJsonObject().get("bed").getAsInt());
        assertEquals(
                "osm-land-elevation", columns.get(8).getAsJsonObject().get("reason").getAsString());
        for (int index = 9; index < 12; index++) {
            JsonObject seam = columns.get(index).getAsJsonObject();
            assertEquals(EarthGenConfig.mapMetersToTerrainY(600), seam.get("bed").getAsInt());
            assertEquals("osm-land-elevation-seam", seam.get("reason").getAsString());
        }
        for (var element : columns) {
            JsonObject column = element.getAsJsonObject();
            assertTrue(column.get("densityAtBed").getAsDouble() > 0);
            assertTrue(column.get("densityAboveBed").getAsDouble() < 0);
        }
        assertEquals(62, columns.get(14).getAsJsonObject().get("bed").getAsInt());
        assertEquals(
                MappedWaterPolicy.NO_SURFACE_WATER,
                columns.get(14).getAsJsonObject().get("waterSurface").getAsInt());
    }

    @Test
    void coldBiomeProcessRetainsRealRegistryAndResourceIdentityAndRejectsMissingRegistry()
            throws Exception {
        JsonObject result = run("biomes");
        assertTrue(result.get("registriesBootstrapped").getAsBoolean());
        assertTrue(result.get("missingRegistryRejected").getAsBoolean());
        assertTrue(result.get("biome").getAsString().startsWith("minecraft:"));
        JsonObject identity = result.getAsJsonObject("biomeIdentity");
        assertEquals(result.get("minecraftVersion"), identity.get("minecraftVersion"));
        assertEquals(2, identity.getAsJsonArray("resources").size());
        assertTrue(identity.getAsJsonArray("registry").size() > 50);
        assertTrue(identity.get("registrySha256").getAsString().matches("[0-9a-f]{64}"));
    }

    private JsonObject run(String mode) throws Exception {
        Path directory = Files.createDirectory(temporary.resolve(mode));
        Path result = directory.resolve("result.json"), log = directory.resolve("process.log");
        Path arguments = directory.resolve("java.args");
        String classpath = System.getProperty("terrarium.previewTestClasspath");
        assertNotNull(
                classpath,
                "The current Gradle model must supply the isolated test runtime classpath");
        Files.write(
                arguments,
                List.of(
                        "-Xmx1G",
                        "-Djava.awt.headless=true",
                        "-D" + TerrainSampleProvenance.ENABLE_PROPERTY + "=true",
                        "-cp",
                        quote(classpath),
                        PreviewBootstrapProcess.class.getName(),
                        mode,
                        quote(directory.resolve("runtime").toString()),
                        quote(result.toString())),
                StandardCharsets.UTF_8);
        String executable =
                Path.of(
                                System.getProperty("java.home"),
                                "bin",
                                System.getProperty("os.name").startsWith("Windows")
                                        ? "java.exe"
                                        : "java")
                        .toString();
        Process process =
                new ProcessBuilder(executable, "@" + arguments)
                        .directory(directory.toFile())
                        .redirectErrorStream(true)
                        .redirectOutput(log.toFile())
                        .start();
        try {
            assertTrue(
                    process.waitFor(180, TimeUnit.SECONDS),
                    () -> "Cold preview process timed out: " + log);
            assertEquals(0, process.exitValue(), () -> read(log));
            JsonObject evidence =
                    JsonParser.parseString(Files.readString(result)).getAsJsonObject();
            System.out.println(
                    "Cold preview "
                            + mode
                            + ": bootstrapSeconds="
                            + evidence.get("bootstrapSeconds")
                            + " elapsedSeconds="
                            + evidence.get("elapsedSeconds"));
            return evidence;
        } finally {
            if (process.isAlive()) {
                process.destroyForcibly();
                process.waitFor(10, TimeUnit.SECONDS);
            }
        }
    }

    private static String quote(String value) {
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"") + "\"";
    }

    private static String read(Path path) {
        try {
            return Files.readString(path);
        } catch (java.io.IOException failure) {
            return failure.toString();
        }
    }
}
