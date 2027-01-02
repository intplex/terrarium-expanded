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

import java.io.IOException;
import java.lang.management.ManagementFactory;
import java.lang.management.MemoryType;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;

/** One immutable profile and bounded worker pool per batch, without a world or game loop. */
final class PreviewBatchWorker {
    private record Task(
            JsonObject request, Path output, PreviewGrid grid, PreviewSelection selection) {}

    private record TaskCounts(int snapshots, int selectedColumns, int unselectedColumns) {}

    private PreviewBatchWorker() {}

    static int run(Path requestPath) {
        long started = System.nanoTime();
        Path output = null;
        String id = "unavailable";
        JsonArray completed = new JsonArray();
        double startupSeconds = 0;
        double workSeconds = 0;
        int snapshots = 0;
        long selectedColumns = 0, unselectedColumns = 0;
        PreviewSelection selection = PreviewSelection.all();
        boolean warmDisk = false;
        JsonObject startupInventory = null;
        PreviewRuntimeLease runtimeLease = null;
        PreviewSnapshotPool snapshotPool = null;
        PreviewTimings timings = new PreviewTimings("preview-batch");
        PreviewTimings taskTotals = new PreviewTimings("completed-task-phase-totals");
        PreviewSourceIo sourceIo = new PreviewSourceIo();
        timings.next("requestValidation");
        try {
            JsonObject batch = read(requestPath);
            require(
                    PreviewPlanes.exactInt(batch, "schemaVersion") == 1
                            && "preview-batch-request".equals(batch.get("kind").getAsString()),
                    "Unsupported regional preview request");
            id = batch.get("id").getAsString();
            require(!id.isBlank() && id.length() <= 160, "Batch requires a stable ID");
            output = PreviewWorker.absolute(batch, "output");
            ownedDirectory(output);
            require(
                    !Files.exists(output.resolve("batch-result.json")),
                    "Batch already has a terminal result");
            JsonObject owner = PreviewBundleWriter.record("preview-batch-owner", id);
            owner.addProperty("processId", ProcessHandle.current().pid());
            owner.addProperty("startedAt", Instant.now().toString());
            PreviewBundleWriter.writeJson(output.resolve("owner.json"), owner);

            PreviewExecutionOptions execution = PreviewExecutionOptions.read(batch);
            selection = PreviewSelection.fromRequest(batch);
            Path source = PreviewWorker.absolute(batch, "scenario");
            Path project = PreviewWorker.absolute(batch, "projectRoot");
            String scenarioHash = PreviewBundleWriter.sha256(source);
            require(
                    scenarioHash.equals(batch.get("scenarioSha256").getAsString()),
                    "Frozen scenario changed");
            List<Task> tasks = tasks(batch, source, project, scenarioHash);
            Path data = PreviewWorker.absolute(batch, "dataDirectory");
            require(
                    !data.equals(output) && !output.startsWith(data),
                    "Shared data directory cannot contain the batch output");
            warmDisk = Files.exists(data, LinkOption.NOFOLLOW_LINKS);
            Files.createDirectories(data);
            ownedDirectory(data);
            runtimeLease = PreviewRuntimeLease.acquire(data);
            verifyOwnership(batch);
            timings.next("cacheInitialization");
            PreviewSourceCache sourceCache =
                    new PreviewSourceCache(runtimeLease, execution.sourceCacheBytes());
            warmDisk = sourceCache.statistics().get("retainedFiles").getAsInt() > 0;

            PreviewScenario scenario;
            PreviewBiomes biomes;
            try (SourceInputInventory initialization =
                    SourceInputInventory.start("preview-startup")) {
                timings.next("registryBootstrap");
                PreviewBootstrap.initialize(PreviewWorker.biomesRequested(batch));
                timings.next("scenarioResolution");
                scenario = PreviewScenario.load(source, project);
                require(
                        scenarioHash.equals(PreviewBundleWriter.sha256(source)),
                        "Frozen scenario changed during resolution");
                timings.next("runtimeBootstrap");
                ensureRuntimeConfiguration(data, scenario);
                TerrainServices.bootstrap(data, execution.workers());
                EarthGenConfig.setActiveMaxTerrainY(scenario.maxTerrainY());
                TerrainServices.syncEarthProfile(scenario.profile());
                PreviewWorker.verifyEffectiveProfile(scenario);
                timings.next("biomeInitialization");
                biomes =
                        PreviewWorker.biomesRequested(batch)
                                ? PreviewBiomes.load(
                                        scenario.profile(),
                                        scenario.requestedIntegration().equals("auto")
                                                ? BiomeIntegrationMode.AUTO
                                                : BiomeIntegrationMode.VANILLA)
                                : null;
                timings.next("startupInventoryArchive");
                startupInventory = initialization.toJson();
                sourceIo.add(startupInventory);
                PreviewBundleWriter.writeJson(
                        output.resolve("startup-source-inventory.json"), startupInventory);
            }
            startupSeconds = PreviewWorker.elapsed(started);
            snapshotPool = new PreviewSnapshotPool(execution.workers());
            timings.next("taskExecution");
            long working = System.nanoTime();
            for (Task task : tasks) {
                if (Thread.currentThread().isInterrupted()) {
                    throw new java.util.concurrent.CancellationException(
                            "Regional preview cancelled");
                }
                verifyOwnership(batch);
                TaskCounts counts =
                        executeTask(
                                task,
                                source,
                                data,
                                scenario,
                                biomes,
                                execution,
                                sourceCache,
                                batch,
                                snapshotPool,
                                taskTotals,
                                sourceIo);
                snapshots += counts.snapshots();
                selectedColumns += counts.selectedColumns();
                unselectedColumns += counts.unselectedColumns();
                completed.add(task.request().get("id").getAsString());
            }
            workSeconds = PreviewWorker.elapsed(working);
            timings.next("runtimeShutdown");
            snapshotPool.close();
            snapshotPool = null;
            TerrainServices.shutdown();
            timings.next("batchMetadata");
            verifyOwnership(batch);
            require(
                    scenarioHash.equals(PreviewBundleWriter.sha256(source)),
                    "Frozen scenario changed during batch");
            JsonObject result =
                    result(
                            id,
                            "complete",
                            completed,
                            started,
                            startupSeconds,
                            workSeconds,
                            snapshots,
                            warmDisk);
            result.add("selection", selection.toJson());
            result.addProperty("selectedColumns", selectedColumns);
            result.addProperty("unselectedColumns", unselectedColumns);
            result.add("execution", execution.toJson());
            if (tasks.getFirst().grid().dense()) {
                result.addProperty("generationMode", PreviewGrid.DENSE_MODE);
            }
            result.add("sourceCache", sourceCache.statistics());
            result.add("taskPhaseTotals", taskTotals.snapshot().getAsJsonObject("phases"));
            result.add("sourceIoTimings", sourceIo.snapshot());
            result.add(
                    "startupSourceInventory",
                    new PreviewBundleWriter(output)
                            .reference(output.resolve("startup-source-inventory.json")));
            timings.end();
            result.add("timings", timings.snapshot());
            timings.next("batchPublication");
            PreviewBundleWriter.writeJson(output.resolve("batch-result.json"), result);
            timings.end();
            PreviewWorker.writeTimings(output, id, "batch-timings.json", timings);
            return 0;
        } catch (Throwable failure) {
            timings.end();
            System.err.println("Regional preview failed: " + failure);
            failure.printStackTrace(System.err);
            if (output != null) {
                try {
                    JsonObject result =
                            result(
                                    id,
                                    "failed",
                                    completed,
                                    started,
                                    startupSeconds,
                                    Math.max(
                                            workSeconds,
                                            PreviewWorker.elapsed(started) - startupSeconds),
                                    snapshots,
                                    warmDisk);
                    result.add("selection", selection.toJson());
                    result.addProperty("selectedColumns", selectedColumns);
                    result.addProperty("unselectedColumns", unselectedColumns);
                    result.addProperty("error", failure.toString());
                    if (!Files.exists(output.resolve("batch-result.json"))) {
                        PreviewBundleWriter.writeJson(output.resolve("batch-result.json"), result);
                    }
                } catch (IOException unable) {
                    System.err.println("Could not retain batch failure: " + unable);
                }
            }
            return 1;
        } finally {
            try {
                if (snapshotPool != null) {
                    snapshotPool.close();
                }
            } finally {
                TerrainServices.shutdown();
                try {
                    if (runtimeLease != null) {
                        runtimeLease.close();
                    }
                } catch (IOException ignored) {
                }
            }
        }
    }

