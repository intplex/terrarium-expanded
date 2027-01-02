package com.github.intplex.visualtest;

import com.github.intplex.TerrariumExpanded;
import com.github.intplex.visualtest.mixin.WorldCreationScreenAccess;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import net.fabricmc.fabric.api.client.gametest.v1.context.ClientGameTestContext;
import net.fabricmc.fabric.api.client.gametest.v1.context.TestDedicatedServerContext;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.CameraType;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.ConfirmScreen;
import net.minecraft.client.gui.screens.TitleScreen;
import net.minecraft.client.gui.screens.worldselection.CreateWorldScreen;
import net.minecraft.client.gui.screens.worldselection.WorldCreationUiState;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.ResourceKey;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.DataPackConfig;
import net.minecraft.world.level.WorldDataConfiguration;
import net.minecraft.world.level.gamerules.GameRules;
import net.minecraft.world.level.levelgen.Heightmap;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CompletableFuture;

import javax.imageio.ImageIO;

/**
 * Scenario orchestration on the official client GameTest thread. No replacement world generator or
 * camera.
 */
final class RegionReviewGameTest {
    private final Path run = Path.of(System.getProperty("terrarium.visualTest.runDir"));
    private final Path project = Path.of(System.getProperty("terrarium.visualTest.projectDir"));
    private final JsonObject manifest = new JsonObject();
    private final JsonObject results = new JsonObject();
    private final JsonArray assertions = new JsonArray();
    private final JsonArray stages = new JsonArray();
    private JsonObject activeStage;
    private String phase = "setup";
    private ClientGameTestContext fileContext;
    private final boolean mapOnly = Boolean.getBoolean("terrarium.visualTest.mapOnly");
    private final boolean screenshots =
            Boolean.parseBoolean(System.getProperty("terrarium.visualTest.screenshots", "true"));

