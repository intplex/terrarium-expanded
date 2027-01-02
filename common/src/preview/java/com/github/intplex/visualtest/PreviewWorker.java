package com.github.intplex.visualtest;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.biome.BiomeIntegrationMode;
import com.github.intplex.earth.terrain.SourceInputInventory;
import com.github.intplex.earth.terrain.TerrainService;
import com.github.intplex.earth.terrain.TerrainServices;
import com.github.intplex.earth.terrain.TerrariumRuntimeConfig;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import net.minecraft.SharedConstants;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Properties;
import java.util.Set;
import java.util.concurrent.atomic.AtomicBoolean;

/** One Earth profile per JVM, using Minecraft libraries without starting a game loop. */
public final class PreviewWorker {
    private PreviewWorker() {}

    public static void main(String[] arguments) {
        if (arguments.length != 2 || !arguments[0].equals("--request")) {
            System.err.println("Usage: PreviewWorker --request ABSOLUTE_REQUEST_JSON");
            System.exit(2);
        }
        System.setProperty("java.awt.headless", "true");
        int status = run(Path.of(arguments[1]));
        System.exit(status);
    }

    static int run(Path requestPath) {
        try {
            JsonObject request =
                    JsonParser.parseString(Files.readString(requestPath, StandardCharsets.UTF_8))
                            .getAsJsonObject();
            if ("preview-batch-request".equals(request.get("kind").getAsString())) {
                return PreviewBatchWorker.run(requestPath);
            }
        } catch (Exception invalid) {
            // Preserve the ordinary worker's inspectable error handling below.
        }
        long started = System.nanoTime();
        Path output = null;
        String id = "unavailable";
        AtomicBoolean finished = new AtomicBoolean();
        JsonObject components = new JsonObject();
        components.addProperty("sampling", "not-requested");
        components.addProperty("surfaceBiomes", "not-requested");
        components.addProperty("sourceProvenance", "not-requested");
        components.addProperty("sourceQuality", "not-requested");
        SourceInputInventory generationSources = null;
        SourceInputInventory replaySources = null;
        long generationStarted = 0;
        double generationSeconds = 0;
        double replaySeconds = 0;
        Thread shutdown = null;
        PreviewRuntimeLease runtimeLease = null;
        PreviewTimings timings = new PreviewTimings("preview-scene");
        timings.next("requestValidation");
        try {
            JsonObject request =
                    JsonParser.parseString(Files.readString(requestPath, StandardCharsets.UTF_8))
                            .getAsJsonObject();
            require(
                    PreviewPlanes.exactInt(request, "schemaVersion") == 1
                            && "preview-request".equals(request.get("kind").getAsString()),
                    "Unsupported preview request schema");
            id = request.get("id").getAsString();
            require(
                    !id.isBlank() && id.length() <= 160,
                    "Preview request requires a stable nonblank ID");
            Path requestedOutput = absolute(request, "output");
            require(
                    Files.isDirectory(requestedOutput, LinkOption.NOFOLLOW_LINKS)
                            && requestedOutput.toRealPath().equals(requestedOutput),
                    "Preview output must be an existing owned directory without redirected parents");
            output = requestedOutput;
            require(
                    !Files.exists(output.resolve("preview.json"))
                            && !Files.exists(output.resolve("worker-result.json")),
                    "Preview output already contains a published result");
            boolean sampleBiomes = biomesRequested(request);
            PreviewExecutionOptions execution = PreviewExecutionOptions.read(request);
            PreviewSelection selection = PreviewSelection.fromRequest(request);
            final Path owned = output;
            final String workerId = id;
            shutdown =
                    new Thread(
                            () -> {
                                TerrainServices.shutdown();
                                if (!finished.get()) {
                                    writeFailure(
                                            owned,
                                            workerId,
                                            started,
                                            "Preview process was cancelled before completion",
                                            components);
                                }
                            },
                            "preview-shutdown");
            Runtime.getRuntime().addShutdownHook(shutdown);
            Path project = absolute(request, "projectRoot");
            Path source = absolute(request, "scenario");
            String scenarioHash = PreviewBundleWriter.sha256(source);
            if (request.has("scenarioSha256")) {
                require(
                        scenarioHash.equals(request.get("scenarioSha256").getAsString()),
                        "Scenario bytes changed after the preview request was frozen");
            }
            Path inputs = output.resolve("inputs");
            Files.createDirectories(inputs);
            Path archivedScenario = inputs.resolve("scenario.json");
            if (Files.exists(archivedScenario)) {
                require(
                        scenarioHash.equals(PreviewBundleWriter.sha256(archivedScenario)),
                        "Archived scenario does not match the original request");
            } else {
                PreviewBundleWriter.writeBytes(archivedScenario, Files.readAllBytes(source));
            }

            timings.next("registryBootstrap");
            generationSources = SourceInputInventory.start("preview-generation");
            generationStarted = System.nanoTime();
            components.addProperty("sourceQuality", "failed");
            PreviewBootstrap.initialize(sampleBiomes);
            timings.next("scenarioResolution");
            PreviewScenario scenario = PreviewScenario.load(source, project);
            require(
                    scenarioHash.equals(PreviewBundleWriter.sha256(source)),
                    "Scenario bytes changed during resolution");
            timings.next("inputPreparation");
            PreviewPlanes.Bounds bounds =
                    PreviewPlanes.Bounds.fromJson(
                            request.has("blockBounds")
                                    ? request.getAsJsonObject("blockBounds")
                                    : scenario.blockBounds());
            validateReplayBounds(
                    request,
                    bounds,
                    request.has("replayBoundsSource")
                                    && "scenario-region"
                                            .equals(request.get("replayBoundsSource").getAsString())
                            ? PreviewPlanes.Bounds.fromJson(scenario.blockBounds())
                            : null);
            int spacing =
                    request.has("blocksPerPixel")
                            ? PreviewPlanes.exactInt(request, "blocksPerPixel")
                            : 1;
            selection.requireSpacing(spacing);
            PreviewPlanes planes =
                    new PreviewPlanes(
                            PreviewGrid.create(
                                    bounds,
                                    spacing,
                                    null,
                                    null,
                                    PreviewGrid.generationMode(request)));
            JsonObject provenanceSampling = PreviewProvenance.validateSampling(request, planes);
            PreviewBundleWriter writer = new PreviewBundleWriter(output);
            PreviewBundleWriter.writeBytes(
                    inputs.resolve("resolved-preset.json"), scenario.resolvedPresetBytes());
            JsonObject effective = PreviewBundleWriter.record("preview-effective-settings", id);
            effective.add("settings", scenario.effectiveSettings());
            effective.addProperty("capturedAt", Instant.now().toString());
            effective.addProperty("captures", "not-requested");
            effective.addProperty("minecraftExpectations", "not-requested");
            PreviewBundleWriter.writeJson(inputs.resolve("effective-settings.json"), effective);

            Path data =
                    request.has("dataDirectory")
                            ? absolute(request, "dataDirectory")
                            : output.resolve("runtime-data");
            require(
                    output.equals(data.getParent()),
                    "Preview dataDirectory must be a fresh direct child of its owned output");
            require(
                    !Files.exists(data, LinkOption.NOFOLLOW_LINKS),
                    "Preview dataDirectory must be fresh; refusing existing runtime configuration/cache");
            Files.createDirectory(data);
            runtimeLease = PreviewRuntimeLease.acquire(data);
            timings.next("cacheInitialization");
            PreviewSourceCache sourceCache =
                    new PreviewSourceCache(runtimeLease, execution.sourceCacheBytes());
            timings.next("runtimeBootstrap");
            writeRuntimeConfiguration(data, scenario);
            TerrainServices.bootstrap(data, execution.workers());
            EarthGenConfig.setActiveMaxTerrainY(scenario.maxTerrainY());
            TerrainServices.syncEarthProfile(scenario.profile());
            verifyEffectiveProfile(scenario);
            PreviewBiomes biomes = null;
            JsonObject generationReference;
            JsonObject replayReference = null;
            JsonObject provenanceReference = null;
            try {
                timings.next("biomeInitialization");
                if (sampleBiomes) {
                    components.addProperty("surfaceBiomes", "failed");
                    try {
                        biomes =
                                PreviewBiomes.load(
                                        scenario.profile(),
                                        scenario.requestedIntegration().equals("auto")
                                                ? BiomeIntegrationMode.AUTO
                                                : BiomeIntegrationMode.VANILLA);
                        verifyEffectiveProfile(scenario);
                    } catch (RuntimeException failure) {
                        throw new IllegalStateException(
                                "Surface biome component initialization failed for bounds "
                                        + bounds.toJson()
                                        + " (first sample x="
                                        + planes.sampleX(0)
                                        + " z="
                                        + planes.sampleZ(0)
                                        + ")",
                                failure);
                    }
                }
                components.addProperty("sampling", "failed");
                timings.next("sampling");
                planes.sample(
                        TerrainService::chunkViewAt,
                        scenario.seaLevel(),
                        execution.workers(),
                        selection);
                components.addProperty("sampling", "complete");
                timings.next("biomes");
                if (biomes != null) {
                    planes.sampleBiomes(biomes::idAt);
                    planes.biomeQuartCellsSampled = biomes.quartCellsSampled();
                    verifyEffectiveProfile(scenario);
                    components.addProperty("surfaceBiomes", "complete");
                }
                timings.next("sourceInventoryArchive");
                generationSources.close();
                generationSeconds = elapsed(generationStarted);
                generationReference =
                        archiveSourceInventory(
                                output,
                                id,
                                generationSources,
                                "preview-generation",
                                generationSeconds,
                                "complete");
                if (provenanceSampling != null) {
                    timings.next("sourceReplay");
                    components.addProperty("sourceProvenance", "failed");
                    replaySources = SourceInputInventory.start("preview-replay");
                    long replayStarted = System.nanoTime();
                    JsonObject provenance = PreviewProvenance.replay(id, provenanceSampling);
                    replaySeconds = elapsed(replayStarted);
                    replaySources.close();
                    replayReference =
                            archiveSourceInventory(
                                    output,
                                    id,
                                    replaySources,
                                    "preview-replay",
                                    replaySeconds,
                                    "complete");
                    PreviewBundleWriter.writeJson(
                            inputs.resolve("source-provenance.json"), provenance);
                    provenanceReference =
                            writer.reference(inputs.resolve("source-provenance.json"));
                    components.addProperty(
                            "sourceProvenance", provenance.get("status").getAsString());
                }
            } finally {
                timings.next("runtimeShutdown");
                if (generationSources != null) {
                    generationSources.close();
                }
                if (replaySources != null) {
                    replaySources.close();
                }
                TerrainServices.shutdown();
            }
            timings.next("sourceInventoryArchive");
            JsonObject quality =
                    sourceQuality(
                            id,
                            generationReference,
                            replayReference,
                            provenanceReference,
                            generationSeconds,
                            replaySeconds,
                            "complete");
            PreviewBundleWriter.writeJson(inputs.resolve("source-quality.json"), quality);
            JsonObject qualityReference = writer.reference(inputs.resolve("source-quality.json"));
            components.addProperty("sourceQuality", "complete");
            timings.next("numericEncodeWrite");
            JsonObject tile = writer.writeTile(planes, generationSeconds, qualityReference);
            timings.next("cachePrune");
            sourceCache.completedTask(generationSources.toJson());
            if (replaySources != null) {
                sourceCache.completedTask(replaySources.toJson());
            }
            timings.next("inputMetadata");
            JsonObject inventory = inventory(output, data, scenario, id, request);
            inventory.add("selection", selection.toJson());
            inventory.add("sourceCache", sourceCache.statistics());
            if (biomes != null) {
                inventory.add("surfaceBiomes", biomes.identity());
            }
            inventory.add("sourceQuality", qualityReference.deepCopy());
            PreviewBundleWriter.writeJson(inputs.resolve("input-inventory.json"), inventory);
            JsonObject inputReferences = new JsonObject();
            inputReferences.add("scenario", writer.reference(archivedScenario));
            inputReferences.add("preset", writer.reference(inputs.resolve("resolved-preset.json")));
            inputReferences.add(
                    "effectiveSettings",
                    writer.reference(inputs.resolve("effective-settings.json")));
            inputReferences.add(
                    "inventory", writer.reference(inputs.resolve("input-inventory.json")));
            JsonObject result = PreviewBundleWriter.record("preview-worker-result", id);
            result.addProperty("status", "complete");
            result.add("tile", tile);
            result.add("inputs", inputReferences);
            result.add("statistics", planes.statistics());
            result.addProperty("wallTimeSeconds", elapsed(started));
            result.addProperty("retainedBytes", retainedBytes(output));
            result.addProperty("worldCreated", false);
            result.add("execution", execution.toJson());
            result.add("selection", selection.toJson());
            if (planes.dense) {
                result.addProperty("generationMode", PreviewGrid.DENSE_MODE);
            }
            result.add("sourceCache", sourceCache.statistics());
            PreviewSourceIo sourceIo = new PreviewSourceIo();
            sourceIo.add(generationSources.toJson());
            if (replaySources != null) {
                sourceIo.add(replaySources.toJson());
            }
            result.add("sourceIoTimings", sourceIo.snapshot());
            result.add("components", components);
            timings.end();
            result.add("timings", timings.snapshot());
            timings.next("resultPublication");
            PreviewBundleWriter.writeJson(output.resolve("worker-result.json"), result);
            timings.end();
            writeTimings(output, id, "worker-timings.json", timings);
            finished.set(true);
            return 0;
        } catch (Throwable failure) {
            timings.end();
            System.err.println("Preview failed: " + failure);
            failure.printStackTrace(System.err);
            if (output != null) {
                try {
                    if (generationSources != null) {
                        generationSources.close();
                        if (generationSeconds == 0) {
                            generationSeconds = elapsed(generationStarted);
                        }
                        JsonObject generationReference =
                                archiveSourceInventory(
                                        output,
                                        id,
                                        generationSources,
                                        "preview-generation",
                                        generationSeconds,
                                        "partial");
                        JsonObject replayReference = null;
                        if (replaySources != null) {
                            replaySources.close();
                            replayReference =
                                    archiveSourceInventory(
                                            output,
                                            id,
                                            replaySources,
                                            "preview-replay",
                                            replaySeconds,
                                            "partial");
                        }
                        Path qualityPath = output.resolve("inputs/source-quality.json");
                        if (!Files.exists(qualityPath)) {
                            PreviewBundleWriter.writeJson(
                                    qualityPath,
                                    sourceQuality(
                                            id,
                                            generationReference,
                                            replayReference,
                                            null,
                                            generationSeconds,
                                            replaySeconds,
                                            "failed"));
                        }
                    }
                } catch (IOException unable) {
                    System.err.println(
                            "Could not retain failed preview source inventory: " + unable);
                }
                StringBuilder error = new StringBuilder(failure.toString());
                for (Throwable cause = failure.getCause();
                        cause != null;
                        cause = cause.getCause()) {
                    error.append("; caused by: ").append(cause);
                }
                writeFailure(output, id, started, error.toString(), components);
            }
            finished.set(true);
            return 1;
        } finally {
            if (generationSources != null) {
                generationSources.close();
            }
            if (replaySources != null) {
                replaySources.close();
            }
            TerrainServices.shutdown();
            try {
                if (runtimeLease != null) {
                    runtimeLease.close();
                }
            } catch (IOException failure) {
                System.err.println("Could not release preview runtime lease: " + failure);
            }
            if (shutdown != null) {
                try {
                    Runtime.getRuntime().removeShutdownHook(shutdown);
                } catch (IllegalStateException stopping) {
                    // The hook performs the same shutdown and failure publication during
                    // cancellation.
                }
            }
        }
    }