    private static List<Task> tasks(JsonObject batch, Path source, Path project, String hash)
            throws IOException {
        JsonArray entries = batch.getAsJsonArray("tasks");
        require(
                entries != null && !entries.isEmpty() && entries.size() <= 4096,
                "Batch needs 1..4096 bounded tasks");
        List<Task> tasks = new ArrayList<>();
        HashSet<Path> outputs = new HashSet<>();
        HashSet<String> ids = new HashSet<>();
        PreviewExecutionOptions expected = PreviewExecutionOptions.read(batch);
        PreviewSelection selection = PreviewSelection.fromRequest(batch);
        String mode = PreviewGrid.generationMode(batch);
        boolean first = true;
        for (var entry : entries) {
            Path path = PreviewWorker.absolute(entry.getAsJsonObject(), "request");
            JsonObject request = read(path);
            require(
                    PreviewPlanes.exactInt(request, "schemaVersion") == 1
                            && "preview-request".equals(request.get("kind").getAsString()),
                    "Unsupported task request");
            require(
                    source.equals(PreviewWorker.absolute(request, "scenario"))
                            && project.equals(PreviewWorker.absolute(request, "projectRoot"))
                            && hash.equals(request.get("scenarioSha256").getAsString())
                            && java.util.Objects.equals(batch.get("layers"), request.get("layers"))
                            && java.util.Objects.equals(
                                    batch.get("codeIdentity"), request.get("codeIdentity"))
                            && PreviewWorker.absolute(batch, "dataDirectory")
                                    .equals(PreviewWorker.absolute(request, "dataDirectory")),
                    "Regional tasks must share the frozen scenario, profile, code, layers and runtime");
            require(
                    !PreviewProvenance.requested(request),
                    "Regional source provenance needs a separate bounded scene preview");
            String id = request.get("id").getAsString();
            require(
                    !id.isBlank() && id.length() <= 160 && ids.add(id),
                    "Task IDs must be unique and bounded");
            Path output = PreviewWorker.absolute(request, "output");
            ownedDirectory(output);
            require(
                    outputs.add(output)
                            && !Files.exists(output.resolve("worker-result.json"))
                            && !Files.exists(output.resolve("task-started.json"))
                            && !Files.exists(output.resolve("tiles")),
                    "Task attempt must be fresh; refusing completed or partial payloads");
            PreviewGrid grid = PreviewGrid.fromRequest(request);
            PreviewSelection taskSelection = PreviewSelection.fromTaskRequest(request, selection);
            taskSelection.requireSpacing(grid.spacing());
            require(
                    grid.globalGrid() != null,
                    "Regional tasks require a global grid and sample window");
            String taskMode = PreviewGrid.generationMode(request);
            if (first && mode == null) {
                mode = taskMode;
            }
            first = false;
            require(
                    java.util.Objects.equals(mode, taskMode),
                    "Regional tasks must share one generationMode");
            PreviewWorker.biomesRequested(request);
            PreviewExecutionOptions actual =
                    PreviewExecutionOptions.readTask(request, expected.workers());
            require(
                    actual.sourceCacheMb() == expected.sourceCacheMb()
                            && actual.keepSourceCache() == expected.keepSourceCache()
                            && actual.workers() == expected.workers(),
                    "Regional task execution options differ from their batch");
            tasks.add(new Task(request, output, grid, taskSelection));
        }
        return tasks;
    }

