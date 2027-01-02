package com.github.intplex.visualtest;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.mojang.serialization.JsonOps;

import dev.architectury.event.events.common.LifecycleEvent;
import dev.architectury.event.events.common.TickEvent;

import net.fabricmc.api.DedicatedServerModInitializer;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.server.MinecraftServer;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.GameRules;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * A disposable dedicated-server observer. It never initializes a client or reopens an existing
 * save.
 */
public final class HeadlessVisualTest implements DedicatedServerModInitializer {
    private final Path run = Path.of(System.getProperty("terrarium.visualTest.runDir"));
    private final Path project = Path.of(System.getProperty("terrarium.visualTest.projectDir"));
    private final boolean mapOnly = Boolean.getBoolean("terrarium.visualTest.mapOnly");
    private final JsonObject manifest = new JsonObject();
    private final JsonObject results = new JsonObject();
    private final JsonArray assertions = new JsonArray();
    private final JsonArray stages = new JsonArray();
    private final AtomicInteger tick = new AtomicInteger();
    private final Instant started = Instant.now();
    private JsonObject activeStage;
    private String phase = "setup";
    private ScenarioDefinition scenario;
    private RegionCacheFiles.Session cache;
    private Path world;
    private RegionBounds bounds;
    private RegionBounds renderBounds;
    private List<ChunkPos> chunks = List.of();
    private List<VisualTestObservers.Observer> observers = List.of();
    private VerificationSession verification;
    private final TickEvent.Server verificationTick =
            server -> {
                if (verification != null) {
                    verification.afterTick(server, bounds, chunks);
                }
            };
    private com.github.intplex.earth.terrain.SourceInputInventory verificationSources;
    private volatile boolean stopping;
    private volatile boolean observationsComplete;
    private volatile boolean stopped;
    private volatile boolean serverClosing;
    private volatile Thread coordinator;
    private Throwable error;

    @Override
    public void onInitializeServer() {
        initializeRecords();
        try {
            verificationSources = VerificationSession.startSources();
            checkpoint("setup");
            require(
                    "server".equals(System.getProperty("terrarium.visualTest.backend")),
                    "Headless entry point requires the server backend");
            require(
                    !Boolean.getBoolean("terrarium.visualTest.screenshots")
                            && !Boolean.getBoolean("terrarium.visualTest.liveReview"),
                    "Server backend does not support screenshots or live review");
            Path input = Path.of(System.getProperty("terrarium.visualTest.scenario"));
            JsonObject raw = JsonParser.parseString(Files.readString(input)).getAsJsonObject();
            if (raw.has("id")) {
                manifest.add("scenarioId", raw.get("id"));
                results.add("scenarioId", raw.get("id"));
            }
            if (raw.has("seed")) {
                manifest.add("requestedSeed", raw.get("seed"));
            }
            JsonObject expectedFailure = ScenarioDefinition.readExpectedFailure(input);
            try {
                scenario = ScenarioDefinition.load(input, project);
            } catch (ScenarioDefinition.ConfigurationException failure) {
                if (!ScenarioDefinition.matchesExpectedFailure(expectedFailure, failure)) {
                    throw failure;
                }
                assertion(
                        "expected-configuration-failure",
                        true,
                        expectedFailure,
                        failure.code() + ": " + failure.getMessage(),
                        "scenario.json");
                manifest.addProperty("expectedStartupFailure", true);
                results.addProperty("expectedStartupFailure", true);
                results.addProperty("status", "passed");
                finishEvidence();
                // Returning here would start vanilla's default world after an explicitly requested
                // rejection.
                System.exit(0);
                return;
            }
            require(expectedFailure == null, "Expected configuration failure did not occur");
            scenario.stage(run);
            stageScenarioMetadata();
            world =
                    FoundationFiles.freshWorld(
                            project, run, FabricLoader.getInstance().getGameDir());
            cache =
                    RegionCacheFiles.restore(
                            project,
                            run,
                            ScenarioDefinition.profile(scenario.resolvedPreset()),
                            !mapOnly);
            stageWorld();
            int zoom =
                    com.github.intplex.earth.terrain.EarthGenerationProfile.CODEC
                            .codec()
                            .parse(
                                    JsonOps.INSTANCE,
                                    ScenarioDefinition.profile(scenario.resolvedPreset()))
                            .getOrThrow()
                            .zoom();
            bounds = RegionBounds.resolve(scenario.region(), zoom);
            boolean calibrate =
                    scenario.request().has("rendererCalibration")
                            && scenario.request().get("rendererCalibration").getAsBoolean();
            renderBounds = calibrate ? RendererCalibration.renderBounds(bounds) : bounds;
            SquaremapCollector.configure(renderBounds, run);
            verification =
                    VerificationSession.load(
                            run,
                            bounds,
                            scenario.request(),
                            scenario.resolvedPreset(),
                            verificationSources);
            // Verification installs only explicitly selected probes. Legacy extension discovery
            // belongs
            // to run/survey.
            observers = verification == null ? VisualTestObservers.discover() : List.of();
            for (var observer : observers) {
                observer.beforeWorldLoad(run, scenario.request(), scenario.resolvedPreset());
            }
            assertion(
                    "setup",
                    true,
                    "validated scenario and pre-world staging",
                    "validated",
                    "scenario.json");
            checkpoint("profile");
            LifecycleEvent.SERVER_STARTED.register(this::start);
            TickEvent.SERVER_POST.register(server -> {
                tick.set(server.getTickCount());
            });
            if (verification != null) {
                TickEvent.SERVER_POST.register(verificationTick);
            }
            LifecycleEvent.SERVER_STOPPING.register(this::serverStopping);
            LifecycleEvent.SERVER_STOPPED.register(this::stopped);
        } catch (Throwable failure) {
            fail(failure);
            try {
                finishEvidence();
            } catch (Throwable publication) {
                failure.addSuppressed(publication);
            }
            // Vanilla catches initialization exceptions and can return with status zero.
            // Squaremap may already own non-daemon workers before a server exists,
            // so no SERVER_STOPPED callback can close them on this path.
            System.err.println("Headless visual-test setup failed; retained evidence: " + run);
            failure.printStackTrace(System.err);
            System.exit(1);
            throw new IllegalStateException("Headless visual-test setup failed", failure);
        }
    }

