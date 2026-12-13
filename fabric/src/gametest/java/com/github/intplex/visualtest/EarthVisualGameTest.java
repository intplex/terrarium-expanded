package com.github.intplex.visualtest;

import com.github.intplex.TerrariumExpanded;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.awt.image.BufferedImage;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Properties;
import java.util.Set;
import java.util.TreeMap;
import java.util.concurrent.CompletableFuture;
import java.util.jar.JarEntry;
import java.util.jar.JarInputStream;
import javax.imageio.ImageIO;
import net.fabricmc.fabric.api.client.gametest.v1.FabricClientGameTest;
import net.fabricmc.fabric.api.client.gametest.v1.context.ClientGameTestContext;
import net.fabricmc.fabric.api.client.gametest.v1.context.TestDedicatedServerContext;
import net.fabricmc.loader.api.FabricLoader;
import net.fabricmc.loader.api.ModContainer;
import net.fabricmc.loader.api.metadata.ModOrigin;
import net.fabricmc.loader.api.metadata.CustomValue;
import net.minecraft.client.CameraType;
import net.minecraft.client.gui.screens.worldselection.WorldCreationUiState;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.level.TicketType;
import net.minecraft.server.level.ChunkResult;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.level.gamerules.GameRules;

/** The first visual exit gate: one real Earth world and one rendered Minecraft framebuffer. */
public final class EarthVisualGameTest implements FabricClientGameTest {
    private static final int WIDTH = 1280;
    private static final int HEIGHT = 720;
    private static final int RENDER_DISTANCE = 2;
    private static final int GENERATION_TIMEOUT = 20 * 300;