    private static TaskCounts executeTask(
            Task task,
            Path source,
            Path data,
            PreviewScenario scenario,
            PreviewBiomes biomes,
            PreviewExecutionOptions execution,
            PreviewSourceCache sourceCache,
            JsonObject batch,
            PreviewSnapshotPool snapshotPool,
            PreviewTimings taskTotals,
            PreviewSourceIo sourceIo)
            throws IOException {
        long started = System.nanoTime();
        String id = task.request().get("id").getAsString();
        Path output = task.output();
        PreviewPlanes planes = new PreviewPlanes(task.grid());
        JsonObject components = new JsonObject();
        components.addProperty("sampling", "failed");
        components.addProperty("sourceQuality", "failed");
        components.addProperty("surfaceBiomes", biomes == null ? "not-requested" : "failed");
        components.addProperty("sourceProvenance", "not-requested");
        SourceInputInventory sources = SourceInputInventory.start("preview-generation");
        PreviewTimings timings = new PreviewTimings("preview-task");
        timings.next("inputPreparation");
        try {
            verifyOwnership(batch);
            JsonObject taskStarted = PreviewBundleWriter.record("preview-task-started", id);
            taskStarted.addProperty("processId", ProcessHandle.current().pid());
            taskStarted.addProperty("startedAt", Instant.now().toString());
            PreviewBundleWriter.writeJson(output.resolve("task-started.json"), taskStarted);
            PreviewBundleWriter writer = new PreviewBundleWriter(output);
            Path inputs = output.resolve("inputs");
            Files.createDirectories(inputs);
            Path archived = inputs.resolve("scenario.json");
            if (Files.exists(archived)) {
                require(
                        PreviewBundleWriter.sha256(archived)
                                .equals(task.request().get("scenarioSha256").getAsString()),
                        "Archived task scenario changed");
            } else {
                PreviewBundleWriter.writeBytes(archived, Files.readAllBytes(source));
            }
            PreviewBundleWriter.writeBytes(
                    inputs.resolve("resolved-preset.json"), scenario.resolvedPresetBytes());
            JsonObject effective = PreviewBundleWriter.record("preview-effective-settings", id);
            effective.add("settings", scenario.effectiveSettings());
            effective.addProperty("capturedAt", Instant.now().toString());
            effective.addProperty("captures", "not-requested");
            effective.addProperty("minecraftExpectations", "not-requested");
            PreviewBundleWriter.writeJson(inputs.resolve("effective-settings.json"), effective);
            timings.next("sampling");
            planes.sample(
                    TerrainService::chunkViewAt,
                    scenario.seaLevel(),
                    snapshotPool,
                    task.selection());
            components.addProperty("sampling", "complete");
            timings.next("biomes");
            if (biomes != null) {
                int before = biomes.quartCellsSampled();
                planes.sampleBiomes(biomes::idAt);
                planes.biomeQuartCellsSampled = biomes.quartCellsSampled() - before;
                components.addProperty("surfaceBiomes", "complete");
            }
            PreviewWorker.verifyEffectiveProfile(scenario);
            timings.next("sourceInventoryArchive");
            sources.close();
            double seconds = PreviewWorker.elapsed(started);
            JsonObject generation =
                    PreviewWorker.archiveSourceInventory(
                            output, id, sources, "preview-generation", seconds, "complete");
            JsonObject quality =
                    PreviewWorker.sourceQuality(id, generation, null, null, seconds, 0, "complete");
            PreviewBundleWriter.writeJson(inputs.resolve("source-quality.json"), quality);
            JsonObject qualityReference = writer.reference(inputs.resolve("source-quality.json"));
            components.addProperty("sourceQuality", "complete");
            verifyOwnership(batch);
            timings.next("numericEncodeWrite");
            JsonObject receipt = writer.writeTile(planes, seconds, qualityReference);
            timings.next("cachePrune");
            JsonObject cacheState = sourceCache.completedTask(sources.toJson());
            timings.next("inputMetadata");
            JsonObject inventory =
                    PreviewWorker.inventory(output, data, scenario, id, task.request(), execution);
            inventory.add("selection", task.selection().toJson());
            inventory.add("sourceCache", cacheState);
            if (biomes != null) {
                inventory.add("surfaceBiomes", biomes.identity());
            }
            inventory.add("sourceQuality", qualityReference.deepCopy());
            PreviewBundleWriter.writeJson(inputs.resolve("input-inventory.json"), inventory);
            JsonObject references = new JsonObject();
            references.add("scenario", writer.reference(archived));
            references.add("preset", writer.reference(inputs.resolve("resolved-preset.json")));
            references.add(
                    "effectiveSettings",
                    writer.reference(inputs.resolve("effective-settings.json")));
            references.add("inventory", writer.reference(inputs.resolve("input-inventory.json")));
            verifyOwnership(batch);
            JsonObject result = PreviewBundleWriter.record("preview-worker-result", id);
            result.addProperty("status", "complete");
            result.add("tile", receipt);
            result.add("inputs", references);
            result.add("statistics", planes.statistics());
            result.add("sourceIoObservations", sourceIoObservations(sources.toJson()));
            result.add("sourceIoTimings", sources.toJson().getAsJsonObject("ioTimings"));
            result.addProperty("wallTimeSeconds", PreviewWorker.elapsed(started));
            result.addProperty("retainedBytes", PreviewWorker.retainedBytes(output));
            result.addProperty("worldCreated", false);
            result.add("execution", execution.toJson());
            result.add("selection", task.selection().toJson());
            if (planes.dense) {
                result.addProperty("generationMode", PreviewGrid.DENSE_MODE);
            }
            result.add("sourceCache", cacheState.deepCopy());
            result.add("components", components);
            timings.end();
            result.add("timings", timings.snapshot());
            timings.next("resultPublication");
            PreviewBundleWriter.writeJson(output.resolve("worker-result.json"), result);
            timings.end();
            PreviewWorker.writeTimings(output, id, "worker-timings.json", timings);
            taskTotals.merge(timings);
            sourceIo.add(sources.toJson());
            return new TaskCounts(
                    planes.snapshots,
                    planes.selectedColumns,
                    planes.width * planes.height - planes.selectedColumns);
        } catch (Throwable failure) {
            timings.end();
            sources.close();
            try {
                JsonObject generation =
                        PreviewWorker.archiveSourceInventory(
                                output,
                                id,
                                sources,
                                "preview-generation",
                                PreviewWorker.elapsed(started),
                                "partial");
                if (!Files.exists(output.resolve("inputs/source-quality.json"))) {
                    PreviewBundleWriter.writeJson(
                            output.resolve("inputs/source-quality.json"),
                            PreviewWorker.sourceQuality(
                                    id,
                                    generation,
                                    null,
                                    null,
                                    PreviewWorker.elapsed(started),
                                    0,
                                    "failed"));
                }
            } catch (IOException unable) {
                failure.addSuppressed(unable);
            }
            PreviewWorker.writeFailure(output, id, started, failure.toString(), components);
            if (failure instanceof IOException exception) {
                throw exception;
            }
            if (failure instanceof RuntimeException exception) {
                throw exception;
            }
            if (failure instanceof Error error) {
                throw error;
            }
            throw new IOException("Regional tile failed", failure);
        } finally {
            sources.close();
        }
    }