    void runTest(ClientGameTestContext context) {
        fileContext = context;
        Instant start = Instant.now();
        manifest.addProperty("schemaVersion", 1);
        manifest.addProperty(
                "requestedBackend",
                System.getProperty("terrarium.visualTest.requestedBackend", "auto"));
        manifest.addProperty("resolvedBackend", "client");
        manifest.addProperty("runId", System.getProperty("terrarium.visualTest.runId"));
        manifest.addProperty("startedAt", start.toString());
        manifest.addProperty("runtimePath", "runtime");
        manifest.addProperty("worldPath", "runtime/earth-world");
        manifest.addProperty("status", "incomplete");
        manifest.addProperty("evidenceMode", mapOnly ? "maps" : "diagnostics");
        manifest.addProperty("initialCapturesRequested", !mapOnly && screenshots);
        results.addProperty("schemaVersion", 1);
        results.addProperty(
                "requestedBackend",
                System.getProperty("terrarium.visualTest.requestedBackend", "auto"));
        results.addProperty("resolvedBackend", "client");
        results.add("runId", manifest.get("runId"));
        results.addProperty("status", "incomplete");
        JsonObject baseline = new JsonObject();
        baseline.addProperty("status", "not_requested");
        results.add("baselineComparison", baseline);
        results.add("assertions", assertions);
        results.add("stages", stages);
        JsonObject comparison = new JsonObject();
        comparison.addProperty("status", "not-requested");
        comparison.addProperty(
                "reason",
                "No approved baseline requested; semantic assertions remain independent.");
        results.add("comparison", comparison);
        Path world = null;
        RegionCacheFiles.Session cache = null;
        LiveReviewSession liveReview = null;
        Throwable error = null;
        boolean terrainAssertionFailed = false;
        try {
            checkpoint("setup");
            Path input = Path.of(System.getProperty("terrarium.visualTest.scenario"));
            JsonObject expectedFailure = ScenarioDefinition.readExpectedFailure(input);
            JsonObject original = JsonParser.parseString(Files.readString(input)).getAsJsonObject();
            if (original.has("id")
                    && original.get("id").isJsonPrimitive()
                    && original.get("id").getAsJsonPrimitive().isString()) {
                manifest.add("scenarioId", original.get("id"));
            }
            if (manifest.has("scenarioId")) {
                results.add("scenarioId", manifest.get("scenarioId"));
            }
            if (original.has("seed")
                    && original.get("seed").isJsonPrimitive()
                    && original.get("seed").getAsJsonPrimitive().isString()) {
                manifest.add("requestedSeed", original.get("seed"));
            }
            ScenarioDefinition scenario;
            try {
                scenario = ScenarioDefinition.load(input, project);
            } catch (ScenarioDefinition.ConfigurationException failure) {
                if (ScenarioDefinition.matchesExpectedFailure(expectedFailure, failure)) {
                    assertion(
                            "expected-configuration-failure",
                            true,
                            expectedFailure,
                            failure.code() + ": " + failure.getMessage(),
                            "scenario.json");
                    results.addProperty("status", "passed");
                    manifest.addProperty("expectedStartupFailure", true);
                    return;
                }
                throw failure;
            }
            require(expectedFailure == null, "Expected configuration failure did not occur");
            scenario.stage(run);
            boolean captureInitial = !mapOnly && screenshots && !scenario.captures().isEmpty();
            manifest.addProperty("initialCapturesRequested", captureInitial);
            manifest.addProperty("scenarioId", scenario.id());
            results.addProperty("scenarioId", scenario.id());
            manifest.addProperty("requestedSeed", scenario.seed());
            manifest.addProperty(
                    "scenarioSha256", FoundationFiles.sha256(run.resolve("scenario.json")));
            manifest.addProperty("resolvedPresetPath", "configuration/resolved-earth-preset.json");
            manifest.addProperty(
                    "resolvedPresetSha256",
                    FoundationFiles.sha256(
                            run.resolve("configuration/resolved-earth-preset.json")));
            manifest.add("settings", scenario.request().get("settings"));
            manifest.add("serverProperties", scenario.serverProperties());
            JsonObject launch =
                    JsonParser.parseString(Files.readString(run.resolve("launch.json")))
                            .getAsJsonObject();
            manifest.add("code", launch.get("code"));
            JsonObject runtime = EarthVisualGameTest.runtimeInventory();
            runtime.add("contentFingerprints", RegionArtifacts.runtimeHashes());
            manifest.add("runtime", runtime);
            manifest.add("mappingRecoveryAssets", RegionArtifacts.resourceFingerprints());
            require(
                    runtime.get("core_only").getAsBoolean(),
                    "Unexpected addon in core-only scenario runtime");
            for (String[] pinned :
                    new String[][] {
                        {"minecraft", "1.21.11"},
                        {"fabricloader", "0.18.5"},
                        {"fabric-api", "0.141.3+1.21.11"},
                        {"fabric-client-gametest-api-v1", "4.3.5+bfe9fcf43e"},
                        {"architectury", "19.0.1"}
                    }) {
                require(
                        FabricLoader.getInstance()
                                .getModContainer(pinned[0])
                                .orElseThrow()
                                .getMetadata()
                                .getVersion()
                                .getFriendlyString()
                                .equals(pinned[1]),
                        "Pinned runtime version differs: " + pinned[0]);
            }
            assertion(
                    "setup",
                    true,
                    "validated scenario and clean pinned runtime",
                    "validated",
                    "scenario.json");
            for (String name : List.of("scenario-catalogue.json", "player-option-coverage.json")) {
                Files.copy(
                        project.resolve("fabric/src/gametest/resources/" + name),
                        run.resolve("configuration/" + name));
            }
            world =
                    FoundationFiles.freshWorld(
                            project, run, FabricLoader.getInstance().getGameDir());
            cache =
                    RegionCacheFiles.restore(
                            project,
                            run,
                            ScenarioDefinition.profile(scenario.resolvedPreset()),
                            !mapOnly);
            var properties = EarthVisualGameTest.serverProperties(world);
            boolean structures =
                    scenario.serverProperties().get("generate-structures").getAsBoolean();
            properties.setProperty("generate-structures", Boolean.toString(structures));
            properties.setProperty("view-distance", "4");
            Path freshWorld = world;
            int configuredZoom =
                    com.github.intplex.earth.terrain.EarthGenerationProfile.CODEC
                            .codec()
                            .parse(
                                    com.mojang.serialization.JsonOps.INSTANCE,
                                    ScenarioDefinition.profile(scenario.resolvedPreset()))
                            .getOrThrow()
                            .zoom();
            RegionBounds configuredBounds = RegionBounds.resolve(scenario.region(), configuredZoom);
            boolean calibrateRenderer =
                    scenario.request().has("rendererCalibration")
                            && scenario.request().get("rendererCalibration").getAsBoolean();
            RegionBounds renderBounds =
                    calibrateRenderer
                            ? RendererCalibration.renderBounds(configuredBounds)
                            : configuredBounds;
            SquaremapCollector.configure(renderBounds, run);
            checkpoint("profile");
            try (TestDedicatedServerContext server =
                    context.worldBuilder()
                            .setUseConsistentSettings(false)
                            .adjustSettings(creator -> {
                                loadPlayerPacks(scenario, creator);
                                if (!scenario.stagedPacks(run).isEmpty()) {
                                    try {
                                        // The official builder deletes its target before invoking
                                        // this callback.
                                        // Its dedicated-server onCreate mixin writes level.dat but
                                        // skips vanilla's pack
                                        // copy.
                                        Path installed =
                                                FoundationFiles.prepareFreshWorldDatapacks(
                                                        run, freshWorld);
                                        for (var pack : scenario.stagedPacks(run)) {
                                            copyPack(
                                                    pack.path(),
                                                    installed.resolve(pack.path().getFileName()));
                                        }
                                    } catch (Exception failure) {
                                        throw new IllegalStateException(
                                                "Cannot install player packs in fresh server save",
                                                failure);
                                    }
                                }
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
                                creator.setSeed(scenario.seed());
                                creator.setGenerateStructures(structures);
                                creator.setName("Terrarium region " + scenario.id());
                            })
                            .createServer(properties)) {
                JsonObject actual =
                        server.computeOnServer(s ->
                                EarthWorldEvidence.inspect(
                                        s,
                                        scenario.seedLong(),
                                        scenario.resolvedPreset(),
                                        scenario.bundled() && scenario.stagedPacks(run).isEmpty()));
                manifest.add("world", actual);
                JsonArray installedPacks = new JsonArray();
                for (var pack : scenario.stagedPacks(run)) {
                    Path installed =
                            freshWorld.resolve("datapacks").resolve(pack.path().getFileName());
                    String expectedHash =
                            Files.isDirectory(pack.path())
                                    ? ScenarioDefinition.hashTree(pack.path())
                                    : FoundationFiles.sha256(pack.path());
                    String installedHash =
                            Files.isDirectory(installed)
                                    ? ScenarioDefinition.hashTree(installed)
                                    : FoundationFiles.sha256(installed);
                    require(
                            expectedHash.equals(installedHash),
                            "Installed player pack bytes differ: " + pack.id());
                    JsonObject packRecord = new JsonObject();
                    packRecord.addProperty("id", pack.id());
                    packRecord.addProperty("path", relative(installed));
                    packRecord.addProperty("sha256", installedHash);
                    installedPacks.add(packRecord);
                }
                manifest.add("installedWorldPacks", installedPacks);
                require(
                        actual.get("generate_structures").getAsBoolean() == structures,
                        "Active structure setting differs");
                verifyPackOrder(actual, scenario);
                assertion(
                        "active-earth-profile",
                        true,
                        "requested profile, seed, packs, vanilla biome resolution",
                        actual,
                        "manifest.json#world");
                int zoom = actual.getAsJsonObject("profile_options").get("zoom").getAsInt();
                RegionBounds bounds = RegionBounds.resolve(scenario.region(), zoom);
                JsonObject region = bounds.toJson();
                String order = scenario.region().get("requestOrder").getAsString();
                int concurrency =
                        order.equals("bounded-parallel")
                                ? (scenario.region().has("concurrency")
                                        ? scenario.region().get("concurrency").getAsInt()
                                        : 4)
                                : 1;
                region.addProperty("requestOrder", order);
                region.addProperty("concurrency", concurrency);
                manifest.add("region", region);
                List<ChunkPos> chunks =
                        bounds.requestedChunks(order).stream()
                                .map(p -> new ChunkPos(p.x(), p.z()))
                                .toList();
                checkpoint("generation");
                ServerExecution execution = new ClientServerExecution(context, server);
                try {
                    try {
                        RegionGeneration.generate(
                                execution,
                                chunks,
                                concurrency,
                                deadline(scenario, "generationTicks", 20 * 600),
                                region);
                    } finally {
                        checkpoint("generation");
                    }
                    assertion(
                            "all-requested-chunks-full",
                            true,
                            bounds.requestedChunkCount(),
                            region.getAsJsonObject("completion").get("completed_chunk_count"),
                            "manifest.json#region");
                    JsonObject stabilization = new JsonObject();
                    stabilization.addProperty("policyVersion", "observed-live-v1");
                    stabilization.addProperty(
                            "policy",
                            "Noon and clear weather fixed; fluid/random/entity ticks continue. Map, extraction and captures are sequential observations with recorded ticks.");
                    stabilization.addProperty("generationSettingsChanged", false);
                    manifest.add("stabilization", stabilization);
                    server.runOnServer(s -> {
                        s.overworld().setDayTime(6000);
                        s.overworld().setWeatherParameters(0, 6000, false, false);
                        s.overworld().getGameRules().set(GameRules.ADVANCE_TIME, false, s);
                        s.overworld().getGameRules().set(GameRules.ADVANCE_WEATHER, false, s);
                    });
                    stabilization.addProperty(
                            "startedTick", (int) server.computeOnServer(s -> s.getTickCount()));
                    checkpoint("squaremap");
                    JsonObject calibration =
                            calibrateRenderer
                                    ? server.computeOnServer(
                                            s -> RendererCalibration.place(s.overworld(), bounds))
                                    : null;
                    if (calibration != null) {
                        manifest.add("rendererCalibration", calibration);
                    }
                    manifest.add(
                            "squaremap",
                            SquaremapClientCollector.collect(
                                    context,
                                    server,
                                    bounds,
                                    renderBounds,
                                    run,
                                    deadline(scenario, "mapTicks", 20 * 600)));
                    if (calibration != null) {
                        manifest.add(
                                "rendererCalibration",
                                RendererCalibration.collect(
                                        run,
                                        bounds,
                                        calibration,
                                        manifest.getAsJsonObject("squaremap")));
                    }
                    assertion(
                            "squaremap-coverage",
                            true,
                            "complete opaque one-pixel-per-column live map",
                            manifest.get("squaremap"),
                            "images/surface.png");
                    if (!mapOnly) {
                        checkpoint("extraction");
                        long extractionStart = System.nanoTime();
                        var snapshot =
                                server.computeOnServer(
                                        s -> WorldDiagnostics.snapshot(s.overworld(), bounds));
                        var encoding =
                                CompletableFuture.supplyAsync(() -> {
                                    try {
                                        return WorldDiagnostics.write(snapshot, run);
                                    } catch (Exception failure) {
                                        throw new java.util.concurrent.CompletionException(failure);
                                    }
                                });
                        context.waitFor(
                                c -> encoding.isDone(), deadline(scenario, "mapTicks", 20 * 600));
                        JsonObject diagnostics = encoding.join();
                        diagnostics.addProperty("status", "complete");
                        diagnostics.addProperty(
                                "durationMillis",
                                (System.nanoTime() - extractionStart) / 1_000_000);
                        diagnostics.addProperty(
                                "completedTick",
                                (int) server.computeOnServer(s -> s.getTickCount()));
                        manifest.add("diagnostics", diagnostics);
                        manifest.add(
                                "investigations",
                                server.computeOnServer(
                                        s -> TerrainInvestigationEvidence.capture(s, bounds, run)));
                        checkpoint("assertions");
                        if (diagnostics.has("assertions")) {
                            diagnostics.getAsJsonArray("assertions").forEach(assertions::add);
                        }
                        RegionMeasurements.evaluate(
                                scenario.request().getAsJsonArray("expectations"),
                                diagnostics,
                                assertions);
                        terrainAssertionFailed =
                                java.util.stream.StreamSupport.stream(
                                                assertions.spliterator(), false)
                                        .anyMatch(a ->
                                                "failed"
                                                        .equals(
                                                                a.getAsJsonObject()
                                                                        .get("status")
                                                                        .getAsString()));
                        finishStage(
                                terrainAssertionFailed ? "failed" : "passed",
                                "Generated-world semantic assertions evaluated; see assertions");
                    } else {
                        checkpoint("extraction");
                        finishStage(
                                "not-requested",
                                "Map-only mode retains rendered surface evidence; detailed block extraction was not requested");
                        checkpoint("assertions");
                        finishStage(
                                "not-requested",
                                "Map-only mode has no declared semantic terrain expectations; generation and save checks remain required");
                    }
                    checkpoint("capture");
                    JsonArray captures = new JsonArray();
                    manifest.add("captures", captures);
                    if (!captureInitial) {
                        finishStage("not-requested", "No initial Minecraft screenshots requested");
                    }
                    if (captureInitial || Boolean.getBoolean("terrarium.visualTest.liveReview")) {
                        configurePresentation(context);
                        try (var connection = server.connect()) {
                            server.runCommand("gamemode spectator @a");
                            server.runOnServer(s -> {
                                s.overworld().setDayTime(6000);
                                s.overworld().setWeatherParameters(0, 6000, false, false);
                                s.overworld().getGameRules().set(GameRules.ADVANCE_TIME, false, s);
                                s.overworld()
                                        .getGameRules()
                                        .set(GameRules.ADVANCE_WEATHER, false, s);
                            });
                            if (captureInitial) {
                                Files.createDirectories(run.resolve("captures"));
                            }
                            for (JsonElement item :
                                    captureInitial ? scenario.captures() : new JsonArray()) {
                                long captureStart = System.nanoTime();
                                JsonObject capture = item.getAsJsonObject();
                                String id = capture.get("id").getAsString();
                                double x = bounds.centerX(), z = bounds.centerZ();
                                double y =
                                        capture.has("y")
                                                ? capture.get("y").getAsDouble()
                                                : server.computeOnServer(s ->
                                                        s.overworld()
                                                                .getHeight(
                                                                        Heightmap.Types
                                                                                .WORLD_SURFACE,
                                                                        (int) Math.floor(x),
                                                                        (int) Math.floor(z)))
                                                        + capture.get("surfaceOffset")
                                                                .getAsDouble();
                                float yaw = capture.get("yaw").getAsFloat(),
                                        pitch = capture.get("pitch").getAsFloat();
                                server.runCommand(
                                        String.format(
                                                Locale.ROOT,
                                                "tp @a %.4f %.4f %.4f %.4f %.4f",
                                                x,
                                                y,
                                                z,
                                                yaw,
                                                pitch));
                                context.waitFor(
                                        c ->
                                                c.player != null
                                                        && c.player.isSpectator()
                                                        && c.player.distanceToSqr(x, y, z) < .01
                                                        && Math.abs(c.player.getXRot() - pitch)
                                                                < .01
                                                        && Math.abs(
                                                                        Math.IEEEremainder(
                                                                                c.player.getYRot()
                                                                                        - yaw,
                                                                                360))
                                                                < .01,
                                        400);
                                int width = capture.get("width").getAsInt(),
                                        height = capture.get("height").getAsInt();
                                context.getInput().resizeWindow(width, height);
                                JsonObject observation = new JsonObject();
                                observation.addProperty("id", id);
                                observation.addProperty("status", "incomplete");
                                captures.add(observation);
                                int renderDeadline = deadline(scenario, "renderTicks", 20 * 300);
                                observation.addProperty(
                                        "downloadWaitTicks",
                                        connection
                                                .getClientWorld()
                                                .waitForChunksDownload(renderDeadline));
                                observation.addProperty(
                                        "renderWaitTicks",
                                        connection
                                                .getClientWorld()
                                                .waitForChunksRender(renderDeadline));
                                context.waitTicks(5);
                                observation.add(
                                        "pose",
                                        context.computeOnClient(c -> {
                                            JsonObject pose = new JsonObject();
                                            pose.addProperty("x", c.player.getX());
                                            pose.addProperty("y", c.player.getY());
                                            pose.addProperty("z", c.player.getZ());
                                            pose.addProperty("eyeY", c.player.getEyeY());
                                            pose.addProperty("yaw", c.player.getYRot());
                                            pose.addProperty("pitch", c.player.getXRot());
                                            pose.addProperty(
                                                    "framebufferWidth", c.getWindow().getWidth());
                                            pose.addProperty(
                                                    "framebufferHeight", c.getWindow().getHeight());
                                            pose.addProperty("clientTick", c.level.getGameTime());
                                            pose.addProperty(
                                                    "renderDistance",
                                                    c.options.renderDistance().get());
                                            pose.addProperty(
                                                    "simulationDistance",
                                                    c.options.simulationDistance().get());
                                            pose.addProperty("fov", c.options.fov().get());
                                            pose.addProperty("gamma", c.options.gamma().get());
                                            pose.addProperty("bobView", c.options.bobView().get());
                                            pose.addProperty("hideGui", c.options.hideGui);
                                            pose.addProperty(
                                                    "camera", c.options.getCameraType().name());
                                            pose.addProperty(
                                                    "chunkSectionFadeInTime",
                                                    c.options.chunkSectionFadeInTime().get());
                                            pose.addProperty("dayTime", c.level.getDayTime());
                                            pose.addProperty("raining", c.level.isRaining());
                                            return pose;
                                        }));
                                observation.addProperty(
                                        "serverTick",
                                        (int) server.computeOnServer(s -> s.getTickCount()));
                                observation.add("requested", capture);
                                checkpoint("capture");
                                CaptureView.Frame frame =
                                        CaptureView.capture(
                                                context,
                                                id,
                                                run.resolve("captures"),
                                                width,
                                                height,
                                                yaw,
                                                pitch);
                                Path png = frame.image();
                                observation.add("renderedCamera", frame.renderedCamera());
                                observation.add("usefulness", frame.usefulness());
                                observation.add("attempts", frame.attempts());
                                var decoded = ImageIO.read(png.toFile());
                                require(
                                        decoded != null
                                                && decoded.getWidth() == width
                                                && decoded.getHeight() == height,
                                        "Invalid capture dimensions: " + id);
                                observation.addProperty("path", relative(png));
                                observation.addProperty("sha256", FoundationFiles.sha256(png));
                                observation.addProperty("width", decoded.getWidth());
                                observation.addProperty("height", decoded.getHeight());
                                observation.addProperty(
                                        "readiness",
                                        "player pose confirmed; official download/render waits; rendered camera explicitly updated and checked; decoded PNG and usefulness assessed");
                                observation.addProperty("status", "complete");
                                observation.addProperty(
                                        "durationMillis",
                                        (System.nanoTime() - captureStart) / 1_000_000);
                                writeRecord(run.resolve("captures/" + id + ".json"), observation);
                                boolean usable =
                                        !"unusable"
                                                .equals(
                                                        frame.usefulness()
                                                                .get("status")
                                                                .getAsString());
                                assertion(
                                        "initial-capture:" + id,
                                        usable,
                                        width
                                                + "x"
                                                + height
                                                + " decoded PNG with matching rendered camera and terrain view",
                                        observation,
                                        relative(png));
                                require(
                                        usable,
                                        "Capture "
                                                + id
                                                + " is unusable: "
                                                + frame.usefulness()
                                                        .get("explanation")
                                                        .getAsString());
                            }
                            if (Boolean.getBoolean("terrarium.visualTest.liveReview")) {
                                server.runOnServer(s ->
                                        require(
                                                s.saveEverything(true, true, true),
                                                "Initial review save failed"));
                                manifest.addProperty(
                                        "initialReviewSaveTick",
                                        (int) server.computeOnServer(s -> s.getTickCount()));
                                manifest.add("data", cache.observe());
                                finishStage(
                                        "passed",
                                        "Fixed captures complete; same client retained for review");
                                writeReport();
                                Files.copy(
                                        run.resolve("report.html"),
                                        run.resolve("report.initial.html"));
                                Files.createDirectory(run.resolve("review-baseline"));
                                checkpoint("live-review");
                                for (String name :
                                        List.of("manifest.json", "results.json", "report.html")) {
                                    Files.copy(
                                            run.resolve(name),
                                            run.resolve("review-baseline").resolve(name));
                                }
                                JsonObject initialArtifacts = new JsonObject();
                                JsonArray immutableArtifacts = new JsonArray();
                                for (var value : RegionArtifacts.inventory(run, manifest)) {
                                    String path = value.getAsJsonObject().get("path").getAsString();
                                    if (path.startsWith("images/")
                                            || path.startsWith("data/")
                                            || path.startsWith("captures/")
                                            || path.startsWith("review-baseline/")
                                            || path.startsWith("configuration/datapack/")
                                            || List.of(
                                                            "scenario.json",
                                                            "report.initial.html",
                                                            "configuration/resolved-earth-preset.json",
                                                            "configuration/source-identity.json")
                                                    .contains(path)) {
                                        immutableArtifacts.add(value);
                                    }
                                }
                                initialArtifacts.addProperty(
                                        "policy",
                                        "Immutable initial observations; final root manifest/results/report and save-validation bookkeeping may advance normally.");
                                initialArtifacts.add("artifacts", immutableArtifacts);
                                writeRecord(
                                        run.resolve("review-baseline/artifacts.json"),
                                        initialArtifacts);
                                liveReview = new LiveReviewSession(run, bounds, manifest, context);
                                liveReview.review(context, server, connection, cache);
                            }
                        }
                    }
                    checkpoint("save");
                    server.runOnServer(
                            s -> require(s.saveEverything(true, true, true), "Server save failed"));
                    manifest.addProperty(
                            "saveCompletedTick",
                            (int) server.computeOnServer(s -> s.getTickCount()));
                    manifest.addProperty("liveSaveCompleted", true);
                } finally {
                    if (!manifest.has("liveSaveCompleted")) {
                        try {
                            server.runOnServer(s ->
                                    require(
                                            s.saveEverything(true, true, true),
                                            "Failure-retention save failed"));
                            manifest.addProperty(
                                    "failureRetentionSaveCompletedTick",
                                    (int) server.computeOnServer(s -> s.getTickCount()));
                        } catch (Throwable saveFailure) {
                            manifest.addProperty(
                                    "failureRetentionSaveFailure", saveFailure.toString());
                        }
                    }
                    try {
                        if (liveReview != null) {
                            liveReview.releaseTickets(server);
                        }
                    } finally {
                        RegionGeneration.release(execution, chunks);
                    }
                }
            }
            manifest.addProperty("serverClosedNormally", true);
            // Dedicated-server close does not reset the world-creation screen.
            // A connected client's close normally does; map-only runs never connect.
            // Use the official context API to satisfy the runner's final UI contract.
            context.setScreen(TitleScreen::new);
            context.waitForScreen(TitleScreen.class);
            manifest.addProperty("clientReturnedToTitleScreen", true);
            if (liveReview != null) {
                liveReview.closed(true);
            }
            JsonObject saved =
                    EarthWorldEvidence.inspectSavedWorld(
                            world, scenario.seedLong(), scenario.resolvedPreset());
            manifest.add("savedWorld", saved);
            updateCoverage(scenario, saved);
            require(
                    saved.get("generate_structures").getAsBoolean() == structures,
                    "Saved structure setting differs");
            JsonArray activePackIds = new JsonArray();
            manifest.getAsJsonObject("world")
                    .getAsJsonArray("loaded_packs")
                    .forEach(p -> activePackIds.add(p.getAsJsonObject().get("id")));
            require(
                    activePackIds.equals(saved.get("enabled_packs")),
                    "Saved enabled pack order differs from active packs");
            assertion(
                    "save",
                    true,
                    "saved seed, complete dimensions and Earth profile",
                    saved,
                    "runtime/earth-world/level.dat");
            JsonObject logEvidence = WorldgenLogEvidence.collect(run);
            JsonArray summaries = logEvidence.getAsJsonArray("summaries");
            manifest.add("worldgenLogEvidence", logEvidence);
            manifest.add("worldgenLogSummary", summaries);
            require(!summaries.isEmpty(), "Missing actual TX-WORLDGEN summary");
            if (terrainAssertionFailed) {
                throw new TerrainAssertionFailure(
                        "Generated-world semantic assertions failed; captures and save retained");
            }
            results.addProperty("status", "passed");
        } catch (Throwable failure) {
            if (liveReview != null) {
                try {
                    liveReview.closed(false);
                } catch (Exception closeFailure) {
                    failure.addSuppressed(closeFailure);
                }
            }
            error = failure;
            results.addProperty(
                    "status",
                    failure instanceof ScenarioDefinition.ConfigurationException c
                                    && c.code().equals("out-of-scope")
                            ? "unsupported"
                            : "failed");
            String category =
                    failure instanceof ScenarioDefinition.ConfigurationException
                            ? "configuration"
                            : failure instanceof TerrainAssertionFailure
                                    ? "terrain"
                                    : phase.equals("capture") ? "capture" : "infrastructure";
            results.addProperty("failureCategory", category);
            JsonObject details = new JsonObject();
            details.addProperty(
                    "stage", failure instanceof TerrainAssertionFailure ? "assertions" : phase);
            results.addProperty(
                    "failedStage",
                    failure instanceof TerrainAssertionFailure ? "assertions" : phase);
            details.addProperty("type", failure.getClass().getName());
            details.addProperty("message", failure.toString());
            var trace = new java.io.StringWriter();
            failure.printStackTrace(new java.io.PrintWriter(trace));
            details.addProperty("stackTrace", trace.toString());
            results.add("failure", details);
            if (!(failure instanceof TerrainAssertionFailure)) {
                assertion(phase, false, "successful " + phase, details, "logs/latest.log");
            }
            finishStage(
                    failure instanceof TerrainAssertionFailure ? "passed" : "failed",
                    failure instanceof TerrainAssertionFailure
                            ? "Safe save and persisted settings verified; terrain assertions failed separately"
                            : failure.toString());
        } finally {
            DiagnosticSourceInventory.closeGeneration();
            try {
                if (cache != null) {
                    JsonObject retainedCache = publishIo(cache::finish);
                    if (manifest.has("initialReviewSaveTick") && manifest.has("data")) {
                        manifest.add("reviewCacheRetention", retainedCache);
                    } else {
                        manifest.add("data", retainedCache);
                    }
                    if (!"passed".equals(results.get("status").getAsString())) {
                        manifest.add(
                                "sourceArchive",
                                SourceArchive.archive(run, manifest.getAsJsonObject("data")));
                    }
                    if (manifest.has("region") && manifest.has("runtime")) {
                        recordComparability();
                    }
                }
                Path renderRecord = run.resolve("configuration/squaremap/render.json");
                if (Files.isRegularFile(renderRecord)) {
                    manifest.add(
                            "squaremap", JsonParser.parseString(Files.readString(renderRecord)));
                }
                JsonObject downloads = new JsonObject();
                downloads.addProperty("measurement", "unavailable");
                downloads.addProperty(
                        "reason",
                        "Production tile cache exposes candidate file bytes/hashes, not exact consumed requests or acquisition durations");
                manifest.add("downloadPerformance", downloads);
                JsonObject optional = new JsonObject();
                optional.addProperty(
                        "images/comparison.png",
                        "Not produced: no approved comparable baseline requested");
                manifest.add("optionalArtifacts", optional);
                if (Files.isDirectory(run.resolve("runtime/logs"))) {
                    Files.createDirectories(run.resolve("logs"));
                    try (var paths = Files.list(run.resolve("runtime/logs"))) {
                        for (Path log : paths.filter(Files::isRegularFile).toList()) {
                            Files.copy(
                                    log,
                                    run.resolve("logs").resolve(log.getFileName()),
                                    StandardCopyOption.REPLACE_EXISTING);
                        }
                    }
                }
                finishStage(
                        error == null ? "passed" : "failed",
                        error == null ? "Stage completed" : error.toString());
                results.add("missingArtifacts", RegionBundle.missingArtifacts(run, manifest));
                if (!results.getAsJsonArray("missingArtifacts").isEmpty()
                        && "passed".equals(results.get("status").getAsString())) {
                    results.addProperty("status", "incomplete");
                    results.addProperty("failureCategory", "infrastructure");
                    error = new IllegalStateException("Required artifacts are missing");
                }
                checkpoint("report");
                writeReport();
                finishStage("passed", "Offline report written");
                RegionBundle.completeStages(
                        stages, manifest.has("expectedStartupFailure"), manifest);
                manifest.addProperty("finishedAt", Instant.now().toString());
                manifest.addProperty(
                        "durationMillis",
                        java.time.Duration.between(start, Instant.now()).toMillis());
                manifest.add("status", results.get("status"));
                if (results.has("failureCategory")) {
                    manifest.add("failureCategory", results.get("failureCategory"));
                }
                results.add("finishedAt", manifest.get("finishedAt"));
                if (world != null) {
                    manifest.addProperty(
                            "levelDatPresent", Files.isRegularFile(world.resolve("level.dat")));
                }
                JsonArray inventory = RegionArtifacts.inventory(run, manifest);
                for (var value : inventory) {
                    JsonObject artifact = value.getAsJsonObject();
                    if (artifact.get("required").getAsBoolean()
                            && !artifact.get("complete").getAsBoolean()) {
                        JsonObject missing = new JsonObject();
                        missing.add("path", artifact.get("path"));
                        missing.add("stage", artifact.get("owningStage"));
                        missing.add("reason", artifact.get("completeness"));
                        results.getAsJsonArray("missingArtifacts").add(missing);
                        if ("passed".equals(results.get("status").getAsString())) {
                            results.addProperty("status", "incomplete");
                            results.addProperty("failureCategory", "infrastructure");
                            error = new IllegalStateException("A required artifact is incomplete");
                        }
                    }
                }
                manifest.add("status", results.get("status"));
                manifest.add("artifacts", inventory);
                writeReport();
                manifest.add("artifacts", RegionArtifacts.inventory(run, manifest));
                checkpoint(phase);
            } catch (Throwable finalization) {
                if (error != null) {
                    error.addSuppressed(finalization);
                } else {
                    error = finalization;
                }
                results.addProperty("status", "failed");
                results.addProperty("failureCategory", "infrastructure");
                results.addProperty("finalizationFailure", finalization.toString());
                try {
                    writeRecord(run.resolve("results.json"), results);
                } catch (Exception ignored) {
                }
                // Also overrides the expected-configuration branch's pending return.
                throw new AssertionError(
                        "Region evidence finalization failed: " + run, finalization);
            }
        }
        if (error != null) {
            throw new AssertionError(
                    "Region review failed at " + phase + "; evidence: " + run, error);
        }
    }

