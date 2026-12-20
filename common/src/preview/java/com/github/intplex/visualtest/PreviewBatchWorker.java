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
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import net.minecraft.SharedConstants;
import net.minecraft.server.Bootstrap;

/** One immutable profile and bounded worker pool per batch, without a world or game loop. */
final class PreviewBatchWorker {
    private record Task(JsonObject request, Path output) { }

    private PreviewBatchWorker() { }

    static int run(Path requestPath) {
        long started = System.nanoTime();
        Path output = null;
        String id = "unavailable";
        JsonArray completed = new JsonArray();
        double startupSeconds = 0;
        double workSeconds = 0;
        int snapshots = 0;
        boolean warmDisk = false;
        JsonObject startupInventory = null;
        FileChannel channel = null;
        FileLock lock = null;
        try {
            JsonObject batch = read(requestPath);
            require(PreviewPlanes.exactInt(batch, "schemaVersion") == 1
                && "preview-batch-request".equals(batch.get("kind").getAsString()), "Unsupported regional preview request");
            id = batch.get("id").getAsString();
            require(!id.isBlank() && id.length() <= 160, "Batch requires a stable ID");
            output = PreviewWorker.absolute(batch, "output");
            ownedDirectory(output);
            require(!Files.exists(output.resolve("batch-result.json")), "Batch already has a terminal result");
            JsonObject owner = PreviewBundleWriter.record("preview-batch-owner", id);
            owner.addProperty("processId", ProcessHandle.current().pid());
            owner.addProperty("startedAt", Instant.now().toString());
            PreviewBundleWriter.writeJson(output.resolve("owner.json"), owner);

            int workers = batch.has("workers") ? PreviewPlanes.exactInt(batch, "workers") : 1;
            require(workers >= 1 && workers <= 8, "Preview workers must be in 1..8");
            Path source = PreviewWorker.absolute(batch, "scenario");
            Path project = PreviewWorker.absolute(batch, "projectRoot");
            String scenarioHash = PreviewBundleWriter.sha256(source);
            require(scenarioHash.equals(batch.get("scenarioSha256").getAsString()), "Frozen scenario changed");
            List<Task> tasks = tasks(batch, source, project, scenarioHash);
            Path data = PreviewWorker.absolute(batch, "dataDirectory");
            require(!data.equals(output) && !output.startsWith(data), "Shared data directory cannot contain the batch output");
            warmDisk = Files.exists(data, LinkOption.NOFOLLOW_LINKS);
            Files.createDirectories(data);
            ownedDirectory(data);
            Path lockPath = data.resolve("worker.lock");
            require(!Files.isSymbolicLink(lockPath), "Shared worker lock must not be redirected");
            channel = FileChannel.open(lockPath, StandardOpenOption.CREATE, StandardOpenOption.WRITE);
            lock = channel.tryLock();
            require(lock != null, "Another preview JVM owns this regional data directory");
            verifyOwnership(batch);

            PreviewScenario scenario;
            PreviewBiomes biomes;
            try (SourceInputInventory initialization = SourceInputInventory.start("preview-startup")) {
                SharedConstants.tryDetectVersion();
                Bootstrap.bootStrap();
                scenario = PreviewScenario.load(source, project);
                require(scenarioHash.equals(PreviewBundleWriter.sha256(source)), "Frozen scenario changed during resolution");
                ensureRuntimeConfiguration(data, scenario);
                TerrainServices.bootstrap(data);
                EarthGenConfig.setActiveMaxTerrainY(scenario.maxTerrainY());
                TerrainServices.syncEarthProfile(scenario.profile());
                PreviewWorker.verifyEffectiveProfile(scenario);
                biomes = PreviewWorker.biomesRequested(batch) ? PreviewBiomes.load(scenario.profile(),
                    scenario.requestedIntegration().equals("auto") ? BiomeIntegrationMode.AUTO : BiomeIntegrationMode.VANILLA) : null;
                startupInventory = initialization.toJson();
                PreviewBundleWriter.writeJson(output.resolve("startup-source-inventory.json"), startupInventory);
            }
            startupSeconds = PreviewWorker.elapsed(started);
            long working = System.nanoTime();
            for (Task task : tasks) {
                if (Thread.currentThread().isInterrupted()) throw new java.util.concurrent.CancellationException("Regional preview cancelled");
                verifyOwnership(batch);
                snapshots += executeTask(task, source, data, scenario, biomes, workers, batch);
                completed.add(task.request().get("id").getAsString());
            }
            workSeconds = PreviewWorker.elapsed(working);
            verifyOwnership(batch);
            require(scenarioHash.equals(PreviewBundleWriter.sha256(source)), "Frozen scenario changed during batch");
            JsonObject result = result(id, "complete", completed, started, startupSeconds, workSeconds, snapshots, warmDisk);
            result.add("startupSourceInventory", new PreviewBundleWriter(output).reference(output.resolve("startup-source-inventory.json")));
            PreviewBundleWriter.writeJson(output.resolve("batch-result.json"), result);
            return 0;
        } catch (Throwable failure) {
            System.err.println("Regional preview failed: " + failure);
            failure.printStackTrace(System.err);
            if (output != null) {
                try {
                    JsonObject result = result(id, "failed", completed, started, startupSeconds,
                        Math.max(workSeconds, PreviewWorker.elapsed(started) - startupSeconds), snapshots, warmDisk);
                    result.addProperty("error", failure.toString());
                    if (!Files.exists(output.resolve("batch-result.json"))) PreviewBundleWriter.writeJson(output.resolve("batch-result.json"), result);
                } catch (IOException unable) { System.err.println("Could not retain batch failure: " + unable); }
            }
            return 1;
        } finally {
            TerrainServices.shutdown();
            try { if (lock != null) lock.close(); } catch (IOException ignored) { }
            try { if (channel != null) channel.close(); } catch (IOException ignored) { }
        }
    }