    private static JsonObject result(
            String id,
            String status,
            JsonArray completed,
            long started,
            double startup,
            double work,
            int snapshots,
            boolean warmDisk) {
        JsonObject result = PreviewBundleWriter.record("preview-batch-result", id);
        result.addProperty("status", status);
        result.add("completedTaskIds", completed.deepCopy());
        result.addProperty("worldCreated", false);
        result.addProperty("wallTimeSeconds", PreviewWorker.elapsed(started));
        result.addProperty("startupSeconds", startup);
        result.addProperty("steadyWorkSeconds", work);
        result.addProperty("snapshotsVisited", snapshots);
        result.addProperty(
                "peakHeapBytes",
                ManagementFactory.getMemoryPoolMXBeans().stream()
                        .filter(pool ->
                                pool.getType() == MemoryType.HEAP && pool.getPeakUsage() != null)
                        .mapToLong(pool -> pool.getPeakUsage().getUsed())
                        .sum());
        result.addProperty(
                "peakHeapPolicy",
                "Sum of JVM heap-pool peak usages; pool peaks need not coincide; excludes native memory and Gradle");
        result.addProperty("existingDiskCache", warmDisk);
        result.addProperty(
                "snapshotConstructionCacheHits",
                "unavailable: production snapshot cache has no exposed counters; snapshotsVisited counts acquisitions");
        result.addProperty(
                "downloadedBytes",
                "unavailable: the consumed-input observer records identities and origins, not wire transfers or retries; see per-task sourceIoObservations");
        return result;
    }