    private void loadPlayerPacks(ScenarioDefinition scenario, WorldCreationUiState creator) {
        var packs = scenario.stagedPacks(run);
        if (packs.isEmpty()) {
            return;
        }
        Minecraft client = Minecraft.getInstance();
        require(client.screen instanceof CreateWorldScreen, "World creation screen missing");
        CreateWorldScreen screen = (CreateWorldScreen) client.screen;
        var access = (WorldCreationScreenAccess) screen;
        var selection =
                access.terrarium$getPackSelection(creator.getSettings().dataConfiguration());
        require(selection != null, "Cannot create temporary player datapack directory");
        try {
            for (var pack : packs) {
                copyPack(pack.path(), selection.getFirst().resolve(pack.path().getFileName()));
            }
        } catch (Exception failure) {
            throw new IllegalStateException("Cannot stage player datapacks", failure);
        }
        var repository = selection.getSecond();
        repository.reload();
        List<String> enabled =
                new ArrayList<>(creator.getSettings().dataConfiguration().dataPacks().getEnabled());
        for (var pack : packs) {
            require(
                    repository.getAvailableIds().contains(pack.enabledId()),
                    "Player datapack not recognized: " + pack.enabledId());
            enabled.add(pack.enabledId());
        }
        repository.setSelected(enabled);
        var configuration =
                new WorldDataConfiguration(
                        new DataPackConfig(
                                new ArrayList<>(repository.getSelectedIds()),
                                repository.getAvailableIds().stream()
                                        .filter(id -> !repository.getSelectedIds().contains(id))
                                        .toList()),
                        creator.getSettings().dataConfiguration().enabledFeatures());
        access.terrarium$applyPacks(
                repository,
                configuration,
                ignored -> {
                    throw new IllegalStateException("Datapack validation failed");
                });
        long deadline = System.nanoTime() + java.time.Duration.ofMinutes(2).toNanos();
        // The vanilla reload completes on the client executor. Pump that executor rather than
        // joining
        // its future.
        client.managedBlock(() ->
                client.screen == screen
                        || client.screen instanceof ConfirmScreen
                        || System.nanoTime() >= deadline);
        require(client.screen == screen, "Player datapack registry reload failed or timed out");
        require(
                creator.getSettings()
                        .dataConfiguration()
                        .dataPacks()
                        .getEnabled()
                        .containsAll(enabled),
                "World creation omitted selected packs");
    }