    private static List<Task> tasks(JsonObject batch, Path source, Path project, String hash) throws IOException {
        JsonArray entries = batch.getAsJsonArray("tasks");
        require(entries != null && !entries.isEmpty() && entries.size() <= 4096, "Batch needs 1..4096 bounded tasks");
        List<Task> tasks = new ArrayList<>();
        HashSet<Path> outputs = new HashSet<>();
        HashSet<String> ids = new HashSet<>();
        for (var entry : entries) {
            Path path = PreviewWorker.absolute(entry.getAsJsonObject(), "request");
            JsonObject request = read(path);
            require(PreviewPlanes.exactInt(request, "schemaVersion") == 1
                && "preview-request".equals(request.get("kind").getAsString()), "Unsupported task request");
            require(source.equals(PreviewWorker.absolute(request, "scenario"))
                && project.equals(PreviewWorker.absolute(request, "projectRoot"))
                && hash.equals(request.get("scenarioSha256").getAsString())
                && java.util.Objects.equals(batch.get("layers"), request.get("layers"))
                && java.util.Objects.equals(batch.get("codeIdentity"), request.get("codeIdentity"))
                && PreviewWorker.absolute(batch, "dataDirectory").equals(PreviewWorker.absolute(request, "dataDirectory")),
                "Regional tasks must share the frozen scenario, profile, code, layers and runtime");
            require(!PreviewProvenance.requested(request), "Regional source provenance needs a separate bounded scene preview");
            String id = request.get("id").getAsString();
            require(!id.isBlank() && id.length() <= 160 && ids.add(id), "Task IDs must be unique and bounded");
            Path output = PreviewWorker.absolute(request, "output");
            ownedDirectory(output);
            require(outputs.add(output) && !Files.exists(output.resolve("worker-result.json"))
                && !Files.exists(output.resolve("task-started.json"))
                && !Files.exists(output.resolve("tiles")), "Task attempt must be fresh; refusing completed or partial payloads");
            PreviewPlanes planes = new PreviewPlanes(PreviewPlanes.Bounds.fromJson(request.getAsJsonObject("blockBounds")),
                PreviewPlanes.exactInt(request, "blocksPerPixel"), request.getAsJsonObject("globalGrid"), request.getAsJsonObject("sampleWindow"));
            require(planes.globalGrid != null, "Regional tasks require a global grid and sample window");
            PreviewWorker.biomesRequested(request);
            tasks.add(new Task(request, output));
        }
        return tasks;
    }