    private static JsonObject sourceIoObservations(JsonObject inventory) {
        JsonObject counts = new JsonObject();
        int memory = 0, disk = 0, network = 0;
        long networkBytes = 0;
        for (var entry : inventory.getAsJsonArray("records")) {
            JsonObject record = entry.getAsJsonObject();
            for (var origin : record.getAsJsonArray("origins")) {
                switch (origin.getAsString()) {
                    case "memory" -> memory++;
                    case "disk" -> disk++;
                    case "network" -> {
                        network++;
                        for (var version : record.getAsJsonArray("versions")) {
                            networkBytes += version.getAsJsonObject().get("bytes").getAsLong();
                        }
                    }
                    default -> {}
                }
            }
        }
        counts.addProperty("memoryHitKeys", memory);
        counts.addProperty("diskHitKeys", disk);
        counts.addProperty("networkKeys", network);
        counts.addProperty("networkEncodedBytesObserved", networkBytes);
        counts.addProperty(
                "policy",
                "Distinct consumed source keys by observed origin; a key may appear in several origins. Network bytes sum observed versions for keys having network origin, not wire/download totals or request counts.");
        return counts;
    }

    static void ensureRuntimeConfiguration(Path data, PreviewScenario scenario) throws IOException {
        Path config = data.resolve("config").resolve(TerrariumRuntimeConfig.FILE_NAME);
        Files.createDirectories(config.getParent());
        ownedDirectory(config.getParent());
        byte[] expected = PreviewWorker.runtimeConfiguration(scenario);
        if (Files.exists(config, LinkOption.NOFOLLOW_LINKS)) {
            require(
                    config.toRealPath().equals(config.toAbsolutePath().normalize())
                            && Arrays.equals(expected, Files.readAllBytes(config)),
                    "Regional runtime configuration changed; use a new plan");
        } else {
            PreviewBundleWriter.writeBytes(config, expected);
        }
    }

