package com.github.intplex.visualtest;

import com.github.intplex.TerrariumExpanded;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import net.fabricmc.loader.api.FabricLoader;
import net.fabricmc.loader.api.ModContainer;
import net.fabricmc.loader.api.metadata.CustomValue;
import net.fabricmc.loader.api.metadata.ModOrigin;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;

import javax.imageio.ImageIO;

/** Content fingerprints; a file being inventoried does not assert that its owning stage passed. */
final class RegionArtifacts {
    private RegionArtifacts() {}

    static JsonArray inventory(Path run) throws IOException {
        return inventory(run, new JsonObject());
    }

    /**
     * Semantic readiness is inherited from the owning observation, never inferred from file
     * presence.
     */
    static JsonArray inventory(Path run, JsonObject manifest) throws IOException {
        JsonArray result = new JsonArray();
        try (var walk = Files.walk(run)) {
            for (Path file :
                    walk.filter(path -> Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS))
                            .filter(path -> included(relative(run, path)))
                            .sorted(Comparator.comparing(path -> relative(run, path)))
                            .toList()) {
                String name = relative(run, file);
                JsonObject artifact = new JsonObject();
                artifact.addProperty("path", name);
                artifact.addProperty("role", role(name));
                artifact.addProperty("sha256", FoundationFiles.sha256(file));
                artifact.addProperty("bytes", Files.size(file));
                artifact.addProperty("complete", true);
                artifact.addProperty(
                        "completeness",
                        "file present and hashed; owning stage records semantic readiness");
                artifact.addProperty("samplePolicyVersion", "retained-file-sha256-v1");
                artifact.addProperty("required", required(name));
                decorate(run, file, name, artifact, manifest);
                result.add(artifact);
            }
        }
        return result;
    }

    private static void decorate(
            Path run, Path file, String name, JsonObject artifact, JsonObject manifest)
            throws IOException {
        if (name.equals("data/structures.json")
                && (manifest.has("verification")
                        || Files.exists(run.resolve("verification-request.json")))) {
            decorateVerifiedStructures(run, file, artifact, manifest);
            return;
        }
        boolean png = name.endsWith(".png");
        boolean regional =
                name.startsWith("images/") || (name.startsWith("data/cave-slices/") && png);
        if (png) {
            java.awt.image.BufferedImage image = null;
            try {
                image = ImageIO.read(file.toFile());
            } catch (IOException decodeFailure) {
                artifact.addProperty("decodeFailure", decodeFailure.toString());
            }
            if (image == null) {
                artifact.addProperty("complete", false);
                artifact.addProperty("completeness", "PNG failed to decode");
            } else {
                artifact.addProperty("width", image.getWidth());
                artifact.addProperty("height", image.getHeight());
                artifact.addProperty("imageEncoding", "lossless PNG");
            }
        }
        JsonObject owner = null;
        if (name.equals("images/renderer-calibration.png")
                || name.equals("data/renderer-calibration.json")) {
            JsonObject calibration = object(manifest, "rendererCalibration");
            artifact.addProperty("role", "synthetic-renderer-calibration-outside-scored-interior");
            artifact.addProperty("required", true);
            artifact.addProperty("owningStage", "squaremap");
            artifact.addProperty(
                    "samplePolicyVersion",
                    value(calibration, "samplePolicyVersion", "squaremap-material-calibration-v1"));
            JsonObject calibrationBounds = object(calibration, "bounds");
            if (calibrationBounds == null) {
                calibrationBounds = object(calibration, "fixtureBounds");
            }
            if (calibrationBounds != null) {
                artifact.add("blockBounds", calibrationBounds.deepCopy());
            }
            artifact.addProperty(
                    "coordinateMapping",
                    "pixel(u,v)=(fixtureMinX+u,fixtureMinZ+v); synthetic swatches outside scored terrain");
            if (calibration == null
                    || !"complete".equals(value(calibration, "status", "incomplete"))
                    || calibrationBounds == null) {
                artifact.addProperty("complete", false);
                artifact.addProperty("completeness", "Renderer calibration was not completed");
            } else if (png
                    && artifact.has("width")
                    && (artifact.get("width").getAsInt()
                                    != calibrationBounds.get("maxXExclusive").getAsInt()
                                            - calibrationBounds.get("minX").getAsInt()
                            || artifact.get("height").getAsInt()
                                    != calibrationBounds.get("maxZExclusive").getAsInt()
                                            - calibrationBounds.get("minZ").getAsInt())) {
                artifact.addProperty("complete", false);
                artifact.addProperty(
                        "completeness",
                        "Calibration PNG dimensions differ from its own fixture bounds");
            }
            return;
        }
        if (name.equals("images/surface.png")) {
            owner = object(manifest, "squaremap");
            artifact.addProperty(
                    "samplePolicyVersion",
                    name.endsWith("chunk-grid.png")
                            ? "north-up-chunk-grid-v1"
                            : "squaremap-1.3.12-full-detail-v1");
            artifact.addProperty("owningStage", "squaremap");
        } else if (name.startsWith("data/source-archive/")) {
            owner = object(manifest, "sourceArchive");
            artifact.addProperty("owningStage", "source-retention");
            artifact.addProperty("samplePolicyVersion", "bounded-conservative-source-archive-v1");
        } else if (regional || name.startsWith("data/")) {
            owner = object(manifest, "diagnostics");
            artifact.addProperty("owningStage", "extraction");
            artifact.addProperty(
                    "samplePolicyVersion",
                    value(owner, "extractionPolicyVersion", "generated-columns-v1"));
        }
        if (name.startsWith("data/") && !name.startsWith("data/source-archive/")) {
            JsonObject bounds = object(object(manifest, "region"), "interior");
            if (bounds != null) {
                artifact.add("blockBounds", bounds.deepCopy());
            }
            if (name.startsWith("data/vertical-section")) {
                JsonObject policies = object(object(manifest, "diagnostics"), "policies");
                if (policies != null) {
                    JsonObject section = new JsonObject();
                    for (String key :
                            List.of(
                                    "sectionAxis",
                                    "sectionZ",
                                    "sectionMinX",
                                    "sectionMaxXExclusive",
                                    "sectionMinY",
                                    "sectionMaxYExclusive",
                                    "sectionPixel")) {
                        if (policies.has(key)) {
                            section.add(key, policies.get(key));
                        }
                    }
                    artifact.add("section", section);
                }
            }
        }
        if (name.equals("images/chunk-grid.png")) {
            artifact.addProperty("samplePolicyVersion", "north-up-chunk-grid-v1");
        }
        if (regional) {
            JsonObject bounds = object(object(manifest, "region"), "interior");
            if (bounds != null) {
                artifact.add("blockBounds", bounds.deepCopy());
            }
            artifact.addProperty(
                    "coordinateMapping", "pixel(u,v)=(minX+u,minZ+v); +X east; +Z south; north up");
            artifact.addProperty("sampleScaleBlocksPerPixel", 1);
            if (name.endsWith("chunk-grid.png")) {
                artifact.addProperty("presentationOverlay", true);
            }
            if (bounds != null && artifact.has("width") && bounds.has("width")) {
                int expectedWidth = bounds.get("width").getAsInt();
                int expectedHeight =
                        bounds.has("depth")
                                ? bounds.get("depth").getAsInt()
                                : bounds.get("maxZExclusive").getAsInt()
                                        - bounds.get("minZ").getAsInt();
                if (artifact.get("width").getAsInt() != expectedWidth
                        || artifact.get("height").getAsInt() != expectedHeight) {
                    artifact.addProperty("complete", false);
                    artifact.addProperty(
                            "completeness",
                            "Decoded dimensions do not match the one-pixel-per-column interior bounds");
                }
            }
        }
        if (name.startsWith("captures/attempts/") && png) {
            decorateRejectedCapture(run, name, artifact);
            return;
        }
        if (name.startsWith("captures/")) {
            String jsonName = png ? name.substring(0, name.length() - 4) + ".json" : name;
            JsonObject capture = readObject(run.resolve(jsonName));
            artifact.addProperty("samplePolicyVersion", "official-fabric-framebuffer-v1");
            artifact.addProperty("owningStage", "capture");
            if (capture != null) {
                for (String key :
                        List.of(
                                "pose",
                                "serverTick",
                                "readiness",
                                "downloadWaitTicks",
                                "renderWaitTicks",
                                "requested")) {
                    if (capture.has(key)) {
                        artifact.add(key, capture.get(key).deepCopy());
                    }
                }
                if (png && !"complete".equals(value(capture, "status", "incomplete"))) {
                    artifact.addProperty("complete", false);
                    artifact.addProperty(
                            "completeness",
                            "Capture metadata does not declare completed readiness");
                }
                if (png
                        && ((capture.has("sha256")
                                        && !capture.get("sha256").equals(artifact.get("sha256")))
                                || (capture.has("width")
                                        && !capture.get("width").equals(artifact.get("width")))
                                || (capture.has("height")
                                        && !capture.get("height")
                                                .equals(artifact.get("height"))))) {
                    artifact.addProperty("complete", false);
                    artifact.addProperty(
                            "completeness",
                            "Capture bytes or dimensions differ from the verified capture record");
                }
            } else if (png) {
                artifact.addProperty("complete", false);
                artifact.addProperty(
                        "completeness", "Capture readiness metadata is missing or unreadable");
            }
        }
        if (owner != null) {
            for (String key :
                    List.of(
                            "snapshotTick",
                            "snapshotGameTime",
                            "extractionPolicyVersion",
                            "paletteVersion",
                            "status")) {
                if (owner.has(key)) {
                    artifact.add(
                            key.equals("status") ? "stageStatus" : key, owner.get(key).deepCopy());
                }
            }
            boolean explicitIncomplete =
                    owner.has("complete") && !owner.get("complete").getAsBoolean();
            if (explicitIncomplete
                    || (owner.has("status")
                            && !List.of("complete", "passed")
                                    .contains(value(owner, "status", "")))) {
                artifact.addProperty("complete", false);
                artifact.addProperty(
                        "completeness",
                        "Owning observation is incomplete; retained partial evidence");
            } else if (artifact.get("complete").getAsBoolean()) {
                artifact.addProperty(
                        "completeness",
                        "Decoded/hashed artifact; owning observation metadata retained");
            }
        } else if (regional || name.startsWith("data/")) {
            artifact.addProperty("complete", false);
            artifact.addProperty(
                    "completeness", "Retained file has no owning observation completion metadata");
        }
    }

    /** Only this exact probe-owned path may replace the ordinary extraction owner. */
    private static void decorateVerifiedStructures(
            Path run, Path file, JsonObject artifact, JsonObject manifest) throws IOException {
        artifact.addProperty("owningStage", "verification");
        artifact.addProperty("samplePolicyVersion", StructuresDiagnostics.POLICY);
        artifact.addProperty("complete", false);
        artifact.addProperty(
                "completeness", "Structure verification ownership is missing or inconsistent");
        try {
            JsonObject request = readObject(run.resolve("verification-request.json"));
            JsonObject receipt = readObject(run.resolve("verification-observations.json"));
            JsonObject link = object(manifest, "verification"), document = readObject(file);
            if (request == null
                    || receipt == null
                    || link == null
                    || document == null
                    || !"verification-observations.json".equals(value(link, "path", ""))
                    || !FoundationFiles.sha256(run.resolve("verification-observations.json"))
                            .equals(value(link, "sha256", ""))
                    || !FoundationFiles.sha256(run.resolve("verification-request.json"))
                            .equals(value(receipt, "requestSha256", ""))
                    || !"minecraft-verification-request".equals(value(request, "kind", ""))
                    || !"minecraft-verification-observations".equals(value(receipt, "kind", ""))
                    || request.get("schemaVersion").getAsBigDecimal().intValueExact() != 1
                    || receipt.get("schemaVersion").getAsBigDecimal().intValueExact() != 1
                    || document.get("schemaVersion").getAsBigDecimal().intValueExact() != 1
                    || !request.get("id").equals(receipt.get("id"))
                    || !manifest.get("runId").equals(receipt.get("runId"))) {
                return;
            }
            int selected = 0;
            for (var probe : request.getAsJsonArray("probes")) {
                if ("structures".equals(probe.getAsString())) {
                    selected++;
                }
            }
            if (selected != 1) {
                return;
            }
            JsonObject outcome = object(object(receipt, "probes"), "structures");
            JsonObject evidence = object(outcome, "evidence"),
                    startRecords = object(evidence, "startRecords");
            if (outcome == null
                    || evidence == null
                    || startRecords == null
                    || !"complete".equals(value(outcome, "status", ""))
                    || !"structures-evidence".equals(value(evidence, "kind", ""))
                    || !StructuresDiagnostics.POLICY.equals(value(evidence, "policyVersion", ""))
                    || evidence.get("schemaVersion").getAsBigDecimal().intValueExact() != 1
                    || !"data/structures.json".equals(value(startRecords, "path", ""))
                    || !artifact.get("sha256").equals(startRecords.get("sha256"))
                    || startRecords.get("bytes").getAsBigDecimal().longValueExact()
                            != Files.size(file)
                    || !request.get("structures")
                            .equals(object(evidence, "generation").get("requested"))) {
                return;
            }
            for (JsonObject clock : List.of(link, receipt, outcome, evidence, document)) {
                if (!"server-post-tick-after-full-v1".equals(value(clock, "phase", ""))
                        || !receipt.get("tick").equals(clock.get("tick"))
                        || !receipt.get("gameTime").equals(clock.get("gameTime"))) {
                    return;
                }
            }
            if (!receipt.get("status").equals(link.get("status"))) {
                return;
            }
            for (String key :
                    List.of("policyVersion", "blockBounds", "surveyedFootprint", "generation")) {
                if (!evidence.get(key).equals(document.get(key))) {
                    return;
                }
            }
            JsonObject scored = object(object(manifest, "region"), "interior");
            JsonObject bounds = object(evidence, "blockBounds");
            if (scored == null
                    || bounds == null
                    || !bounds.equals(request.get("blockBounds"))
                    || !bounds.equals(receipt.get("blockBounds"))) {
                return;
            }
            for (String key : List.of("minX", "minZ", "maxXExclusive", "maxZExclusive")) {
                if (!bounds.get(key).equals(scored.get(key))) {
                    return;
                }
            }
            artifact.add("blockBounds", bounds.deepCopy());
            artifact.add("snapshotTick", receipt.get("tick"));
            artifact.add("snapshotGameTime", receipt.get("gameTime"));
            artifact.addProperty("phase", "server-post-tick-after-full-v1");
            artifact.addProperty("stageStatus", "complete");
            artifact.addProperty("complete", true);
            artifact.addProperty(
                    "completeness",
                    "Start records verified against the requested structure observer and pinned common-clock receipt");
        } catch (RuntimeException malformed) {
            // A malformed verification record never falls back to an unrelated extraction owner.
        }
    }

    /** Rejected retry frames are retained context; only the selected capture is required. */
    private static void decorateRejectedCapture(Path run, String name, JsonObject artifact)
            throws IOException {
        artifact.addProperty("role", "rejected-minecraft-framebuffer");
        artifact.addProperty("owningStage", "capture");
        artifact.addProperty("samplePolicyVersion", "official-fabric-framebuffer-v1");
        artifact.addProperty("selected", false);
        String filename = name.substring("captures/attempts/".length());
        int suffix = filename.lastIndexOf("-attempt-");
        JsonObject capture =
                suffix > 0
                        ? readObject(
                                run.resolve("captures/" + filename.substring(0, suffix) + ".json"))
                        : null;
        if (capture != null && capture.has("attempts") && capture.get("attempts").isJsonArray()) {
            for (JsonElement element : capture.getAsJsonArray("attempts")) {
                if (!element.isJsonObject()) {
                    continue;
                }
                JsonObject attempt = element.getAsJsonObject();
                if (!name.substring("captures/".length()).equals(value(attempt, "path", ""))) {
                    continue;
                }
                artifact.add("attempt", attempt.deepCopy());
                artifact.addProperty(
                        "captureMetadata", "captures/" + filename.substring(0, suffix) + ".json");
                if (!attempt.has("sha256")
                        || !attempt.get("sha256").equals(artifact.get("sha256"))) {
                    artifact.addProperty("complete", false);
                    artifact.addProperty(
                            "completeness",
                            "Rejected capture bytes differ from their owning attempt record");
                } else if (artifact.get("complete").getAsBoolean()) {
                    artifact.addProperty(
                            "completeness",
                            "Rejected retry frame retained and verified against its owning capture attempt");
                }
                return;
            }
        }
        artifact.addProperty("complete", false);
        artifact.addProperty(
                "completeness",
                "Rejected retry frame retained without matching owning capture attempt metadata");
    }

    private static boolean required(String name) {
        return List.of(
                                "scenario.json",
                                "report.html",
                                "configuration/resolved-earth-preset.json",
                                "configuration/source-identity.json",
                                "configuration/squaremap/config.yml",
                                "configuration/squaremap/render.json",
                                "data/columns.json.gz",
                                "data/biome-palette.json",
                                "data/structures.json",
                                "data/diagnostics.json",
                                "data/vertical-section.png",
                                "data/vertical-section.bin")
                        .contains(name)
                || (name.startsWith("captures/") && !name.startsWith("captures/attempts/"))
                || name.startsWith("data/cave-slices/")
                || (name.startsWith("images/")
                        && !name.contains("comparison")
                        && !name.contains("baseline")
                        && !name.contains("current"));
    }

    private static JsonObject object(JsonObject source, String key) {
        return source != null && source.has(key) && source.get(key).isJsonObject()
                ? source.getAsJsonObject(key)
                : null;
    }

    private static String value(JsonObject source, String key, String fallback) {
        return source != null && source.has(key) && source.get(key).isJsonPrimitive()
                ? source.get(key).getAsString()
                : fallback;
    }

    private static JsonObject readObject(Path file) throws IOException {
        if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) {
            return null;
        }
        try {
            JsonElement value = JsonParser.parseString(Files.readString(file));
            return value.isJsonObject() ? value.getAsJsonObject() : null;
        } catch (RuntimeException invalid) {
            return null;
        }
    }

    /** These are the bundled bytes visible to the actual loaded Terrarium code. */
    static JsonArray resourceFingerprints() throws IOException {
        JsonArray result = new JsonArray();
        for (String resource :
                List.of(
                        "data/terrarium_expanded/ecoregions/color_biome_map.csv",
                        "data/terrarium_expanded/terrain/bad_tile_recovery.geojson",
                        "data/terrarium_expanded/ocean/woa23_sst_1deg_surface_annual_1991_2020.i16le",
                        "data/terrarium_expanded/ocean/woa23_sst_1deg_surface_annual_1991_2020.json")) {
            try (var input = TerrariumExpanded.class.getResourceAsStream("/" + resource)) {
                if (input == null) {
                    throw new IOException(
                            "Missing production mapping/recovery resource: " + resource);
                }
                MessageDigest hash = digest();
                long bytes = 0;
                byte[] buffer = new byte[65536];
                for (int count; (count = input.read(buffer)) != -1; ) {
                    hash.update(buffer, 0, count);
                    bytes += count;
                }
                JsonObject item = new JsonObject();
                item.addProperty("path", resource);
                item.addProperty("source", "loaded Terrarium classpath bundled resource");
                item.addProperty("sha256", HexFormat.of().formatHex(hash.digest()));
                item.addProperty("bytes", bytes);
                result.add(item);
            }
        }
        return result;
    }

    /** Records original installation artifacts and the loader's actual runtime roots separately. */
    static JsonArray runtimeHashes() throws IOException {
        JsonArray result = new JsonArray();
        Map<Path, JsonObject> memoized = new HashMap<>();
        FabricLoader loader = FabricLoader.getInstance();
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
            throw new IOException(
                    "Could not identify loaded Terrarium common code for generated-mod normalization",
                    failure);
        }
        for (ModContainer mod :
                loader.getAllMods().stream()
                        .sorted(Comparator.comparing(container -> container.getMetadata().getId()))
                        .toList()) {
            JsonObject item = new JsonObject();
            item.addProperty("id", mod.getMetadata().getId());
            item.addProperty("version", mod.getMetadata().getVersion().getFriendlyString());
            ModOrigin origin = mod.getOrigin();
            item.addProperty("origin_kind", origin.getKind().name());
            JsonArray origins = new JsonArray();
            if (origin.getKind() == ModOrigin.Kind.PATH) {
                for (Path path : origin.getPaths()) {
                    origins.add(memoized(path, memoized));
                }
            } else if (origin.getKind() == ModOrigin.Kind.NESTED) {
                item.addProperty("parent_mod", origin.getParentModId());
                item.addProperty("parent_sub_location", origin.getParentSubLocation());
            }
            item.add("original_artifacts", origins);
            JsonArray roots = new JsonArray();
            for (Path root : mod.getRootPaths()) {
                roots.add(memoized(root, memoized));
            }
            item.add("runtime_roots", roots);
            boolean generatedCommon = isGeneratedCommon(loader, mod, commonCodeSource);
            item.addProperty(
                    "canonical_id",
                    generatedCommon ? "terrarium-common-development" : mod.getMetadata().getId());
            if (generatedCommon) {
                item.addProperty("code_resources_sha256", codeResourcesSha256(mod.getRootPaths()));
                item.addProperty(
                        "code_resources_hash_algorithm",
                        "terrarium-code-resources-sha256-v1: ordered runtime roots; sorted relative paths, sizes and file hashes; excludes each root's generated fabric.mod.json only");
                item.addProperty(
                        "normalization_reason",
                        "Loom generated common development container; marker and loaded common-code origin verified; raw artifacts and runtime root hashes remain above");
            }
            item.addProperty("runtime_bytes_available", !roots.isEmpty());
            if (roots.isEmpty()) {
                item.addProperty(
                        "unavailable_reason",
                        "loader exposes no roots for this built-in or synthetic mod");
            }
            result.add(item);
        }
        return result;
    }

    private static boolean isGeneratedCommon(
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

    /** Only the verified Loom-generated container uses this additional comparison fingerprint. */
    static String codeResourcesSha256(List<Path> roots) throws IOException {
        MessageDigest hash = digest();
        hash.update("terrarium-code-resources-sha256-v1\0".getBytes(StandardCharsets.UTF_8));
        for (int index = 0; index < roots.size(); index++) {
            Path root = roots.get(index);
            if (!Files.isDirectory(root, LinkOption.NOFOLLOW_LINKS)) {
                throw new IOException("Generated mod runtime root is not a directory: " + root);
            }
            hash.update((index + "\0").getBytes(StandardCharsets.UTF_8));
            try (var walk = Files.walk(root)) {
                for (Path file :
                        walk.filter(entry -> Files.isRegularFile(entry, LinkOption.NOFOLLOW_LINKS))
                                .filter(entry -> !relative(root, entry).equals("fabric.mod.json"))
                                .sorted(Comparator.comparing(entry -> relative(root, entry)))
                                .toList()) {
                    String entry =
                            relative(root, file)
                                    + "\0"
                                    + Files.size(file)
                                    + "\0"
                                    + FoundationFiles.sha256(file)
                                    + "\0";
                    hash.update(entry.getBytes(StandardCharsets.UTF_8));
                }
            }
            hash.update((byte) 0);
        }
        return HexFormat.of().formatHex(hash.digest());
    }

    private static JsonObject memoized(Path path, Map<Path, JsonObject> cache) throws IOException {
        JsonObject value = cache.get(path);
        if (value == null) {
            value = fingerprint(path);
            cache.put(path, value);
        }
        return value.deepCopy();
    }

    /**
     * Directory protocol is independent of absolute path, file timestamps and filesystem
     * enumeration order.
     */
    static JsonObject fingerprint(Path path) throws IOException {
        JsonObject result = new JsonObject();
        result.addProperty("path", path.toUri().toString());
        if (Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) {
            result.addProperty("kind", "file");
            result.addProperty("sha256", FoundationFiles.sha256(path));
            result.addProperty("bytes", Files.size(path));
            return result;
        }
        if (!Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS)) {
            throw new IOException("Cannot fingerprint mod artifact: " + path);
        }
        MessageDigest tree = digest();
        tree.update("terrarium-tree-sha256-v1\0".getBytes(StandardCharsets.UTF_8));
        long bytes = 0;
        int count = 0;
        try (var walk = Files.walk(path)) {
            for (Path file :
                    walk.filter(entry -> Files.isRegularFile(entry, LinkOption.NOFOLLOW_LINKS))
                            .sorted(Comparator.comparing(entry -> relative(path, entry)))
                            .toList()) {
                long length = Files.size(file);
                String entry =
                        relative(path, file)
                                + "\0"
                                + length
                                + "\0"
                                + FoundationFiles.sha256(file)
                                + "\0";
                tree.update(entry.getBytes(StandardCharsets.UTF_8));
                bytes += length;
                count++;
            }
        }
        result.addProperty("kind", "directory-tree");
        result.addProperty(
                "algorithm",
                "terrarium-tree-sha256-v1: sorted(relative UTF-8 path, NUL, decimal size, NUL, file SHA-256 hex, NUL)");
        result.addProperty("sha256", HexFormat.of().formatHex(tree.digest()));
        result.addProperty("bytes", bytes);
        result.addProperty("files", count);
        return result;
    }

    private static boolean included(String name) {
        return !name.startsWith("runtime/")
                && !name.equals("manifest.json")
                && !name.equals("results.json")
                && !name.endsWith(".partial");
    }

    private static String role(String name) {
        if (name.equals("report.html")) {
            return "offline-review-report";
        }
        if (name.startsWith("images/")) {
            return name.endsWith("chunk-grid.png") || name.endsWith("structure-starts.png")
                    ? "regional-presentation-overlay"
                    : "regional-lossless-raster";
        }
        if (name.startsWith("data/")) {
            return name.endsWith(".png")
                    ? "generated-cave-raster"
                    : "lossless-generated-measurements";
        }
        if (name.startsWith("captures/")) {
            return name.endsWith(".png") ? "minecraft-framebuffer" : "capture-metadata";
        }
        if (name.startsWith("configuration/squaremap/")) {
            return "effective-squaremap-configuration";
        }
        if (name.startsWith("configuration/")) {
            return "player-configuration";
        }
        if (name.startsWith("logs/") || name.startsWith("crash-reports/")) {
            return "runtime-log";
        }
        if (name.equals("scenario.json")) {
            return "validated-scenario-request";
        }
        if (name.contains("coverage") || name.contains("catalogue")) {
            return "coverage-ledger";
        }
        if (name.startsWith("cache-")) {
            return "conservative-cache-snapshot";
        }
        return "run-evidence";
    }

    private static String relative(Path root, Path file) {
        return root.relativize(file).toString().replace('\\', '/');
    }

    private static MessageDigest digest() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }
}