    private static void copyPack(Path from, Path to) throws Exception {
        if (Files.isDirectory(from)) {
            try (var paths = Files.walk(from)) {
                for (Path path : paths.toList()) {
                    Path target = to.resolve(from.relativize(path));
                    if (Files.isDirectory(path)) {
                        Files.createDirectories(target);
                    } else {
                        Files.copy(path, target);
                    }
                }
            }
        } else {
            Files.copy(from, to);
        }
    }

    private void verifyPackOrder(JsonObject actual, ScenarioDefinition scenario) {
        List<String> ids = new ArrayList<>();
        actual.getAsJsonArray("loaded_packs")
                .forEach(p -> ids.add(p.getAsJsonObject().get("id").getAsString()));
        List<String> supplied =
                scenario.stagedPacks(run).stream()
                        .map(ScenarioDefinition.StagedPack::enabledId)
                        .toList();
        require(
                ids.stream().filter(id -> id.startsWith("file/")).toList().equals(supplied),
                "Actual enabled player pack order differs: " + ids);
        require(ids.contains("vanilla"), "Vanilla built-in pack missing");
        try {
            manifest.add(
                    "configurationSource",
                    JsonParser.parseString(
                            Files.readString(run.resolve("configuration/source-identity.json"))));
        } catch (Exception failure) {
            throw new IllegalStateException("Missing configuration source identity", failure);
        }
    }