    static void writeTimings(Path output, String id, String filename, PreviewTimings timings) {
        try {
            JsonObject record = PreviewBundleWriter.record("preview-operational-timings", id);
            record.add("timings", timings.snapshot());
            PreviewBundleWriter.writeJson(output.resolve(filename), record);
        } catch (IOException failure) {
            System.err.println("Could not retain operational preview timings: " + failure);
        }
    }

    static boolean biomesRequested(JsonObject request) {
        if (!request.has("layers")) {
            return false;
        }
        require(request.get("layers").isJsonArray(), "Preview layers must be an array");
        boolean biomes = false;
        for (var layer : request.getAsJsonArray("layers")) {
            String name = layer.getAsString();
            require(
                    Set.of(
                                    "topography",
                                    "height",
                                    "hillshade",
                                    "slope",
                                    "water",
                                    "water-height",
                                    "coastline",
                                    "bathymetry",
                                    "biomes",
                                    "quality")
                            .contains(name),
                    "Unsupported Java preview layer: " + name);
            biomes |= name.equals("biomes");
        }
        return biomes;
    }

    static void validateReplayBounds(
            JsonObject request, PreviewPlanes.Bounds actual, PreviewPlanes.Bounds scenario) {
        if (!request.has("replayBoundsSource")) {
            return;
        }
        require(
                PreviewProvenance.requested(request),
                "Replay bounds source requires source provenance");
        String origin = request.get("replayBoundsSource").getAsString();
        require(
                Set.of("scenario-region", "explicit-block-bounds").contains(origin),
                "Unsupported replay bounds source");
        if (origin.equals("scenario-region")) {
            require(
                    actual.equals(scenario),
                    "Frozen provenance bounds differ from the production scenario projection and resolved zoom");
        }
    }