    private static int executeTask(Task task, Path source, Path data, PreviewScenario scenario,
                                    PreviewBiomes biomes, int workers, JsonObject batch) throws IOException {
        long started = System.nanoTime();
        String id = task.request().get("id").getAsString();
        Path output = task.output();
        PreviewPlanes planes = new PreviewPlanes(PreviewPlanes.Bounds.fromJson(task.request().getAsJsonObject("blockBounds")),
            PreviewPlanes.exactInt(task.request(), "blocksPerPixel"), task.request().getAsJsonObject("globalGrid"), task.request().getAsJsonObject("sampleWindow"));
        JsonObject components = new JsonObject();
        components.addProperty("sampling", "failed");
        components.addProperty("sourceQuality", "failed");
        components.addProperty("surfaceBiomes", biomes == null ? "not-requested" : "failed");
        components.addProperty("sourceProvenance", "not-requested");
        SourceInputInventory sources = SourceInputInventory.start("preview-generation");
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
            if (Files.exists(archived)) require(PreviewBundleWriter.sha256(archived).equals(task.request().get("scenarioSha256").getAsString()),
                "Archived task scenario changed");
            else PreviewBundleWriter.writeBytes(archived, Files.readAllBytes(source));
            PreviewBundleWriter.writeBytes(inputs.resolve("resolved-preset.json"), scenario.resolvedPresetBytes());
            JsonObject effective = PreviewBundleWriter.record("preview-effective-settings", id);
            effective.add("settings", scenario.effectiveSettings());
            effective.addProperty("capturedAt", Instant.now().toString());
            effective.addProperty("captures", "not-requested");
            effective.addProperty("minecraftExpectations", "not-requested");
            PreviewBundleWriter.writeJson(inputs.resolve("effective-settings.json"), effective);
            planes.sample(TerrainService::chunkViewAt, scenario.seaLevel(), workers);
            components.addProperty("sampling", "complete");
            if (biomes != null) {
                int before = biomes.quartCellsSampled();
                planes.sampleBiomes(biomes::idAt);
                planes.biomeQuartCellsSampled = biomes.quartCellsSampled() - before;
                components.addProperty("surfaceBiomes", "complete");
            }
            PreviewWorker.verifyEffectiveProfile(scenario);
            sources.close();
            double seconds = PreviewWorker.elapsed(started);
            JsonObject generation = PreviewWorker.archiveSourceInventory(output, id, sources, "preview-generation", seconds, "complete");
            JsonObject quality = PreviewWorker.sourceQuality(id, generation, null, null, seconds, 0, "complete");
            PreviewBundleWriter.writeJson(inputs.resolve("source-quality.json"), quality);
            JsonObject qualityReference = writer.reference(inputs.resolve("source-quality.json"));
            components.addProperty("sourceQuality", "complete");
            JsonObject inventory = PreviewWorker.inventory(output, data, scenario, id, task.request());
            if (biomes != null) inventory.add("surfaceBiomes", biomes.identity());
            inventory.add("sourceQuality", qualityReference.deepCopy());
            PreviewBundleWriter.writeJson(inputs.resolve("input-inventory.json"), inventory);
            JsonObject references = new JsonObject();
            references.add("scenario", writer.reference(archived));
            references.add("preset", writer.reference(inputs.resolve("resolved-preset.json")));
            references.add("effectiveSettings", writer.reference(inputs.resolve("effective-settings.json")));
            references.add("inventory", writer.reference(inputs.resolve("input-inventory.json")));
            verifyOwnership(batch);
            JsonObject receipt = writer.writeTile(planes, seconds, qualityReference);
            JsonObject result = PreviewBundleWriter.record("preview-worker-result", id);
            result.addProperty("status", "complete");
            result.add("tile", receipt);
            result.add("inputs", references);
            result.add("statistics", planes.statistics());
            result.add("sourceIoObservations", sourceIoObservations(sources.toJson()));
            result.addProperty("wallTimeSeconds", PreviewWorker.elapsed(started));
            result.addProperty("retainedBytes", PreviewWorker.retainedBytes(output));
            result.addProperty("worldCreated", false);
            result.add("components", components);
            PreviewBundleWriter.writeJson(output.resolve("worker-result.json"), result);
            return planes.snapshots;
        } catch (Throwable failure) {
            sources.close();
            try {
                JsonObject generation = PreviewWorker.archiveSourceInventory(output, id, sources, "preview-generation", PreviewWorker.elapsed(started), "partial");
                if (!Files.exists(output.resolve("inputs/source-quality.json"))) PreviewBundleWriter.writeJson(output.resolve("inputs/source-quality.json"),
                    PreviewWorker.sourceQuality(id, generation, null, null, PreviewWorker.elapsed(started), 0, "failed"));
            } catch (IOException unable) { failure.addSuppressed(unable); }
            PreviewWorker.writeFailure(output, id, started, failure.toString(), components);
            if (failure instanceof IOException exception) throw exception;
            if (failure instanceof RuntimeException exception) throw exception;
            if (failure instanceof Error error) throw error;
            throw new IOException("Regional tile failed", failure);
        } finally { sources.close(); }
    }

    private static JsonObject result(String id, String status, JsonArray completed, long started,
                                     double startup, double work, int snapshots, boolean warmDisk) {
        JsonObject result = PreviewBundleWriter.record("preview-batch-result", id);
        result.addProperty("status", status);
        result.add("completedTaskIds", completed.deepCopy());
        result.addProperty("worldCreated", false);
        result.addProperty("wallTimeSeconds", PreviewWorker.elapsed(started));
        result.addProperty("startupSeconds", startup);
        result.addProperty("steadyWorkSeconds", work);
        result.addProperty("snapshotsVisited", snapshots);
        result.addProperty("peakHeapBytes", ManagementFactory.getMemoryPoolMXBeans().stream()
            .filter(pool -> pool.getType() == MemoryType.HEAP && pool.getPeakUsage() != null)
            .mapToLong(pool -> pool.getPeakUsage().getUsed()).sum());
        result.addProperty("peakHeapPolicy", "Sum of JVM heap-pool peak usages; pool peaks need not coincide; excludes native memory and Gradle");
        result.addProperty("existingDiskCache", warmDisk);
        result.addProperty("snapshotConstructionCacheHits", "unavailable: production snapshot cache has no exposed counters; snapshotsVisited counts acquisitions");
        result.addProperty("downloadedBytes", "unavailable: the consumed-input observer records identities and origins, not wire transfers or retries; see per-task sourceIoObservations");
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
                        for (var version : record.getAsJsonArray("versions")) networkBytes += version.getAsJsonObject().get("bytes").getAsLong();
                    }
                    default -> { }
                }
            }
        }
        counts.addProperty("memoryHitKeys", memory);
        counts.addProperty("diskHitKeys", disk);
        counts.addProperty("networkKeys", network);
        counts.addProperty("networkEncodedBytesObserved", networkBytes);
        counts.addProperty("policy", "Distinct consumed source keys by observed origin; a key may appear in several origins. Network bytes sum observed versions for keys having network origin, not wire/download totals or request counts.");
        return counts;
    }

    static void ensureRuntimeConfiguration(Path data, PreviewScenario scenario) throws IOException {
        Path config = data.resolve("config").resolve(TerrariumRuntimeConfig.FILE_NAME);
        Files.createDirectories(config.getParent());
        ownedDirectory(config.getParent());
        byte[] expected = PreviewWorker.runtimeConfiguration(scenario);
        if (Files.exists(config, LinkOption.NOFOLLOW_LINKS)) {
            require(config.toRealPath().equals(config.toAbsolutePath().normalize())
                && Arrays.equals(expected, Files.readAllBytes(config)), "Regional runtime configuration changed; use a new plan");
        } else PreviewBundleWriter.writeBytes(config, expected);
    }

    static void verifyOwnership(JsonObject batch) throws IOException {
        JsonObject ownership = batch.getAsJsonObject("ownership");
        require(ownership != null, "Regional batch requires its controller ownership fence");
        Path path = PreviewWorker.absolute(ownership, "path");
        String token = ownership.get("token").getAsString();
        require(!token.isBlank() && token.length() <= 160, "Regional ownership token must be nonblank and bounded");
        require(Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS) && path.toRealPath().equals(path),
            "Regional controller ownership fence is absent or redirected");
        JsonObject current = read(path);
        require(current.has("token") && token.equals(current.get("token").getAsString()),
            "Regional controller ownership changed; refusing an orphaned JVM launch");
        long processId;
        try { processId = current.get("processId").getAsBigDecimal().longValueExact(); }
        catch (RuntimeException invalid) { throw new IllegalArgumentException("Regional ownership requires an exact controller process ID", invalid); }
        require(processId > 0 && ProcessHandle.of(processId).map(ProcessHandle::isAlive).orElse(false),
            "Regional controller exited; refusing an orphaned JVM launch");
    }

    private static JsonObject read(Path path) throws IOException {
        return JsonParser.parseString(Files.readString(path, StandardCharsets.UTF_8)).getAsJsonObject();
    }

    private static void ownedDirectory(Path path) throws IOException {
        require(Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS) && path.toRealPath().equals(path),
            "Preview requires an existing owned directory without redirected parents: " + path);
    }

    private static void require(boolean condition, String message) {
        if (!condition) throw new IllegalArgumentException(message);
    }
}