    @Override
    public void runTest(ClientGameTestContext context) {
        if (System.getProperty("terrarium.visualTest.scenario") != null) {
            new RegionReviewGameTest().runTest(context);
            return;
        }
        Path run = Path.of(System.getProperty("terrarium.visualTest.runDir"));
        Path recordFile = run.resolve("foundation.json");
        JsonObject record = new JsonObject();
        record.addProperty("schema_version", 1);
        record.addProperty("run_id", System.getProperty("terrarium.visualTest.runId"));
        record.addProperty("started_at", Instant.now().toString());
        record.addProperty("status", "running");
        record.addProperty("stage", "initializing");
        record.addProperty("requested_seed", System.getProperty("terrarium.visualTest.seed", "7123456"));
        Path world = null;
        List<ChunkPos> footprint = new ArrayList<>();
        try {
            FoundationFiles.writeRecord(recordFile, record);
            long seed = Long.parseLong(record.get("requested_seed").getAsString());
            checkpoint(recordFile, record, "runtime_inventory");
            JsonObject inventory = runtimeInventory();
            record.add("runtime", inventory);
            FoundationFiles.writeRecord(recordFile, record);
            require(inventory.get("core_only").getAsBoolean(), "Unexpected mods in core-only visual runtime; see inventory");
            verifyPinnedVersion("minecraft", "1.21.11");
            verifyPinnedVersion("fabricloader", "0.18.5");
            verifyPinnedVersion("fabric-api", "0.141.3+1.21.11");
            verifyPinnedVersion("fabric-client-gametest-api-v1", "4.3.5+bfe9fcf43e");
            verifyPinnedVersion("architectury", "19.0.1");
            world = FoundationFiles.freshWorld(
                Path.of(System.getProperty("terrarium.visualTest.projectDir")), run,
                FabricLoader.getInstance().getGameDir());
            record.addProperty("world_path", world.toString());
            Properties properties = serverProperties(world);
            record.addProperty("server_address", "127.0.0.1");
            record.addProperty("server_port", Integer.parseInt(properties.getProperty("server-port")));
            record.addProperty("requested_preset", "terrarium_expanded:earth");
            checkpoint(recordFile, record, "creating_dedicated_earth_world");
            try (TestDedicatedServerContext server = context.worldBuilder()
                    .setUseConsistentSettings(false)
                    .adjustSettings(creator -> {
                        var preset = creator.getSettings().worldgenLoadContext().lookupOrThrow(Registries.WORLD_PRESET)
                            .getOrThrow(ResourceKey.create(Registries.WORLD_PRESET, TerrariumExpanded.id("earth")));
                        creator.setWorldType(new WorldCreationUiState.WorldTypeEntry(preset));
                        creator.setSeed(Long.toString(seed));
                        creator.setName("Terrarium visual foundation");
                    }).createServer(properties)) {
                record.addProperty("server_created", true);
                checkpoint(recordFile, record, "verifying_live_earth_world");
                record.add("world", server.computeOnServer(actual -> EarthWorldEvidence.inspect(actual, seed)));
                var spawn = server.computeOnServer(actual -> actual.overworld().getRespawnData().pos());
                ChunkPos center = new ChunkPos(spawn);
                for (int z = center.z - RENDER_DISTANCE; z <= center.z + RENDER_DISTANCE; z++) {
                    for (int x = center.x - RENDER_DISTANCE; x <= center.x + RENDER_DISTANCE; x++) {
                        footprint.add(new ChunkPos(x, z));
                    }
                }
                record.add("footprint", server.computeOnServer(actual -> EarthWorldEvidence.inspectFootprint(actual, footprint)));
                checkpoint(recordFile, record, "generating_spawn_footprint");
                var chunks = server.computeOnServer(actual -> {
                    var source = actual.overworld().getChunkSource();
                    footprint.forEach(pos -> source.addTicketWithRadius(TicketType.FORCED, pos, 0));
                    return source;
                });
                try {
                    // getChunkFuture blocks when called on the server thread. Request off-thread, then tick the game.
                    List<CompletableFuture<ChunkResult<ChunkAccess>>> requests = new ArrayList<>();
                    for (ChunkPos pos : footprint) {
                        requests.add(chunks.getChunkFuture(pos.x, pos.z, ChunkStatus.FULL, true));
                    }
                    try {
                        context.waitFor(client -> requests.stream().allMatch(CompletableFuture::isDone), GENERATION_TIMEOUT);
                        for (int index = 0; index < requests.size(); index++) {
                            ChunkResult<ChunkAccess> result = requests.get(index).join();
                            require(result.isSuccess(), "FULL request failed for " + footprint.get(index) + ": " + result);
                        }
                    } finally {
                        record.add("footprint", server.computeOnServer(actual -> EarthWorldEvidence.inspectFootprint(actual, footprint)));
                        FoundationFiles.writeRecord(recordFile, record);
                    }
                    require(record.getAsJsonObject("footprint").get("complete").getAsBoolean(),
                        "Declared footprint has missing, non-FULL, or failed Earth chunks");
                    double x = center.getMiddleBlockX() + 0.5;
                    double z = center.getMiddleBlockZ() + 0.5;
                    // Keep ground inside the short render distance's fog range, while clearing this column's surface.
                    double y = server.computeOnServer(actual -> actual.overworld().getHeight(
                        Heightmap.Types.WORLD_SURFACE, center.getMiddleBlockX(), center.getMiddleBlockZ())) + 8.0;
                    configurePresentation(context);
                    checkpoint(recordFile, record, "connecting_client");
                    try (var connection = server.connect()) {
                        checkpoint(recordFile, record, "positioning_camera");
                        server.runCommand("gamemode spectator @a");
                        server.runCommand(String.format(Locale.ROOT, "tp @a %.3f %.3f %.3f 180 60", x, y, z));
                        server.runOnServer(actual -> {
                            actual.overworld().setDayTime(6000L);
                            actual.overworld().setWeatherParameters(0, 6000, false, false);
                            actual.overworld().getGameRules().set(GameRules.ADVANCE_TIME, false, actual);
                            actual.overworld().getGameRules().set(GameRules.ADVANCE_WEATHER, false, actual);
                        });
                        context.waitFor(client -> client.player != null && client.player.isSpectator()
                            && client.player.distanceToSqr(x, y, z) < 0.01
                            && Math.abs(client.player.getXRot() - 60) < 0.01
                            && Math.abs(Math.IEEEremainder(client.player.getYRot() - 180, 360)) < 0.01, 400);
                        checkpoint(recordFile, record, "waiting_for_client_chunks");
                        int downloadTicks = connection.getClientWorld().waitForChunksDownload(GENERATION_TIMEOUT);
                        int renderTicks = connection.getClientWorld().waitForChunksRender(GENERATION_TIMEOUT);
                        record.addProperty("chunk_download_wait_ticks", downloadTicks);
                        record.addProperty("chunk_render_wait_ticks", renderTicks);
                        context.waitTicks(5);
                        record.add("presentation", context.computeOnClient(client -> {
                            JsonObject pose = new JsonObject();
                            pose.addProperty("x", client.player.getX());
                            pose.addProperty("y", client.player.getY());
                            pose.addProperty("z", client.player.getZ());
                            pose.addProperty("yaw", client.player.getYRot());
                            pose.addProperty("pitch", client.player.getXRot());
                            pose.addProperty("eye_y", client.player.getEyeY());
                            pose.addProperty("height_reference", "world_surface_at_camera_column");
                            pose.addProperty("height_offset", 8);
                            pose.addProperty("game_mode", "spectator");
                            pose.addProperty("camera", client.options.getCameraType().name());
                            pose.addProperty("render_distance", client.options.renderDistance().get());
                            pose.addProperty("simulation_distance", client.options.simulationDistance().get());
                            pose.addProperty("fov", client.options.fov().get());
                            pose.addProperty("gamma", client.options.gamma().get());
                            pose.addProperty("bob_view", client.options.bobView().get());
                            pose.addProperty("chunk_section_fade_in_time", client.options.chunkSectionFadeInTime().get());
                            pose.addProperty("hide_gui", client.options.hideGui);
                            pose.addProperty("day_time", client.level.getDayTime());
                            pose.addProperty("weather", "clear");
                            pose.addProperty("width", WIDTH);
                            pose.addProperty("height", HEIGHT);
                            pose.addProperty("window_width", client.getWindow().getWidth());
                            pose.addProperty("window_height", client.getWindow().getHeight());
                            return pose;
                        }));
                        JsonObject screenshot = new JsonObject();
                        screenshot.addProperty("path", "screenshots/earth-foundation.png");
                        screenshot.addProperty("status", "capture_started");
                        record.add("screenshot", screenshot);
                        checkpoint(recordFile, record, "capturing_framebuffer");
                        CaptureView.Frame frame = CaptureView.capture(context, "earth-foundation", run.resolve("screenshots"), WIDTH, HEIGHT, 180, 60);
                        Path png = frame.image();
                        screenshot.add("renderedCamera", frame.renderedCamera());
                        screenshot.add("usefulness", frame.usefulness());
                        screenshot.add("attempts", frame.attempts());
                        screenshot.addProperty("status", "written_unverified");
                        FoundationFiles.writeRecord(recordFile, record);
                        BufferedImage decoded = ImageIO.read(png.toFile());
                        require(decoded != null && decoded.getWidth() == WIDTH && decoded.getHeight() == HEIGHT,
                            "Screenshot is not a decoded " + WIDTH + "x" + HEIGHT + " PNG");
                        screenshot.addProperty("path", run.relativize(png).toString().replace('\\', '/'));
                        screenshot.addProperty("sha256", FoundationFiles.sha256(png));
                        screenshot.addProperty("width", decoded.getWidth());
                        screenshot.addProperty("height", decoded.getHeight());
                        screenshot.addProperty("status", "decoded");
                        require(!"unusable".equals(frame.usefulness().get("status").getAsString()),
                            "Foundation capture is unusable: " + frame.usefulness().get("explanation").getAsString());
                        record.add("screenshot", screenshot);
                        checkpoint(recordFile, record, "saving_world");
                    }
                } finally {
                    server.runOnServer(actual -> footprint.forEach(pos ->
                        actual.overworld().getChunkSource().removeTicketWithRadius(TicketType.FORCED, pos, 0)));
                }
            }
            record.addProperty("server_closed_normally", true);
            record.add("saved_world", EarthWorldEvidence.inspectSavedWorld(world, seed));
            String log = Files.readString(run.resolve("runtime/logs/latest.log"));
            JsonArray summaries = new JsonArray();
            log.lines().filter(line -> line.contains("[TX-WORLDGEN] Active Earth generator:")).forEach(summaries::add);
            record.add("worldgen_log_summary", summaries);
            require(!summaries.isEmpty(), "Missing actual [TX-WORLDGEN] Earth summary in this run's log");
            record.addProperty("stage", "finished");
            record.addProperty("status", "complete");
        } catch (Throwable failure) {
            record.addProperty("status", "failed");
            JsonObject error = new JsonObject();
            error.addProperty("type", failure.getClass().getName());
            error.addProperty("message", failure.toString());
            var trace = new java.io.StringWriter();
            failure.printStackTrace(new java.io.PrintWriter(trace));
            error.addProperty("stack_trace", trace.toString());
            record.add("failure", error);
            throw new AssertionError("Earth visual foundation failed at " + record.get("stage") + "; evidence: " + recordFile, failure);
        } finally {
            record.addProperty("finished_at", Instant.now().toString());
            if (world != null) {
                record.addProperty("level_dat_present", Files.isRegularFile(world.resolve("level.dat")));
            }
            try {
                FoundationFiles.writeRecord(recordFile, record);
            } catch (Exception failure) {
                throw new AssertionError("Could not finalize foundation evidence at " + recordFile, failure);
            }
        }
    }

