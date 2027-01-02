package com.github.intplex.visualtest;

import com.github.intplex.TerrariumExpanded;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import net.fabricmc.loader.api.FabricLoader;
import net.fabricmc.loader.api.ModContainer;
import net.fabricmc.loader.api.metadata.CustomValue;
import net.fabricmc.loader.api.metadata.ModOrigin;

import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.jar.JarEntry;
import java.util.jar.JarInputStream;

/** Exact test-runtime inventory shared without loading the graphical entry point. */
final class RuntimeInventory {
    private RuntimeInventory() {}

    static JsonObject inspect(String backend) throws IOException {
        require(
                backend.equals("client") || backend.equals("server"),
                "Unknown visual backend " + backend);
        FabricLoader loader = FabricLoader.getInstance();
        Map<String, String> expectedApiModules =
                bundledFabricModules(loader.getModContainer("fabric-api").orElseThrow());
        if (backend.equals("client")) {
            expectedApiModules.put("fabric-client-gametest-api-v1", "4.3.5+bfe9fcf43e");
            // Loom can supply the server API alongside the client API with its server run disabled.
            expectedApiModules.put("fabric-gametest-api-v1", "3.1.27+4fc5413f3e");
        }
        Map<String, String> expectedToolModules =
                System.getProperty("terrarium.visualTest.scenario") == null
                        ? Map.of()
                        : squaremapModules();
        JsonObject runtime = new JsonObject();
        runtime.addProperty("backend", backend);
        runtime.addProperty(
                "loader_environment",
                loader.getEnvironmentType().name().toLowerCase(java.util.Locale.ROOT));
        require(
                !backend.equals("server")
                        || loader.getEnvironmentType() == net.fabricmc.api.EnvType.SERVER,
                "Headless backend must run in the server loader environment");
        runtime.addProperty("java_version", System.getProperty("java.version"));
        runtime.addProperty("java_vendor", System.getProperty("java.vendor"));
        Path commonCodeSource;
        try {
            commonCodeSource =
                    Path.of(
                                    TerrariumExpanded.class
                                            .getProtectionDomain()
                                            .getCodeSource()
                                            .getLocation()
                                            .toURI())
                            .toRealPath();
        } catch (java.net.URISyntaxException failure) {
            throw new IOException("Could not identify the loaded Terrarium common code", failure);
        }
        runtime.addProperty("terrarium_common_code_source", commonCodeSource.toString());
        JsonObject expectedModules = new JsonObject();
        expectedApiModules.forEach(expectedModules::addProperty);
        runtime.add("expected_fabric_api_module_versions", expectedModules);
        JsonObject tools = new JsonObject();
        expectedToolModules.forEach(tools::addProperty);
        runtime.add("expected_observation_tool_module_versions", tools);
        runtime.addProperty(
                "observation_tool_inventory_source",
                "squaremap-modules.json; exact recursive nested metadata from SHA-256 pinned release");
        runtime.addProperty(
                "fabric_api_module_inventory_source",
                backend.equals("client")
                        ? "fabric-api/META-INF/jars/*/fabric.mod.json plus pinned GameTest APIs"
                        : "fabric-api/META-INF/jars/*/fabric.mod.json; client GameTest APIs forbidden");
        JsonArray mods = new JsonArray();
        boolean coreOnly = true;
        for (ModContainer mod :
                loader.getAllMods().stream()
                        .sorted(Comparator.comparing(m -> m.getMetadata().getId()))
                        .toList()) {
            JsonObject entry = new JsonObject();
            String id = mod.getMetadata().getId();
            String version = mod.getMetadata().getVersion().getFriendlyString();
            String expectedVersion =
                    expectedToolModules.containsKey(id)
                            ? expectedToolModules.get(id)
                            : expectedApiModules.get(id);
            boolean versionMatches = expectedVersion == null || expectedVersion.equals(version);
            boolean generatedCommon = isGeneratedCommonContainer(loader, mod, commonCodeSource);
            boolean accepted =
                    isAllowed(backend, id, expectedVersion != null, generatedCommon)
                            && versionMatches;
            entry.addProperty("id", id);
            entry.addProperty("version", version);
            entry.addProperty("origin", mod.getOrigin().toString());
            entry.addProperty("generated_terrarium_common_container", generatedCommon);
            if (expectedVersion != null) {
                entry.addProperty("expected_version", expectedVersion);
                entry.addProperty("version_matches", versionMatches);
            }
            entry.addProperty("allowed", accepted);
            entry.addProperty("observation_tool_dependency", expectedToolModules.containsKey(id));
            mods.add(entry);
            coreOnly &= accepted;
        }
        runtime.add("mods", mods);
        runtime.addProperty("core_only", coreOnly);
        return runtime;
    }