    static void verifyOwnership(JsonObject batch) throws IOException {
        JsonObject ownership = batch.getAsJsonObject("ownership");
        require(ownership != null, "Regional batch requires its controller ownership fence");
        Path path = PreviewWorker.absolute(ownership, "path");
        require(
                ownership.has("lockPath"),
                "Legacy preview requests without ownership.lockPath cannot execute; resume the retained plan to stage a controller lease");
        Path lockPath = PreviewWorker.absolute(ownership, "lockPath");
        require(
                lockPath.getParent().equals(path.getParent())
                        && lockPath.getFileName().toString().equals(".controller.lock"),
                "Regional controller lease must be the persistent .controller.lock beside its ownership record");
        PreviewLeaseFiles.requireHeld(lockPath);
        String token = ownership.get("token").getAsString();
        require(
                !token.isBlank() && token.length() <= 160,
                "Regional ownership token must be nonblank and bounded");
        require(
                Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)
                        && path.toRealPath().equals(path),
                "Regional controller ownership fence is absent or redirected");
        JsonObject current = read(path);
        require(
                current.has("token") && token.equals(current.get("token").getAsString()),
                "Regional controller ownership changed; refusing an orphaned JVM launch");
        PreviewLeaseFiles.requireHeld(lockPath);
    }

    private static JsonObject read(Path path) throws IOException {
        return JsonParser.parseString(Files.readString(path, StandardCharsets.UTF_8))
                .getAsJsonObject();
    }

    private static void ownedDirectory(Path path) throws IOException {
        require(
                Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS)
                        && path.toRealPath().equals(path),
                "Preview requires an existing owned directory without redirected parents: " + path);
    }

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalArgumentException(message);
        }
    }
}
