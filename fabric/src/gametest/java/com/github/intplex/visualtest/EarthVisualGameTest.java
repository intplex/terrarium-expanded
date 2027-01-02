package com.github.intplex.visualtest;

import com.github.intplex.TerrariumExpanded;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import net.fabricmc.fabric.api.client.gametest.v1.FabricClientGameTest;
import net.fabricmc.fabric.api.client.gametest.v1.context.ClientGameTestContext;
import net.fabricmc.fabric.api.client.gametest.v1.context.TestDedicatedServerContext;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.CameraType;
import net.minecraft.client.gui.screens.worldselection.WorldCreationUiState;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.level.ChunkResult;
import net.minecraft.server.level.TicketType;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.chunk.ChunkAccess;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.gamerules.GameRules;
import net.minecraft.world.level.levelgen.Heightmap;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Properties;
import java.util.concurrent.CompletableFuture;

import javax.imageio.ImageIO;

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
        record.addProperty(
                "requested_seed", System.getProperty("terrarium.visualTest.seed", "7123456"));
        Path world = null;
        List<ChunkPos> footprint = new ArrayList<>();
        try {
            FoundationFiles.writeRecord(recordFile, record);
            long seed = Long.parseLong(record.get("requested_seed").getAsString());
            checkpoint(recordFile, record, "runtime_inventory");
            JsonObject inventory = runtimeInventory();
            record.add("runtime", inventory);
            FoundationFiles.writeRecord(recordFile, record);
            require(
                    inventory.get("core_only").getAsBoolean(),
                    "Unexpected mods in core-only visual runtime; see inventory");
            verifyPinnedVersion("minecraft", "1.21.11");
            verifyPinnedVersion("fabricloader", "0.18.5");
            verifyPinnedVersion("fabric-api", "0.141.3+1.21.11");
            verifyPinnedVersion("fabric-client-gametest-api-v1", "4.3.5+bfe9fcf43e");
            verifyPinnedVersion("architectury", "19.0.1");
            world =
                    FoundationFiles.freshWorld(
                            Path.of(System.getProperty("terrarium.visualTest.projectDir")),
                            run,
                            FabricLoader.getInstance().getGameDir());
            record.addProperty("world_path", world.toString());
            Properties properties = serverProperties(world);
            record.addProperty("server_address", "127.0.0.1");
            record.addProperty(
                    "server_port", Integer.parseInt(properties.getProperty("server-port")));
            record.addProperty("requested_preset", "terrarium_expanded:earth");
            checkpoint(recordFile, record, "creating_dedicated_earth_world");
            try (TestDedicatedServerContext server =
                    context.worldBuilder()
                            .setUseConsistentSettings(false)
                            .adjustSettings(creator -> {
                                var preset =
                                        creator.getSettings()
                                                .worldgenLoadContext()
                                                .lookupOrThrow(Registries.WORLD_PRESET)
                                                .getOrThrow(
                                                        ResourceKey.create(
                                                                Registries.WORLD_PRESET,
                                                                TerrariumExpanded.id("earth")));
                                creator.setWorldType(
                                        new WorldCreationUiState.WorldTypeEntry(preset));
                                creator.setSeed(Long.toString(seed));
                                creator.setName("Terrarium visual foundation");
                            })
                            .createServer(properties)) {
                record.addProperty("server_created", true);
                checkpoint(recordFile, record, "verifying_live_earth_world");
                record.add(
                        "world",
                        server.computeOnServer(actual -> EarthWorldEvidence.inspect(actual, seed)));
                var spawn =
                        server.computeOnServer(actual -> actual.overworld().getRespawnData().pos());
                ChunkPos center = new ChunkPos(spawn);
                for (int z = center.z - RENDER_DISTANCE; z <= center.z + RENDER_DISTANCE; z++) {
                    for (int x = center.x - RENDER_DISTANCE; x <= center.x + RENDER_DISTANCE; x++) {
                        footprint.add(new ChunkPos(x, z));
                    }
                }
                record.add(
                        "footprint",
                        server.computeOnServer(
                                actual -> EarthWorldEvidence.inspectFootprint(actual, footprint)));
                checkpoint(recordFile, record, "generating_spawn_footprint");
                var chunks =
                        server.computeOnServer(actual -> {
                            var source = actual.overworld().getChunkSource();
                            footprint.forEach(
                                    pos -> source.addTicketWithRadius(TicketType.FORCED, pos, 0));
                            return source;
                        });
                try {
                    // getChunkFuture blocks when called on the server thread. Request off-thread,
                    // then tick
                    // the game.
                    List<CompletableFuture<ChunkResult<ChunkAccess>>> requests = new ArrayList<>();
                    for (ChunkPos pos : footprint) {
                        requests.add(chunks.getChunkFuture(pos.x, pos.z, ChunkStatus.FULL, true));
                    }
                    try {
                        context.waitFor(
                                client -> requests.stream().allMatch(CompletableFuture::isDone),
                                GENERATION_TIMEOUT);
                        for (int index = 0; index < requests.size(); index++) {
                            ChunkResult<ChunkAccess> result = requests.get(index).join();
                            require(
                                    result.isSuccess(),
                                    "FULL request failed for "
                                            + footprint.get(index)
                                            + ": "
                                            + result);
                        }
                    } finally {
                        record.add(
                                "footprint",
                                server.computeOnServer(actual ->
                                        EarthWorldEvidence.inspectFootprint(actual, footprint)));
                        FoundationFiles.writeRecord(recordFile, record);
                    }
                    require(
                            record.getAsJsonObject("footprint").get("complete").getAsBoolean(),
                            "Declared footprint has missing, non-FULL, or failed Earth chunks");
                    double x = center.getMiddleBlockX() + 0.5;
                    double z = center.getMiddleBlockZ() + 0.5;
                    // Keep ground inside the short render distance's fog range, while clearing this
                    // column's
                    // surface.
                    double y =
                            server.computeOnServer(actual ->
                                    actual.overworld()
                                            .getHeight(
                                                    Heightmap.Types.WORLD_SURFACE,
                                                    center.getMiddleBlockX(),
                                                    center.getMiddleBlockZ()))
                                    + 8.0;
                    configurePresentation(context);
                    checkpoint(recordFile, record, "connecting_client");
                    try (var connection = server.connect()) {
                        checkpoint(recordFile, record, "positioning_camera");
                        server.runCommand("gamemode spectator @a");
                        server.runCommand(
                                String.format(Locale.ROOT, "tp @a %.3f %.3f %.3f 180 60", x, y, z));
                        server.runOnServer(actual -> {
                            actual.overworld().setDayTime(6000L);
                            actual.overworld().setWeatherParameters(0, 6000, false, false);
                            actual.overworld()
                                    .getGameRules()
                                    .set(GameRules.ADVANCE_TIME, false, actual);
                            actual.overworld()
                                    .getGameRules()
                                    .set(GameRules.ADVANCE_WEATHER, false, actual);
                        });
                        context.waitFor(
                                client ->
                                        client.player != null
                                                && client.player.isSpectator()
                                                && client.player.distanceToSqr(x, y, z) < 0.01
                                                && Math.abs(client.player.getXRot() - 60) < 0.01
                                                && Math.abs(
                                                                Math.IEEEremainder(
                                                                        client.player.getYRot()
                                                                                - 180,
                                                                        360))
                                                        < 0.01,
                                400);
                        checkpoint(recordFile, record, "waiting_for_client_chunks");
                        int downloadTicks =
                                connection
                                        .getClientWorld()
                                        .waitForChunksDownload(GENERATION_TIMEOUT);
                        int renderTicks =
                                connection.getClientWorld().waitForChunksRender(GENERATION_TIMEOUT);
                        record.addProperty("chunk_download_wait_ticks", downloadTicks);
                        record.addProperty("chunk_render_wait_ticks", renderTicks);
                        context.waitTicks(5);
                        record.add(
                                "presentation",
                                context.computeOnClient(client -> {
                                    JsonObject pose = new JsonObject();
                                    pose.addProperty("x", client.player.getX());
                                    pose.addProperty("y", client.player.getY());
                                    pose.addProperty("z", client.player.getZ());
                                    pose.addProperty("yaw", client.player.getYRot());
                                    pose.addProperty("pitch", client.player.getXRot());
                                    pose.addProperty("eye_y", client.player.getEyeY());
                                    pose.addProperty(
                                            "height_reference", "world_surface_at_camera_column");
                                    pose.addProperty("height_offset", 8);
                                    pose.addProperty("game_mode", "spectator");
                                    pose.addProperty(
                                            "camera", client.options.getCameraType().name());
                                    pose.addProperty(
                                            "render_distance",
                                            client.options.renderDistance().get());
                                    pose.addProperty(
                                            "simulation_distance",
                                            client.options.simulationDistance().get());
                                    pose.addProperty("fov", client.options.fov().get());
                                    pose.addProperty("gamma", client.options.gamma().get());
                                    pose.addProperty("bob_view", client.options.bobView().get());
                                    pose.addProperty(
                                            "chunk_section_fade_in_time",
                                            client.options.chunkSectionFadeInTime().get());
                                    pose.addProperty("hide_gui", client.options.hideGui);
                                    pose.addProperty("day_time", client.level.getDayTime());
                                    pose.addProperty("weather", "clear");
                                    pose.addProperty("width", WIDTH);
                                    pose.addProperty("height", HEIGHT);
                                    pose.addProperty("window_width", client.getWindow().getWidth());
                                    pose.addProperty(
                                            "window_height", client.getWindow().getHeight());
                                    return pose;
                                }));
                        JsonObject screenshot = new JsonObject();
                        screenshot.addProperty("path", "screenshots/earth-foundation.png");
                        screenshot.addProperty("status", "capture_started");
                        record.add("screenshot", screenshot);
                        checkpoint(recordFile, record, "capturing_framebuffer");
                        CaptureView.Frame frame =
                                CaptureView.capture(
                                        context,
                                        "earth-foundation",
                                        run.resolve("screenshots"),
                                        WIDTH,
                                        HEIGHT,
                                        180,
                                        60);
                        Path png = frame.image();
                        screenshot.add("renderedCamera", frame.renderedCamera());
                        screenshot.add("usefulness", frame.usefulness());
                        screenshot.add("attempts", frame.attempts());
                        screenshot.addProperty("status", "written_unverified");
                        FoundationFiles.writeRecord(recordFile, record);
                        BufferedImage decoded = ImageIO.read(png.toFile());
                        require(
                                decoded != null
                                        && decoded.getWidth() == WIDTH
                                        && decoded.getHeight() == HEIGHT,
                                "Screenshot is not a decoded " + WIDTH + "x" + HEIGHT + " PNG");
                        screenshot.addProperty(
                                "path", run.relativize(png).toString().replace('\\', '/'));
                        screenshot.addProperty("sha256", FoundationFiles.sha256(png));
                        screenshot.addProperty("width", decoded.getWidth());
                        screenshot.addProperty("height", decoded.getHeight());
                        screenshot.addProperty("status", "decoded");
                        require(
                                !"unusable".equals(frame.usefulness().get("status").getAsString()),
                                "Foundation capture is unusable: "
                                        + frame.usefulness().get("explanation").getAsString());
                        record.add("screenshot", screenshot);
                        checkpoint(recordFile, record, "saving_world");
                    }
                } finally {
                    server.runOnServer(actual ->
                            footprint.forEach(pos ->
                                    actual.overworld()
                                            .getChunkSource()
                                            .removeTicketWithRadius(TicketType.FORCED, pos, 0)));
                }
            }
            record.addProperty("server_closed_normally", true);
            record.add("saved_world", EarthWorldEvidence.inspectSavedWorld(world, seed));
            String log = Files.readString(run.resolve("runtime/logs/latest.log"));
            JsonArray summaries = new JsonArray();
            log.lines()
                    .filter(line -> line.contains("[TX-WORLDGEN] Active Earth generator:"))
                    .forEach(summaries::add);
            record.add("worldgen_log_summary", summaries);
            require(
                    !summaries.isEmpty(),
                    "Missing actual [TX-WORLDGEN] Earth summary in this run's log");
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
            throw new AssertionError(
                    "Earth visual foundation failed at "
                            + record.get("stage")
                            + "; evidence: "
                            + recordFile,
                    failure);
        } finally {
            record.addProperty("finished_at", Instant.now().toString());
            if (world != null) {
                record.addProperty(
                        "level_dat_present", Files.isRegularFile(world.resolve("level.dat")));
            }
            try {
                FoundationFiles.writeRecord(recordFile, record);
            } catch (Exception failure) {
                throw new AssertionError(
                        "Could not finalize foundation evidence at " + recordFile, failure);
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
        // The official connect() helper reads getPort(), which retains configured 0 after an
        // ephemeral
        // bind.
        // Select an explicit loopback port; a competing bind fails this run rather than connecting
        // elsewhere.
        try (ServerSocket reservation =
                new ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"))) {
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
        return RuntimeInventory.inspect("client");
    }

    private static void verifyPinnedVersion(String id, String expected) {
        String actual =
                FabricLoader.getInstance()
                        .getModContainer(id)
                        .orElseThrow()
                        .getMetadata()
                        .getVersion()
                        .getFriendlyString();
        require(
                expected.equals(actual),
                "Expected pinned " + id + " " + expected + ", found " + actual);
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
