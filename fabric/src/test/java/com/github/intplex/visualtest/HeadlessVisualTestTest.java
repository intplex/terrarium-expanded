package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

class HeadlessVisualTestTest {
    @TempDir Path temporary;

    @Test
    void processExitWaitsForInterruptedProbePublication() throws Exception {
        java.util.concurrent.CountDownLatch release = new java.util.concurrent.CountDownLatch(1);
        java.util.concurrent.atomic.AtomicBoolean written =
                new java.util.concurrent.atomic.AtomicBoolean();
        Thread coordinator =
                new Thread(() -> {
                    try {
                        release.await();
                        written.set(true);
                    } catch (InterruptedException interrupted) {
                        Thread.currentThread().interrupt();
                    }
                });
        coordinator.start();
        try {
            assertFalse(HeadlessVisualTest.awaitCoordinator(coordinator, 1));
            assertFalse(written.get());
            release.countDown();
            assertTrue(HeadlessVisualTest.awaitCoordinator(coordinator, 1000));
            assertTrue(written.get());
        } finally {
            release.countDown();
            coordinator.join(1000);
        }
    }

    @Test
    void serverPropertiesKeepExactSeedsAndEffectiveStructureOverride() throws Exception {
        Path project = projectRoot();
        for (String seed :
                List.of("0", "-9223372036854775808", "9223372036854775807", "9007199254740993")) {
            JsonObject request = read(project, "bundled-defaults");
            request.addProperty("seed", seed);
            Path input =
                    Files.writeString(
                            temporary.resolve("seed-" + seed + ".json"), request.toString());
            ScenarioDefinition scenario = ScenarioDefinition.load(input, project, "false");
            var properties = HeadlessVisualTest.serverProperties(scenario, runtimeMods());
            assertEquals(seed, properties.getProperty("level-seed"));
            assertEquals("terrarium_expanded:earth", properties.getProperty("level-type"));
            assertEquals("false", properties.getProperty("generate-structures"));
            assertEquals(
                    "vanilla,fabric,fabric-convention-tags-v2,generated_example",
                    properties.getProperty("initial-enabled-packs"));
            assertEquals("earth-world", properties.getProperty("level-name"));
            assertEquals("127.0.0.1", properties.getProperty("server-ip"));
            assertEquals("0", properties.getProperty("pause-when-empty-seconds"));
            assertEquals("false", properties.getProperty("enable-rcon"));
            assertEquals("false", properties.getProperty("enable-query"));
        }
    }

    @Test
    void initialPackSelectionFollowsScenarioPriorityInsteadOfFilesystemOrder() throws Exception {
        Path project = projectRoot();
        JsonObject request = read(project, "edited-vanilla");
        JsonArray packs = new JsonArray();
        for (String id : List.of("late", "early")) {
            Path pack = Files.createDirectory(temporary.resolve(id));
            Files.copy(
                    project.resolve("datapacks/server-earth/pack.mcmeta"),
                    pack.resolve("pack.mcmeta"));
            JsonObject item = new JsonObject();
            item.addProperty("id", id);
            item.addProperty("path", id);
            packs.add(item);
        }
        request.add("additionalDatapacks", packs);
        JsonArray order = new JsonArray();
        for (String id : List.of("early", "server-earth", "late")) {
            order.add(id);
        }
        request.add("datapackOrder", order);
        Path input = Files.writeString(temporary.resolve("pack-order.json"), request.toString());
        ScenarioDefinition scenario = ScenarioDefinition.load(input, project, null);
        assertEquals(
                "vanilla,fabric,fabric-convention-tags-v2,generated_example,file/early,file/server-earth,file/late",
                HeadlessVisualTest.serverProperties(scenario, runtimeMods())
                        .getProperty("initial-enabled-packs"));
    }

    private static JsonObject read(Path project, String id) throws Exception {
        return JsonParser.parseString(
                        Files.readString(
                                project.resolve(
                                        "fabric/src/gametest/resources/scenarios/" + id + ".json")))
                .getAsJsonObject();
    }

    private static Path projectRoot() {
        Path path = Path.of("").toAbsolutePath().normalize();
        while (path != null && !Files.isDirectory(path.resolve("datapacks/server-earth"))) {
            path = path.getParent();
        }
        if (path == null) {
            throw new AssertionError("Missing repository root");
        }
        return path;
    }

    private static JsonArray runtimeMods() {
        return com.google.gson.JsonParser.parseString(
                        """
                        [
                          {"id":"other","generated_terrarium_common_container":false},
                          {"id":"generated_example","generated_terrarium_common_container":true}
                        ]
                        """)
                .getAsJsonArray();
    }
}