    private static void configurePresentation(ClientGameTestContext context) {
        context.runOnClient(c -> {
            c.options.renderDistance().set(4);
            c.options.simulationDistance().set(5);
            c.options.fov().set(70);
            c.options.gamma().set(.5);
            c.options.bobView().set(false);
            c.options.hideGui = true;
            c.options.setCameraType(CameraType.FIRST_PERSON);
        });
    }

    private static int deadline(ScenarioDefinition scenario, String name, int fallback) {
        JsonObject request = scenario.request();
        return request.has("deadlines") && request.getAsJsonObject("deadlines").has(name)
                ? request.getAsJsonObject("deadlines").get(name).getAsInt()
                : fallback;
    }

    private void recordComparability() throws Exception {
        JsonObject identity = new JsonObject();
        for (String key :
                List.of(
                        "requestedSeed",
                        "resolvedPresetSha256",
                        "serverProperties",
                        "mappingRecoveryAssets")) {
            identity.add(key, manifest.get(key));
        }
        // Hash runtime bytes without machine-specific origin paths.
        JsonArray mods = new JsonArray();
        manifest.getAsJsonObject("runtime")
                .getAsJsonArray("contentFingerprints")
                .forEach(value -> {
                    JsonObject original = value.getAsJsonObject(), mod = new JsonObject();
                    mod.add("id", original.get("canonical_id"));
                    mod.add("version", original.get("version"));
                    JsonArray hashes = new JsonArray();
                    if (original.has("code_resources_sha256")) {
                        hashes.add(original.get("code_resources_sha256"));
                    } else {
                        original.getAsJsonArray("runtime_roots")
                                .forEach(root -> hashes.add(root.getAsJsonObject().get("sha256")));
                    }
                    mod.add("hashes", hashes);
                    mods.add(mod);
                });
        identity.add("runtime", mods);
        identity.add("javaVersion", manifest.getAsJsonObject("runtime").get("java_version"));
        identity.add("javaVendor", manifest.getAsJsonObject("runtime").get("java_vendor"));
        identity.add("interior", manifest.getAsJsonObject("region").get("interior"));
        identity.add("halo", manifest.getAsJsonObject("region").get("halo"));
        JsonArray packs = new JsonArray();
        manifest.getAsJsonObject("configurationSource")
                .getAsJsonArray("packs")
                .forEach(value -> {
                    JsonObject original = value.getAsJsonObject(), pack = new JsonObject();
                    pack.add("enabledId", original.get("enabled_id"));
                    pack.add("sha256", original.get("sha256"));
                    packs.add(pack);
                });
        identity.add("enabledPlayerPacks", packs);
        identity.add("dimensionMinY", manifest.getAsJsonObject("world").get("dimension_min_y"));
        identity.add("dimensionHeight", manifest.getAsJsonObject("world").get("dimension_height"));
        JsonArray dataHashes = new JsonArray();
        manifest.getAsJsonObject("data")
                .getAsJsonArray("after")
                .forEach(value -> {
                    JsonObject original = value.getAsJsonObject(), item = new JsonObject();
                    item.add("path", original.get("path"));
                    item.add("sha256", original.get("sha256"));
                    dataHashes.add(item);
                });
        identity.add("conservativeCacheSnapshot", dataHashes);
        if (manifest.has("diagnostics")) {
            JsonObject diagnostics = manifest.getAsJsonObject("diagnostics"),
                    extractor = new JsonObject();
            for (String key : List.of("extractionPolicyVersion", "paletteVersion", "policies")) {
                extractor.add(key, diagnostics.get(key));
            }
            identity.add("extractor", extractor);
        }
        if (manifest.has("squaremap")) {
            identity.add(
                    "renderer", manifest.getAsJsonObject("squaremap").get("effectiveSettings"));
            identity.add("renderBounds", manifest.getAsJsonObject("squaremap").get("renderBounds"));
        }
        if (manifest.has("rendererCalibration")) {
            JsonObject source = manifest.getAsJsonObject("rendererCalibration"),
                    calibration = new JsonObject();
            for (String key : List.of("policyVersion", "bounds", "voxelY", "swatches")) {
                calibration.add(key, source.get(key));
            }
            identity.add("rendererCalibration", calibration);
        }
        JsonArray capturePolicies = new JsonArray();
        if (manifest.has("captures")) {
            for (var value : manifest.getAsJsonArray("captures")) {
                JsonObject capture = value.getAsJsonObject(), policy = new JsonObject();
                policy.add("requested", capture.get("requested"));
                if (capture.has("pose")) {
                    JsonObject options = new JsonObject();
                    for (String key :
                            List.of(
                                    "renderDistance",
                                    "simulationDistance",
                                    "fov",
                                    "gamma",
                                    "bobView",
                                    "hideGui",
                                    "camera",
                                    "chunkSectionFadeInTime")) {
                        options.add(key, capture.getAsJsonObject("pose").get(key));
                    }
                    policy.add("visualOptions", options);
                }
                capturePolicies.add(policy);
            }
        }
        identity.add("capturePolicies", capturePolicies);
        manifest.add("comparabilityIdentity", identity);
        JsonArray matches = new JsonArray();
        try (var paths = Files.list(run.getParent())) {
            for (Path earlier : paths.filter(Files::isDirectory).toList()) {
                if (earlier.equals(run) || !Files.isRegularFile(earlier.resolve("manifest.json"))) {
                    continue;
                }
                try {
                    JsonObject prior =
                            JsonParser.parseString(
                                            Files.readString(earlier.resolve("manifest.json")))
                                    .getAsJsonObject();
                    if ("passed".equals(prior.get("status").getAsString())
                            && identity.equals(prior.get("comparabilityIdentity"))) {
                        matches.add(earlier.getFileName().toString());
                    }
                } catch (RuntimeException invalidPrior) {
                    /* Earlier partial runs remain retained. */
                }
            }
        }
        JsonObject comparison = new JsonObject();
        comparison.add("matchingPriorRuns", matches);
        comparison.addProperty(
                "basis",
                "same seed/preset/structure setting/region/runtime/resource bytes and conservative cache-file snapshot; exact consumed tiles and order independence are not proven");
        JsonObject baseline = new JsonObject();
        baseline.addProperty("status", "not_requested");
        comparison.add("baselineComparison", baseline);
        manifest.add("comparability", comparison);
    }