    private void initializeRecords() {
        manifest.addProperty("schemaVersion", 1);
        manifest.addProperty("runId", System.getProperty("terrarium.visualTest.runId"));
        manifest.addProperty(
                "requestedBackend",
                System.getProperty("terrarium.visualTest.requestedBackend", "server"));
        manifest.addProperty("resolvedBackend", "server");
        manifest.addProperty("startedAt", started.toString());
        manifest.addProperty("runtimePath", "runtime");
        manifest.addProperty("worldPath", "runtime/earth-world");
        manifest.addProperty("status", "incomplete");
        manifest.addProperty("evidenceMode", mapOnly ? "maps" : "diagnostics");
        manifest.addProperty("initialCapturesRequested", false);
        manifest.add("captures", new JsonArray());
        results.addProperty("schemaVersion", 1);
        for (String key : List.of("runId", "requestedBackend", "resolvedBackend")) {
            results.add(key, manifest.get(key));
        }
        results.addProperty("status", "incomplete");
        results.add("assertions", assertions);
        results.add("stages", stages);
        JsonObject baseline = new JsonObject();
        baseline.addProperty("status", "not_requested");
        results.add("baselineComparison", baseline);
        JsonObject comparison = new JsonObject();
        comparison.addProperty("status", "not-requested");
        comparison.addProperty(
                "reason",
                "No approved baseline requested; semantic assertions remain independent.");
        results.add("comparison", comparison);
    }