    static void verifyEffectiveProfile(PreviewScenario scenario) {
        var profile = scenario.profile();
        require(
                EarthGenConfig.activeZoom() == profile.zoom()
                        && EarthGenConfig.activeSeaLevel() == profile.seaLevel()
                        && EarthGenConfig.activeMaxTerrainY() == scenario.maxTerrainY()
                        && EarthGenConfig.activeMaxMountainY()
                                == Math.min(profile.maxMountainY(), scenario.maxTerrainY())
                        && EarthGenConfig.activeOceanFloorY() == profile.oceanFloorY()
                        && EarthGenConfig.activeBelowSeaHeightMode() == profile.belowSeaHeightMode()
                        && EarthGenConfig.activeAboveSeaHeightMode()
                                == profile.aboveSeaHeightMode(),
                "Production terrain runtime did not retain the resolved effective profile");
    }

    private static void writeRuntimeConfiguration(Path data, PreviewScenario scenario)
            throws IOException {
        Files.createDirectories(data.resolve("config"));
        Files.write(
                data.resolve("config").resolve(TerrariumRuntimeConfig.FILE_NAME),
                runtimeConfiguration(scenario));
    }

    static byte[] runtimeConfiguration(PreviewScenario scenario) throws IOException {
        Properties configuration = new Properties();
        configuration.setProperty(TerrariumRuntimeConfig.KEY_TOTAL_BUDGET_MB, "96");
        configuration.setProperty(TerrariumRuntimeConfig.KEY_SHARED_TILE_THREADS, "4");
        configuration.setProperty(TerrariumRuntimeConfig.KEY_TERRAIN_PREFETCH_RADIUS, "0");
        configuration.setProperty(TerrariumRuntimeConfig.KEY_RECOVERY_PREFETCH_RADIUS, "0");
        configuration.setProperty(TerrariumRuntimeConfig.KEY_SURFACE_WATER_PREFETCH_RADIUS, "0");
        configuration.setProperty(TerrariumRuntimeConfig.KEY_ECOREGION_PREFETCH_RADIUS, "0");
        // Freeze the profile URL explicitly rather than inheriting an environment override.
        configuration.setProperty(
                TerrariumRuntimeConfig.KEY_COASTLINE_BASE_URL,
                scenario.profile().coastlineBaseUrl());
        // Properties.store injects a date comment. Preserve its escaping but
        // sort entries and omit that clock so identical settings have identical
        // consumed bytes in independent preview runs.
        var bytes = new java.io.ByteArrayOutputStream();
        configuration.store(bytes, null);
        String stable =
                bytes.toString(StandardCharsets.ISO_8859_1)
                        .lines()
                        .filter(line -> !line.startsWith("#"))
                        .sorted()
                        .collect(java.util.stream.Collectors.joining("\n", "", "\n"));
        return stable.getBytes(StandardCharsets.ISO_8859_1);
    }