    @FunctionalInterface
    private interface Publication<T> {
        T run() throws Exception;
    }

    /**
     * Atomic replacement can briefly retry a Windows reader lock; official waits keep game phases
     * advancing.
     */
    private <T> T publishIo(Publication<T> action) throws Exception {
        var worker =
                CompletableFuture.supplyAsync(() -> {
                    try {
                        return action.run();
                    } catch (Exception failure) {
                        throw new java.util.concurrent.CompletionException(failure);
                    }
                });
        fileContext.waitFor(client -> worker.isDone(), 6000);
        try {
            return worker.join();
        } catch (java.util.concurrent.CompletionException wrapped) {
            Throwable cause = wrapped.getCause();
            if (cause instanceof Exception failure) {
                throw failure;
            }
            if (cause instanceof Error fatal) {
                throw fatal;
            }
            throw new IllegalStateException("Unexpected evidence publication failure", cause);
        }
    }

    private void writeRecord(Path path, JsonObject value) throws Exception {
        JsonObject snapshot = value.deepCopy();
        publishIo(() -> {
            FoundationFiles.writeRecord(path, snapshot);
            return null;
        });
    }

    private void writeReport() throws Exception {
        JsonObject manifestSnapshot = manifest.deepCopy(), resultsSnapshot = results.deepCopy();
        publishIo(() -> {
            RegionReport.write(run, manifestSnapshot, resultsSnapshot);
            return null;
        });
    }