    private void stageScenarioMetadata() throws Exception {
        manifest.addProperty("scenarioId", scenario.id());
        results.addProperty("scenarioId", scenario.id());
        manifest.addProperty("requestedSeed", scenario.seed());
        manifest.addProperty(
                "scenarioSha256", FoundationFiles.sha256(run.resolve("scenario.json")));
        manifest.addProperty("resolvedPresetPath", "configuration/resolved-earth-preset.json");
        manifest.addProperty(
                "resolvedPresetSha256",
                FoundationFiles.sha256(run.resolve("configuration/resolved-earth-preset.json")));
        manifest.add("settings", scenario.request().get("settings"));
        manifest.add("serverProperties", scenario.serverProperties());
        manifest.add(
                "configurationSource",
                JsonParser.parseString(
                        Files.readString(run.resolve("configuration/source-identity.json"))));
        JsonObject launch =
                JsonParser.parseString(Files.readString(run.resolve("launch.json")))
                        .getAsJsonObject();
        require(
                manifest.get("runId").equals(launch.get("run_id")),
                "Launch identity differs from observer");
        require(
                manifest.get("resolvedBackend").equals(launch.get("resolvedBackend"))
                        && manifest.get("requestedBackend").equals(launch.get("requestedBackend")),
                "Launch backend differs from observer");
        manifest.add("code", launch.get("code"));
        JsonObject runtime = RuntimeInventory.inspect("server");
        runtime.add("contentFingerprints", RegionArtifacts.runtimeHashes());
        manifest.add("runtime", runtime);
        manifest.add("mappingRecoveryAssets", RegionArtifacts.resourceFingerprints());
        require(
                runtime.get("core_only").getAsBoolean(),
                "Unexpected addon or client API in server scenario runtime");
        for (String[] pinned :
                new String[][] {
                    {"minecraft", "1.21.1"},
                    {"fabricloader", "0.18.5"},
                    {"fabric-api", "0.116.9+1.21.1"},
                    {"architectury", "13.0.8"}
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
        for (String name : List.of("scenario-catalogue.json", "player-option-coverage.json")) {
            Files.copy(
                    project.resolve("fabric/src/gametest/resources/" + name),
                    run.resolve("configuration/" + name));
        }
    }

    private void stageWorld() throws Exception {
        Path packs = FoundationFiles.prepareFreshWorldDatapacks(run, world);
        JsonArray installed = new JsonArray();
        for (var pack : scenario.stagedPacks(run)) {
            Path target = packs.resolve(pack.path().getFileName());
            copyPack(pack.path(), target);
            String hash =
                    Files.isDirectory(target)
                            ? ScenarioDefinition.hashTree(target)
                            : FoundationFiles.sha256(target);
            String original =
                    Files.isDirectory(pack.path())
                            ? ScenarioDefinition.hashTree(pack.path())
                            : FoundationFiles.sha256(pack.path());
            require(original.equals(hash), "Installed player pack bytes differ: " + pack.id());
            JsonObject record = new JsonObject();
            record.addProperty("id", pack.id());
            record.addProperty("path", relative(target));
            record.addProperty("sha256", hash);
            installed.add(record);
        }
        manifest.add("installedWorldPacks", installed);
        Path propertiesFile = run.resolve("runtime/server.properties");
        require(!Files.exists(propertiesFile), "Refusing to replace existing server.properties");
        try (var output =
                Files.newOutputStream(
                        propertiesFile, java.nio.file.StandardOpenOption.CREATE_NEW)) {
            serverProperties(scenario, manifest.getAsJsonObject("runtime").getAsJsonArray("mods"))
                    .store(
                            output,
                            "Fresh owned visual-test server; existing EULA copied by launcher");
        }
    }

    private void start(MinecraftServer server) {
        tick.set(server.getTickCount());
        coordinator = new Thread(() -> observe(server), "visual-test-server-coordinator");
        coordinator.setDaemon(true);
        coordinator.start();
    }

    private void observe(MinecraftServer server) {
        var execution =
                new DedicatedServerExecution(
                        server,
                        tick,
                        Duration.ofMinutes(14)
                                .plusMillis(
                                        verification == null
                                                ? 0
                                                : verification.extraTicks() * 50L));
        try {
            JsonObject actual =
                    execution.compute(s ->
                            EarthWorldEvidence.inspect(
                                    s,
                                    scenario.seedLong(),
                                    scenario.resolvedPreset(),
                                    scenario.bundled() && scenario.stagedPacks(run).isEmpty()));
            manifest.add("world", actual);
            require(
                    actual.get("generate_structures").getAsBoolean() == structures(),
                    "Active structure setting differs");
            List<String> activePacks = new ArrayList<>();
            actual.getAsJsonArray("loaded_packs")
                    .forEach(p -> activePacks.add(p.getAsJsonObject().get("id").getAsString()));
            require(
                    activePacks.contains("vanilla")
                            && activePacks.stream()
                                    .filter(id -> id.startsWith("file/"))
                                    .toList()
                                    .equals(
                                            scenario.stagedPacks(run).stream()
                                                    .map(ScenarioDefinition.StagedPack::enabledId)
                                                    .toList()),
                    "Actual enabled player pack order differs: " + activePacks);
            assertion(
                    "active-earth-profile",
                    true,
                    "requested profile, seed, packs, vanilla biome resolution",
                    actual,
                    "manifest.json#world");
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
            chunks =
                    bounds.requestedChunks(order).stream()
                            .map(p -> new ChunkPos(p.x(), p.z()))
                            .toList();
            checkpoint("generation");
            RegionGeneration.generate(
                    execution, chunks, concurrency, deadline("generationTicks", 20 * 600), region);
            assertion(
                    "all-requested-chunks-full",
                    true,
                    bounds.requestedChunkCount(),
                    region.getAsJsonObject("completion").get("completed_chunk_count"),
                    "manifest.json#region");
            if (verification != null) {
                checkpoint("verification");
                verification.retainTimedTickets(execution, chunks);
                verification.arm();
                JsonObject observed;
                try {
                    observed = verification.finish(execution);
                } finally {
                    TickEvent.SERVER_POST.unregister(verificationTick);
                    if (!serverClosing) {
                        verification.releaseTimedTickets(execution);
                    }
                }
                JsonObject receipt = new JsonObject();
                receipt.addProperty("path", "verification-observations.json");
                receipt.addProperty(
                        "sha256",
                        FoundationFiles.sha256(run.resolve("verification-observations.json")));
                receipt.add("phase", observed.get("phase"));
                receipt.add("tick", observed.get("tick"));
                receipt.add("gameTime", observed.get("gameTime"));
                receipt.add("status", observed.get("status"));
                manifest.add("verification", receipt);
                assertion(
                        "verification-observers",
                        true,
                        "requested post-FULL observations",
                        observed.get("probes"),
                        "verification-observations.json");
            }
            JsonArray observations = new JsonArray();
            manifest.add("observations", observations);
            for (var observer : observers) {
                observations.add(
                        execution.<JsonObject>compute(s -> {
                            try {
                                JsonObject item = new JsonObject();
                                item.addProperty("observer", observer.getClass().getName());
                                item.addProperty("startedTick", s.getTickCount());
                                item.add("evidence", observer.afterFull(s, run, region.deepCopy()));
                                item.addProperty("completedTick", s.getTickCount());
                                return item;
                            } catch (Exception failure) {
                                throw new IllegalStateException(
                                        "Post-FULL observer failed", failure);
                            }
                        }));
            }
            JsonObject stabilization = new JsonObject();
            stabilization.addProperty("policyVersion", "observed-live-v1");
            stabilization.addProperty(
                    "policy",
                    "Noon and clear weather fixed; fluid/random/entity ticks continue. Map and extraction are sequential observations with recorded ticks.");
            stabilization.addProperty("generationSettingsChanged", false);
            execution.run(s -> {
                s.overworld().setDayTime(6000);
                s.overworld().setWeatherParameters(0, 6000, false, false);
                s.overworld().getGameRules().getRule(GameRules.RULE_DAYLIGHT).set(false, s);
                s.overworld().getGameRules().getRule(GameRules.RULE_WEATHER_CYCLE).set(false, s);
            });
            stabilization.addProperty(
                    "startedTick", execution.compute(MinecraftServer::getTickCount));
            manifest.add("stabilization", stabilization);
            checkpoint("squaremap");
            JsonObject calibration =
                    renderBounds != bounds
                            ? execution.compute(
                                    s -> RendererCalibration.place(s.overworld(), bounds))
                            : null;
            if (calibration != null) {
                manifest.add("rendererCalibration", calibration);
            }
            manifest.add(
                    "squaremap",
                    SquaremapCollector.collect(
                            execution, bounds, renderBounds, run, deadline("mapTicks", 20 * 600)));
            if (calibration != null) {
                manifest.add(
                        "rendererCalibration",
                        RendererCalibration.collect(
                                run, bounds, calibration, manifest.getAsJsonObject("squaremap")));
            }
            assertion(
                    "squaremap-coverage",
                    true,
                    "complete opaque one-pixel-per-column live map",
                    manifest.get("squaremap"),
                    "images/surface.png");
            extract(execution);
            checkpoint("capture");
            finishStage("not-requested", "No Minecraft screenshots requested");
            checkpoint("save");
            execution.run(s -> require(s.saveEverything(true, true, true), "Server save failed"));
            manifest.addProperty(
                    "saveCompletedTick", execution.compute(MinecraftServer::getTickCount));
            manifest.addProperty("liveSaveCompleted", true);
            observationsComplete = true;
        } catch (Throwable failure) {
            fail(failure);
        } finally {
            TickEvent.SERVER_POST.unregister(verificationTick);
            if (verification != null) {
                verification.cancel(
                        new IllegalStateException(
                                "Verification coordinator ended before fluid interval completed"));
            }
            // Cleanup has its own short budget, so an expired observation budget still releases
            // tickets.
            var cleanup = new DedicatedServerExecution(server, tick, Duration.ofSeconds(30));
            try {
                if (!serverClosing && !manifest.has("liveSaveCompleted")) {
                    cleanup.run(s ->
                            require(
                                    s.saveEverything(true, true, true),
                                    "Failure-retention save failed"));
                    manifest.addProperty(
                            "failureRetentionSaveCompletedTick",
                            cleanup.compute(MinecraftServer::getTickCount));
                }
            } catch (Throwable saveFailure) {
                manifest.addProperty("failureRetentionSaveFailure", saveFailure.toString());
            }
            try {
                if (!serverClosing) {
                    if (verification != null) {
                        verification.releaseTimedTickets(
                                new DedicatedServerExecution(server, tick, Duration.ofSeconds(5)));
                    }
                    RegionGeneration.release(
                            new DedicatedServerExecution(server, tick, Duration.ofSeconds(5)),
                            chunks);
                }
                manifest.addProperty("ticketsReleased", true);
            } catch (Throwable releaseFailure) {
                fail(releaseFailure);
            }
            try {
                checkpoint(phase);
            } catch (Throwable publication) {
                fail(publication);
            }
            if (!serverClosing) {
                stopping = true;
                JsonObject shutdown = identityRecord();
                shutdown.addProperty("status", "requested");
                shutdown.addProperty("requestedAt", Instant.now().toString());
                shutdown.addProperty("requestedTick", tick.get());
                try {
                    FoundationFiles.writeRecord(run.resolve("shutdown.json"), shutdown);
                } catch (Throwable publication) {
                    fail(publication);
                }
                // halt(false) does not wait and is safe even if the executor has stopped accepting
                // work.
                server.halt(false);
                Thread shutdownDeadline =
                        new Thread(
                                () -> {
                                    try {
                                        Thread.sleep(30_000);
                                    } catch (InterruptedException interrupted) {
                                        Thread.currentThread().interrupt();
                                        return;
                                    }
                                    if (!stopped) {
                                        System.err.println(
                                                "Headless visual-test server failed to finish shutdown; evidence retained: "
                                                        + run);
                                        Runtime.getRuntime().halt(2);
                                    }
                                },
                                "visual-test-shutdown-deadline");
                shutdownDeadline.setDaemon(true);
                shutdownDeadline.start();
            }
        }
    }

    private void extract(DedicatedServerExecution execution) throws Exception {
        checkpoint("extraction");
        if (mapOnly) {
            finishStage(
                    "not-requested",
                    "Map-only mode retains rendered surface evidence; detailed block extraction was not requested");
            checkpoint("assertions");
            finishStage(
                    "not-requested",
                    "Map-only mode has no declared semantic terrain expectations; generation and save checks remain required");
            return;
        }
        long extractionStart = System.nanoTime();
        var snapshot = execution.compute(s -> WorldDiagnostics.snapshot(s.overworld(), bounds));
        var encoding =
                CompletableFuture.supplyAsync(() -> {
                    try {
                        return WorldDiagnostics.write(snapshot, run);
                    } catch (Exception failure) {
                        throw new java.util.concurrent.CompletionException(failure);
                    }
                });
        execution.await(encoding::isDone, deadline("mapTicks", 20 * 600));
        JsonObject diagnostics = encoding.join();
        diagnostics.addProperty("status", "complete");
        diagnostics.addProperty(
                "durationMillis", (System.nanoTime() - extractionStart) / 1_000_000);
        diagnostics.addProperty("completedTick", execution.compute(MinecraftServer::getTickCount));
        manifest.add("diagnostics", diagnostics);
        manifest.add(
                "investigations",
                execution.compute(s -> TerrainInvestigationEvidence.capture(s, bounds, run)));
        checkpoint("assertions");
        if (diagnostics.has("assertions")) {
            diagnostics.getAsJsonArray("assertions").forEach(assertions::add);
        }
        RegionMeasurements.evaluate(
                scenario.request().getAsJsonArray("expectations"), diagnostics, assertions);
        boolean failed =
                java.util.stream.StreamSupport.stream(assertions.spliterator(), false)
                        .anyMatch(a ->
                                "failed".equals(a.getAsJsonObject().get("status").getAsString()));
        finishStage(
                failed ? "failed" : "passed",
                "Generated-world semantic assertions evaluated; see assertions");
        if (failed) {
            results.addProperty("status", "failed");
            results.addProperty("failureCategory", "terrain");
            results.addProperty("failedStage", "assertions");
        }
    }

    private void stopped(MinecraftServer server) {
        DiagnosticSourceInventory.closeGeneration();
        // The lifecycle event confirms world closure. Evidence encoding is bounded by the launcher,
        // rather than the shorter watchdog that guards an unresponsive shutdown itself.
        stopped = true;
        TickEvent.SERVER_POST.unregister(verificationTick);
        if (verification != null) {
            verification.cancel(
                    new IllegalStateException("Server shutdown interrupted verification interval"));
        }
        try {
            require(
                    stopping && observationsComplete && error == null,
                    "Server stopped before observations/save completed: " + error);
            manifest.addProperty("serverClosedNormally", true);
            JsonObject saved =
                    EarthWorldEvidence.inspectSavedWorld(
                            world, scenario.seedLong(), scenario.resolvedPreset());
            manifest.add("savedWorld", saved);
            require(
                    saved.get("generate_structures").getAsBoolean() == structures(),
                    "Saved structure setting differs");
            JsonArray activePacks = new JsonArray();
            manifest.getAsJsonObject("world")
                    .getAsJsonArray("loaded_packs")
                    .forEach(p -> activePacks.add(p.getAsJsonObject().get("id")));
            require(
                    activePacks.equals(saved.get("enabled_packs")),
                    "Saved enabled pack order differs from active packs");
            updateCoverage(scenario, saved);
            JsonObject settings = identityRecord();
            settings.addProperty("verified", true);
            settings.addProperty("verifiedAt", Instant.now().toString());
            settings.add("savedWorld", saved);
            FoundationFiles.writeRecord(run.resolve("saved-settings.json"), settings);
            assertion(
                    "save",
                    true,
                    "saved seed, complete dimensions and Earth profile",
                    saved,
                    "runtime/earth-world/level.dat");
            JsonObject logs = WorldgenLogEvidence.collect(run);
            manifest.add("worldgenLogEvidence", logs);
            manifest.add("worldgenLogSummary", logs.get("summaries"));
            require(
                    !logs.getAsJsonArray("summaries").isEmpty(),
                    "Missing actual TX-WORLDGEN summary");
            if (!"failed".equals(results.get("status").getAsString())) {
                results.addProperty("status", "passed");
            }
        } catch (Throwable failure) {
            fail(failure);
        } finally {
            try {
                JsonObject shutdown = identityRecord();
                shutdown.addProperty("status", "stopped");
                shutdown.addProperty("stoppedAt", Instant.now().toString());
                shutdown.addProperty("stoppedTick", server.getTickCount());
                shutdown.addProperty("orderlyShutdownRequested", stopping);
                FoundationFiles.writeRecord(run.resolve("shutdown.json"), shutdown);
                finishEvidence();
            } catch (Throwable publication) {
                fail(publication);
                try {
                    checkpoint("finalization-failed");
                } catch (Throwable secondary) {
                    publication.addSuppressed(secondary);
                }
                System.err.println(
                        "Failed finalizing headless visual-test evidence: " + publication);
            } finally {
                stopped = true;
                // Match the outage harness: Architectury/Squaremap workers can
                // outlive vanilla's stopped server. Exit only after its thread
                // has finished closing resources and all evidence is retained.
                Thread serverThread = Thread.currentThread();
                int exitCode =
                        error == null && "passed".equals(results.get("status").getAsString())
                                ? 0
                                : 1;
                new Thread(
                                () -> {
                                    try {
                                        serverThread.join(10_000);
                                        if (serverThread.isAlive()) {
                                            Runtime.getRuntime().halt(2);
                                        }
                                        if (!awaitCoordinator(coordinator, 30_000)) {
                                            Runtime.getRuntime().halt(2);
                                        }
                                        System.exit(exitCode);
                                    } catch (InterruptedException interrupted) {
                                        Thread.currentThread().interrupt();
                                        Runtime.getRuntime().halt(2);
                                    }
                                },
                                "visual-test-server-exit")
                        .start();
            }
        }
    }

    private void serverStopping(MinecraftServer server) {
        serverClosing = true;
        TickEvent.SERVER_POST.unregister(verificationTick);
        if (verification != null) {
            verification.cancel(
                    new IllegalStateException("Server shutdown interrupted verification interval"));
            try {
                verification.releaseTimedTickets(server);
            } catch (Throwable failure) {
                fail(failure);
            }
        }
        try {
            chunks.forEach(pos ->
                    server.overworld()
                            .getChunkSource()
                            .removeRegionTicket(
                                    net.minecraft.server.level.TicketType.FORCED, pos, 0, pos));
        } catch (Throwable failure) {
            fail(failure);
        }
    }

    /**
     * The process-exit helper waits outside Minecraft's thread for retained endpoint publication.
     */
    static boolean awaitCoordinator(Thread coordinator, long timeoutMillis)
            throws InterruptedException {
        if (coordinator == null) {
            return true;
        }
        coordinator.join(timeoutMillis);
        return !coordinator.isAlive();
    }

    private void finishEvidence() throws Exception {
        DiagnosticSourceInventory.closeGeneration();
        if (verificationSources != null) {
            verificationSources.close();
        }
        if (cache != null) {
            manifest.add("data", cache.finish());
            if (!"passed".equals(results.get("status").getAsString())) {
                manifest.add(
                        "sourceArchive",
                        SourceArchive.archive(run, manifest.getAsJsonObject("data")));
            }
            if (manifest.has("region") && manifest.has("world")) {
                recordComparability();
            }
        }
        Path render = run.resolve("configuration/squaremap/render.json");
        if (Files.isRegularFile(render)) {
            manifest.add("squaremap", JsonParser.parseString(Files.readString(render)));
        }
        JsonObject downloads = new JsonObject();
        downloads.addProperty("measurement", "unavailable");
        downloads.addProperty(
                "reason",
                "Production tile cache exposes candidate file bytes/hashes, not exact consumed requests or acquisition durations");
        manifest.add("downloadPerformance", downloads);
        JsonObject optional = new JsonObject();
        optional.addProperty(
                "images/comparison.png", "Not produced: no approved comparable baseline requested");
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
        }
        checkpoint("report");
        RegionReport.write(run, manifest, results);
        finishStage("passed", "Offline report written");
        RegionBundle.completeStages(stages, manifest.has("expectedStartupFailure"), manifest);
        manifest.addProperty("finishedAt", Instant.now().toString());
        manifest.addProperty("durationMillis", Duration.between(started, Instant.now()).toMillis());
        manifest.add("status", results.get("status"));
        results.add("finishedAt", manifest.get("finishedAt"));
        if (results.has("failureCategory")) {
            manifest.add("failureCategory", results.get("failureCategory"));
        }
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
                }
            }
        }
        manifest.add("status", results.get("status"));
        manifest.add("artifacts", inventory);
        RegionReport.write(run, manifest, results);
        manifest.add("artifacts", RegionArtifacts.inventory(run, manifest));
        checkpoint(phase);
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
        FoundationFiles.writeRecord(ledgerPath, ledger);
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

    private void fail(Throwable failure) {
        if (error != null) {
            if (error != failure) {
                error.addSuppressed(failure);
            }
            return;
        }
        error = failure;
        results.addProperty(
                "status",
                failure instanceof ScenarioDefinition.ConfigurationException c
                                && c.code().equals("out-of-scope")
                        ? "unsupported"
                        : "failed");
        results.addProperty(
                "failureCategory",
                failure instanceof ScenarioDefinition.ConfigurationException
                        ? "configuration"
                        : "infrastructure");
        results.addProperty("failedStage", phase);
        JsonObject details = new JsonObject();
        details.addProperty("stage", phase);
        details.addProperty("type", failure.getClass().getName());
        details.addProperty("message", failure.toString());
        var trace = new java.io.StringWriter();
        failure.printStackTrace(new java.io.PrintWriter(trace));
        details.addProperty("stackTrace", trace.toString());
        results.add("failure", details);
        assertion(phase, false, "successful " + phase, details, "logs/latest.log");
        finishStage("failed", failure.toString());
    }

    private void checkpoint(String next) throws Exception {
        if (!next.equals(phase) || activeStage == null) {
            finishStage("passed", "Stage completed");
            activeStage = new JsonObject();
            activeStage.addProperty("id", next);
            activeStage.addProperty("status", "running");
            activeStage.addProperty("startedAt", Instant.now().toString());
            stages.add(activeStage);
        }
        phase = next;
        results.addProperty("phase", phase);
        FoundationFiles.writeRecord(run.resolve("manifest.json"), manifest);
        FoundationFiles.writeRecord(run.resolve("results.json"), results);
    }

    private void finishStage(String status, String evidence) {
        if (activeStage != null && "running".equals(activeStage.get("status").getAsString())) {
            activeStage.addProperty("status", status);
            activeStage.addProperty("finishedAt", Instant.now().toString());
            activeStage.addProperty("completionEvidence", evidence);
        }
    }

    private JsonObject identityRecord() {
        JsonObject record = new JsonObject();
        record.addProperty("schemaVersion", 1);
        for (String key : List.of("runId", "requestedBackend", "resolvedBackend")) {
            record.add(key, manifest.get(key));
        }
        return record;
    }

    private int deadline(String name, int fallback) {
        JsonObject request = scenario.request();
        return request.has("deadlines") && request.getAsJsonObject("deadlines").has(name)
                ? request.getAsJsonObject("deadlines").get(name).getAsInt()
                : fallback;
    }

    private void assertion(
            String name, boolean passed, Object expected, Object observed, String evidence) {
        var gson = new com.google.gson.Gson();
        JsonObject item = new JsonObject();
        item.addProperty("id", name);
        item.addProperty("status", passed ? "passed" : "failed");
        item.addProperty("result", passed ? "passed" : "failed");
        item.addProperty("tolerance", "exact semantic condition");
        item.add("expected", gson.toJsonTree(expected));
        item.add("observed", gson.toJsonTree(observed));
        item.addProperty("evidence", evidence);
        assertions.add(item);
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

    private boolean structures() {
        return scenario.serverProperties().get("generate-structures").getAsBoolean();
    }

    private String relative(Path file) {
        return run.relativize(file).toString().replace('\\', '/');
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalStateException(message);
        }
    }

    static Properties serverProperties(ScenarioDefinition scenario, JsonArray mods) {
        Properties properties = new Properties();
        properties.setProperty("level-name", "earth-world");
        properties.setProperty("level-type", "terrarium_expanded:earth");
        properties.setProperty("level-seed", scenario.seed());
        properties.setProperty(
                "generate-structures",
                scenario.serverProperties().get("generate-structures").getAsString());
        // 1.21.1 appends newly discovered Fabric packs at highest priority. In
        // development, Loom's generated common mod owns the bundled Earth preset.
        // Select it before the scenario packs, using the actual runtime ID.
        List<String> builtins =
                new ArrayList<>(List.of("vanilla", "fabric", "fabric-convention-tags-v2"));
        for (var entry : mods) {
            JsonObject mod = entry.getAsJsonObject();
            if (mod.get("generated_terrarium_common_container").getAsBoolean()) {
                builtins.add(mod.get("id").getAsString());
            }
        }
        properties.setProperty(
                "initial-enabled-packs",
                String.join(",", builtins)
                        + scenario.datapackOrder().stream()
                                .map(id ->
                                        ",file/"
                                                + id
                                                + (scenario.datapacks().stream()
                                                                .filter(p -> p.id().equals(id))
                                                                .findFirst()
                                                                .orElseThrow()
                                                                .zip()
                                                        ? ".zip"
                                                        : ""))
                                .collect(java.util.stream.Collectors.joining()));
        properties.setProperty("initial-disabled-packs", "");
        properties.setProperty("server-ip", "127.0.0.1");
        properties.setProperty("server-port", "0");
        properties.setProperty("online-mode", "false");
        properties.setProperty("enforce-secure-profile", "false");
        properties.setProperty("enable-query", "false");
        properties.setProperty("enable-rcon", "false");
        properties.setProperty("pause-when-empty-seconds", "0");
        properties.setProperty("sync-chunk-writes", "true");
        properties.setProperty("view-distance", "4");
        properties.setProperty("simulation-distance", "4");
        return properties;
    }
}