    private static void configurePresentation(ClientGameTestContext context) {
        context.getInput().resizeWindow(WIDTH, HEIGHT);
        context.runOnClient(client -> {
            client.options.renderDistance().set(RENDER_DISTANCE);
            client.options.simulationDistance().set(5);
            client.options.fov().set(70);
            client.options.gamma().set(0.5);
            client.options.bobView().set(false);
            client.options.hideGui = true;
            client.options.setCameraType(CameraType.FIRST_PERSON);
        });
    }

    static Properties serverProperties(Path world) throws IOException {
        Properties properties = new Properties();
        properties.setProperty("level-name", world.toString());
        properties.setProperty("server-ip", "127.0.0.1");
        // The official connect() helper reads getPort(), which retains configured 0 after an ephemeral bind.
        // Select an explicit loopback port; a competing bind fails this run rather than connecting elsewhere.
        try (ServerSocket reservation = new ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"))) {
            properties.setProperty("server-port", Integer.toString(reservation.getLocalPort()));
        }
        properties.setProperty("online-mode", "false");
        properties.setProperty("enforce-secure-profile", "false");
        properties.setProperty("view-distance", Integer.toString(RENDER_DISTANCE));
        properties.setProperty("simulation-distance", Integer.toString(RENDER_DISTANCE));
        properties.setProperty("pause-when-empty-seconds", "0");
        properties.setProperty("enable-query", "false");
        properties.setProperty("enable-rcon", "false");
        properties.setProperty("sync-chunk-writes", "true");
        return properties;
    }