    static JsonObject inventory(
            Path output, Path data, PreviewScenario scenario, String id, JsonObject request)
            throws IOException {
        return inventory(
                output, data, scenario, id, request, PreviewExecutionOptions.read(request));
    }

    static JsonObject inventory(
            Path output,
            Path data,
            PreviewScenario scenario,
            String id,
            JsonObject request,
            PreviewExecutionOptions execution)
            throws IOException {
        PreviewBundleWriter writer = new PreviewBundleWriter(output);
        JsonObject inventory = PreviewBundleWriter.record("preview-input-inventory", id);
        inventory.addProperty("javaVersion", System.getProperty("java.version"));
        inventory.addProperty("javaVendor", System.getProperty("java.vendor"));
        inventory.addProperty("minecraftVersion", SharedConstants.getCurrentVersion().getName());
        inventory.addProperty("awtHeadless", System.getProperty("java.awt.headless"));
        inventory.addProperty("requestedIntegration", scenario.requestedIntegration());
        inventory.addProperty("effectiveIntegration", scenario.effectiveIntegration());
        inventory.add("productionIdentity", SharedProductionIdentity.capture());
        if (request.has("codeIdentity")) {
            inventory.add("codeIdentity", request.get("codeIdentity").deepCopy());
        } else {
            inventory.addProperty(
                    "codeIdentity", "unavailable: caller did not provide checkout identity");
        }
        inventory.add("execution", execution.toJson());
        if (PreviewGrid.generationMode(request) != null) {
            inventory.addProperty("generationMode", PreviewGrid.DENSE_MODE);
        }
        JsonArray packs = new JsonArray();
        for (String packId : scenario.scenario().datapackOrder()) {
            ScenarioDefinition.Pack pack =
                    scenario.scenario().datapacks().stream()
                            .filter(value -> value.id().equals(packId))
                            .findFirst()
                            .orElseThrow();
            JsonObject value = new JsonObject();
            value.addProperty("id", packId);
            value.addProperty("sha256", pack.sha256());
            value.addProperty("origin", pack.origin());
            packs.add(value);
        }
        inventory.add("packOrder", packs);
        JsonArray resources = new JsonArray();
        for (String resource :
                Set.of(PreviewScenario.DIMENSION_RESOURCE, PreviewScenario.NOISE_RESOURCE)) {
            try (var stream = PreviewWorker.class.getResourceAsStream(resource)) {
                if (stream == null) {
                    throw new IOException("Missing runtime resource " + resource);
                }
                Path archived = output.resolve("inputs/resources").resolve(resource.substring(1));
                PreviewBundleWriter.writeBytes(archived, stream.readAllBytes());
                JsonObject value = writer.reference(archived);
                value.addProperty("resource", resource);
                resources.add(value);
            }
        }
        inventory.add("resources", resources);
        JsonArray files = new JsonArray();
        if (data.startsWith(output)) {
            try (var paths = Files.walk(data)) {
                for (Path path : paths.filter(Files::isRegularFile).sorted().toList()) {
                    require(
                            path.toRealPath().equals(path.toAbsolutePath().normalize()),
                            "Runtime data contains a redirected input");
                    if (path.equals(data.resolve(PreviewSourceCache.MARKER))
                            || path.equals(data.resolve(PreviewRuntimeLease.FILE_NAME))
                            || PreviewSourceCache.downloadedFile(data, path)) {
                        continue;
                    }
                    JsonObject value = writer.reference(path);
                    value.addProperty("bytes", Files.size(path));
                    files.add(value);
                }
            }
        }
        inventory.add("retainedRuntimeInputs", files);
        inventory.addProperty(
                "downloadedCachePolicy",
                "Owned downloaded source cache files, mutable ownership metadata and the persistent runtime lease file are not immutable input references. Decoder-byte identities remain in sourceQuality; a controller holding the runtime lease may release source bytes.");
        if (!data.startsWith(output)) {
            inventory.addProperty(
                    "sharedRuntimeInputs",
                    "Retained under the regional plan runtime-data directory; not immutable per-tile artifacts. Consumed source identities are recorded in sourceQuality.");
        }
        inventory.addProperty(
                "sourceIdentityScope",
                "Consumed input bytes are recorded separately in sourceQuality.inventory by phase with conservative batch scope including shared snapshots, halos and lake lookups. Retained cache files certify a later copy only; hashes do not reconstruct bytes or prove per-column equality.");
        return inventory;
    }