    static Map<String, String> squaremapModules() throws IOException {
        Map<String, String> modules = new TreeMap<>();
        try (InputStream input =
                RuntimeInventory.class.getResourceAsStream("/squaremap-modules.json")) {
            require(input != null, "Missing pinned squaremap module inventory");
            JsonParser.parseReader(new InputStreamReader(input, StandardCharsets.UTF_8))
                    .getAsJsonObject()
                    .entrySet()
                    .forEach(e -> modules.put(e.getKey(), e.getValue().getAsString()));
        }
        require(
                SquaremapCollector.VERSION.equals(modules.get("squaremap")),
                "Squaremap collector and packaged module inventory disagree");
        return modules;
    }

    private static boolean isGeneratedCommonContainer(
            FabricLoader loader, ModContainer mod, Path commonCodeSource) throws IOException {
        CustomValue marker = mod.getMetadata().getCustomValue("fabric-loom:generated");
        if (!loader.isDevelopmentEnvironment()
                || marker == null
                || marker.getType() != CustomValue.CvType.BOOLEAN
                || !marker.getAsBoolean()
                || mod.getOrigin().getKind() != ModOrigin.Kind.PATH) {
            return false;
        }
        for (Path origin : mod.getOrigin().getPaths()) {
            if (origin.toRealPath().equals(commonCodeSource)) {
                return true;
            }
        }
        return false;
    }

    private static Map<String, String> bundledFabricModules(ModContainer fabricApi)
            throws IOException {
        Map<String, String> modules = new TreeMap<>();
        // Loom removes the aggregate's "jars" metadata when flattening dependencies for
        // development.
        // Its embedded jars remain readable, so derive the exact official module IDs and versions
        // from
        // those bytes.
        for (Path root : fabricApi.getRootPaths()) {
            Path jars = root.resolve("META-INF/jars");
            if (!Files.isDirectory(jars)) {
                continue;
            }
            try (var paths = Files.list(jars)) {
                for (Path jar :
                        paths.filter(path -> path.getFileName().toString().endsWith(".jar"))
                                .toList()) {
                    try (JarInputStream archive = new JarInputStream(Files.newInputStream(jar))) {
                        boolean foundMetadata = false;
                        for (JarEntry entry; (entry = archive.getNextJarEntry()) != null; ) {
                            if (!"fabric.mod.json".equals(entry.getName())) {
                                continue;
                            }
                            JsonObject metadata =
                                    JsonParser.parseReader(
                                                    new InputStreamReader(
                                                            archive, StandardCharsets.UTF_8))
                                            .getAsJsonObject();
                            String id = metadata.get("id").getAsString();
                            String version = metadata.get("version").getAsString();
                            String previous = modules.putIfAbsent(id, version);
                            require(
                                    previous == null || previous.equals(version),
                                    "Conflicting bundled Fabric API versions for " + id);
                            foundMetadata = true;
                            break;
                        }
                        require(
                                foundMetadata,
                                "Bundled Fabric API jar has no mod metadata: " + jar);
                    }
                }
            }
        }
        require(
                !modules.isEmpty(),
                "Could not read the pinned Fabric API's bundled module inventory");
        return modules;
    }

    static boolean isAllowed(
            String backend, String id, boolean expectedModule, boolean generatedCommon) {
        require(
                backend.equals("client") || backend.equals("server"),
                "Unknown visual backend " + backend);
        if (backend.equals("server")
                && (id.equals("fabric-client-gametest-api-v1")
                        || id.equals("terrarium_expanded_visual_test"))) {
            return false;
        }
        if (backend.equals("client") && id.equals("terrarium_expanded_visual_server_test")) {
            return false;
        }
        String testMod =
                backend.equals("server")
                        ? "terrarium_expanded_visual_server_test"
                        : "terrarium_expanded_visual_test";
        return Set.of(
                                "minecraft",
                                "java",
                                "fabricloader",
                                "fabric-api",
                                "architectury",
                                "terrarium_expanded",
                                "mixinextras",
                                testMod)
                        .contains(id)
                || expectedModule
                || generatedCommon;
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalStateException(message);
        }
    }
}