    private void checkpoint(String stage) throws Exception {
        if (!stage.equals(phase) || activeStage == null) {
            finishStage("passed", "Stage completed");
            activeStage = new JsonObject();
            activeStage.addProperty("id", stage);
            activeStage.addProperty("status", "running");
            activeStage.addProperty("startedAt", Instant.now().toString());
            stages.add(activeStage);
        }
        phase = stage;
        results.addProperty("phase", phase);
        writeRecord(run.resolve("manifest.json"), manifest);
        writeRecord(run.resolve("results.json"), results);
    }

    private void finishStage(String status, String evidence) {
        if (activeStage != null && "running".equals(activeStage.get("status").getAsString())) {
            activeStage.addProperty("status", status);
            activeStage.addProperty("finishedAt", Instant.now().toString());
            activeStage.addProperty("completionEvidence", evidence);
        }
    }

    private static final class TerrainAssertionFailure extends RuntimeException {
        TerrainAssertionFailure(String message) {
            super(message);
        }
    }

    private void updateCoverage(ScenarioDefinition scenario, JsonObject saved) throws Exception {
        Path ledgerPath = run.resolve("configuration/player-option-coverage.json");
        JsonObject ledger = JsonParser.parseString(Files.readString(ledgerPath)).getAsJsonObject();
        JsonObject requested = ScenarioDefinition.profile(scenario.resolvedPreset());
        JsonObject active = manifest.getAsJsonObject("world").getAsJsonObject("profile_options");
        JsonObject stored = saved.getAsJsonObject("profile_options");
        for (JsonElement value : ledger.getAsJsonArray("entries")) {
            JsonObject entry = value.getAsJsonObject();
            String field = entry.get("field").getAsString();
            JsonElement activeValue = field(active, field),
                    savedValue = field(stored, field),
                    requestedValue = field(requested, field);
            entry.addProperty("requestedPresent", requestedValue != null);
            if (requestedValue != null) {
                entry.add("requested", requestedValue);
            }
            entry.add("active", activeValue);
            entry.add("saved", savedValue);
            require(
                    activeValue != null && activeValue.equals(savedValue),
                    "Active/saved option mismatch: " + field);
            entry.addProperty("setupStatus", "verified-active-and-saved");
            entry.addProperty(
                    "evidence",
                    "manifest.json#world and #savedWorld; complete profile verified with Minecraft codec");
        }
        ledger.add("scenarioId", manifest.get("scenarioId"));
        writeRecord(ledgerPath, ledger);
    }

    private static JsonElement field(JsonObject object, String path) {
        JsonElement current = object;
        for (String part : path.split("\\.")) {
            if (current == null || !current.isJsonObject()) {
                return null;
            }
            current = current.getAsJsonObject().get(part);
        }
        return current;
    }

    private void assertion(
            String name, boolean passed, Object expected, Object observed, String evidence) {
        var gson = new com.google.gson.Gson();
        JsonObject item = new JsonObject();
        item.addProperty("id", name);
        item.addProperty("status", passed ? "passed" : "failed");
        item.add("expected", gson.toJsonTree(expected));
        item.add("observed", gson.toJsonTree(observed));
        item.addProperty("evidence", evidence);
        assertions.add(item);
        item.addProperty("result", passed ? "passed" : "failed");
        item.addProperty("tolerance", "exact semantic condition");
    }

    private String relative(Path file) {
        return run.relativize(file).toString().replace('\\', '/');
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalStateException(message);
        }
    }
}