    static JsonObject runtimeInventory() throws IOException {
        FabricLoader loader = FabricLoader.getInstance();
        Set<String> allowed = Set.of("minecraft", "java", "fabricloader", "fabric-api", "architectury",
            "terrarium_expanded", "terrarium_expanded_visual_test", "mixinextras");
        Map<String, String> expectedApiModules = bundledFabricModules(loader.getModContainer("fabric-api").orElseThrow());
        expectedApiModules.put("fabric-client-gametest-api-v1", "4.3.5+bfe9fcf43e");
        // Loom can supply the server API alongside the client API even with its standalone server run disabled.
        expectedApiModules.put("fabric-gametest-api-v1", "3.1.27+4fc5413f3e");
        Map<String, String> expectedToolModules = new TreeMap<>();
        if (System.getProperty("terrarium.visualTest.scenario") != null) {
            try (InputStream input = EarthVisualGameTest.class.getResourceAsStream("/squaremap-modules.json")) {
                require(input != null, "Missing pinned squaremap module inventory");
                JsonParser.parseReader(new InputStreamReader(input, StandardCharsets.UTF_8)).getAsJsonObject()
                    .entrySet().forEach(e -> expectedToolModules.put(e.getKey(), e.getValue().getAsString()));
            }
        }
        JsonObject runtime = new JsonObject();
        runtime.addProperty("java_version", System.getProperty("java.version"));
        runtime.addProperty("java_vendor", System.getProperty("java.vendor"));
        Path commonCodeSource;
        try {
            commonCodeSource = Path.of(TerrariumExpanded.class.getProtectionDomain().getCodeSource().getLocation().toURI()).toRealPath();
        } catch (java.net.URISyntaxException failure) {
            throw new IOException("Could not identify the loaded Terrarium common code", failure);
        }
        runtime.addProperty("terrarium_common_code_source", commonCodeSource.toString());
        JsonObject expectedModules = new JsonObject();
        expectedApiModules.forEach(expectedModules::addProperty);
        runtime.add("expected_fabric_api_module_versions", expectedModules);
        JsonObject tools = new JsonObject(); expectedToolModules.forEach(tools::addProperty);
        runtime.add("expected_observation_tool_module_versions", tools);
        runtime.addProperty("observation_tool_inventory_source", "squaremap-modules.json; exact recursive nested metadata from SHA-256 pinned release");
        runtime.addProperty("fabric_api_module_inventory_source", "fabric-api/META-INF/jars/*/fabric.mod.json plus pinned GameTest APIs");
        JsonArray mods = new JsonArray();
        boolean coreOnly = true;
        for (ModContainer mod : loader.getAllMods().stream().sorted(Comparator.comparing(m -> m.getMetadata().getId())).toList()) {
            JsonObject entry = new JsonObject();
            String id = mod.getMetadata().getId();
            String version = mod.getMetadata().getVersion().getFriendlyString();
            String expectedVersion = expectedToolModules.containsKey(id) ? expectedToolModules.get(id) : expectedApiModules.get(id);
            boolean versionMatches = expectedVersion == null || expectedVersion.equals(version);
            boolean generatedCommon = isGeneratedCommonContainer(loader, mod, commonCodeSource);
            boolean accepted = (allowed.contains(id) || expectedVersion != null || generatedCommon) && versionMatches;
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

    private static boolean isGeneratedCommonContainer(FabricLoader loader, ModContainer mod, Path commonCodeSource) throws IOException {
        CustomValue marker = mod.getMetadata().getCustomValue("fabric-loom:generated");
        if (!loader.isDevelopmentEnvironment() || marker == null || marker.getType() != CustomValue.CvType.BOOLEAN
                || !marker.getAsBoolean() || mod.getOrigin().getKind() != ModOrigin.Kind.PATH) {
            return false;
        }
        for (Path origin : mod.getOrigin().getPaths()) {
            if (origin.toRealPath().equals(commonCodeSource)) {
                return true;
            }
        }
        return false;
    }

    private static Map<String, String> bundledFabricModules(ModContainer fabricApi) throws IOException {
        Map<String, String> modules = new TreeMap<>();
        // Loom removes the aggregate's "jars" metadata when flattening dependencies for development.
        // Its embedded jars remain readable, so derive the exact official module IDs and versions from those bytes.
        for (Path root : fabricApi.getRootPaths()) {
            Path jars = root.resolve("META-INF/jars");
            if (!Files.isDirectory(jars)) {
                continue;
            }
            try (var paths = Files.list(jars)) {
                for (Path jar : paths.filter(path -> path.getFileName().toString().endsWith(".jar")).toList()) {
                    try (JarInputStream archive = new JarInputStream(Files.newInputStream(jar))) {
                        boolean foundMetadata = false;
                        for (JarEntry entry; (entry = archive.getNextJarEntry()) != null;) {
                            if (!"fabric.mod.json".equals(entry.getName())) {
                                continue;
                            }
                            JsonObject metadata = JsonParser.parseReader(new InputStreamReader(archive, StandardCharsets.UTF_8))
                                .getAsJsonObject();
                            String id = metadata.get("id").getAsString();
                            String version = metadata.get("version").getAsString();
                            String previous = modules.putIfAbsent(id, version);
                            require(previous == null || previous.equals(version), "Conflicting bundled Fabric API versions for " + id);
                            foundMetadata = true;
                            break;
                        }
                        require(foundMetadata, "Bundled Fabric API jar has no mod metadata: " + jar);
                    }
                }
            }
        }
        require(!modules.isEmpty(), "Could not read the pinned Fabric API's bundled module inventory");
        return modules;
    }

    private static void verifyPinnedVersion(String id, String expected) {
        String actual = FabricLoader.getInstance().getModContainer(id).orElseThrow().getMetadata().getVersion().getFriendlyString();
        require(expected.equals(actual), "Expected pinned " + id + " " + expected + ", found " + actual);
    }

    private static void checkpoint(Path file, JsonObject record, String stage) throws Exception {
        record.addProperty("stage", stage);
        FoundationFiles.writeRecord(file, record);
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new AssertionError(message);
        }
    }
}