    static JsonObject archiveSourceInventory(
            Path output,
            String id,
            SourceInputInventory sources,
            String phase,
            double seconds,
            String status)
            throws IOException {
        Path path =
                output.resolve(
                        "inputs/"
                                + (phase.equals("preview-generation") ? "generation" : "replay")
                                + "-source-inventory.json");
        if (!Files.exists(path)) {
            JsonObject record =
                    PreviewBundleWriter.record("preview-source-inventory", id + "-" + phase);
            record.addProperty("phase", phase);
            record.addProperty("status", status);
            record.addProperty("wallTimeSeconds", seconds);
            record.add("inventory", sources.toJson());
            PreviewBundleWriter.writeJson(path, record);
        }
        return new PreviewBundleWriter(output).reference(path);
    }

    static JsonObject sourceQuality(
            String id,
            JsonObject generation,
            JsonObject replay,
            JsonObject provenance,
            double generationSeconds,
            double replaySeconds,
            String generationStatus) {
        JsonObject quality = PreviewBundleWriter.record("preview-source-quality", id);
        quality.addProperty("coveragePolicy", "snapshot-input-support-v1");
        quality.addProperty("coverageFrom", "retained-base-planes");
        quality.addProperty("scope", "conservative-batch");
        quality.addProperty("generationStatus", generationStatus);
        quality.addProperty(
                "limitations",
                "Input inventories include shared snapshot halos and lake lookups; they cannot assign every input to one retained sample. Recovery decisions are classified only at successful replay points and precede snapshot refinement. Code identity and source-byte identity are separate; hashes cannot reconstruct input bytes.");
        JsonObject inventories = new JsonObject();
        inventories.add("generation", generation.deepCopy());
        if (replay != null) {
            inventories.add("replay", replay.deepCopy());
        }
        quality.add("inventory", inventories);
        if (provenance != null) {
            quality.add("provenance", provenance.deepCopy());
        }
        JsonObject timing = new JsonObject();
        timing.addProperty("generationSeconds", generationSeconds);
        timing.addProperty("replaySeconds", replaySeconds);
        quality.add("timing", timing);
        return quality;
    }

    static long retainedBytes(Path output) throws IOException {
        try (var paths = Files.walk(output)) {
            long total = 0;
            for (Path path : paths.filter(Files::isRegularFile).toList()) {
                total += Files.size(path);
            }
            return total;
        }
    }

    static void writeFailure(
            Path output, String id, long started, String error, JsonObject components) {
        try {
            JsonObject result = PreviewBundleWriter.record("preview-worker-result", id);
            result.addProperty("status", "failed");
            result.addProperty("error", error);
            result.add("components", components.deepCopy());
            result.addProperty("wallTimeSeconds", elapsed(started));
            PreviewBundleWriter.writeJson(output.resolve("worker-result.json"), result);
        } catch (IOException unable) {
            System.err.println("Could not publish preview failure receipt: " + unable);
        }
    }

    static Path absolute(JsonObject request, String key) {
        Path path = Path.of(request.get(key).getAsString());
        require(path.isAbsolute(), key + " must be an absolute path");
        return path.normalize();
    }

    static double elapsed(long started) {
        return (System.nanoTime() - started) / 1_000_000_000.0;
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
