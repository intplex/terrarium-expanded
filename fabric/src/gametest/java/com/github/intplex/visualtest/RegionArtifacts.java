package com.github.intplex.visualtest;

import com.github.intplex.TerrariumExpanded;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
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
import net.fabricmc.loader.api.FabricLoader;
import net.fabricmc.loader.api.ModContainer;
import net.fabricmc.loader.api.metadata.CustomValue;
import net.fabricmc.loader.api.metadata.ModOrigin;

/** Content fingerprints; a file being inventoried does not assert that its owning stage passed. */
final class RegionArtifacts {
    private RegionArtifacts() { }

    static JsonArray inventory(Path run) throws IOException {
        JsonArray result = new JsonArray();
        try (var walk = Files.walk(run)) {
            for (Path file : walk.filter(path -> Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS))
                    .filter(path -> included(relative(run, path)))
                    .sorted(Comparator.comparing(path -> relative(run, path))).toList()) {
                String name = relative(run, file);
                JsonObject artifact = new JsonObject();
                artifact.addProperty("path", name);
                artifact.addProperty("role", role(name));
                artifact.addProperty("sha256", FoundationFiles.sha256(file));
                artifact.addProperty("bytes", Files.size(file));
                artifact.addProperty("complete", true);
                artifact.addProperty("completeness", "file present and hashed; owning stage records semantic readiness");
                result.add(artifact);
            }
        }
        return result;
    }

    /** These are the bundled bytes visible to the actual loaded Terrarium code. */
    static JsonArray resourceFingerprints() throws IOException {
        JsonArray result = new JsonArray();
        for (String resource : List.of(
                "data/terrarium_expanded/ecoregions/color_biome_map.csv",
                "data/terrarium_expanded/terrain/bad_tile_recovery.geojson",
                "data/terrarium_expanded/ocean/woa23_sst_1deg_surface_annual_1991_2020.i16le",
                "data/terrarium_expanded/ocean/woa23_sst_1deg_surface_annual_1991_2020.json")) {
            try (var input = TerrariumExpanded.class.getResourceAsStream("/" + resource)) {
                if (input == null) throw new IOException("Missing production mapping/recovery resource: " + resource);
                MessageDigest hash = digest();
                long bytes = 0;
                byte[] buffer = new byte[65536];
                for (int count; (count = input.read(buffer)) != -1;) {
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
            commonCodeSource = Path.of(TerrariumExpanded.class.getProtectionDomain().getCodeSource().getLocation().toURI()).toRealPath();
        } catch (java.net.URISyntaxException failure) {
            throw new IOException("Could not identify loaded Terrarium common code for generated-mod normalization", failure);
        }
        for (ModContainer mod : loader.getAllMods().stream()
                .sorted(Comparator.comparing(container -> container.getMetadata().getId())).toList()) {
            JsonObject item = new JsonObject();
            item.addProperty("id", mod.getMetadata().getId());
            item.addProperty("version", mod.getMetadata().getVersion().getFriendlyString());
            ModOrigin origin = mod.getOrigin();
            item.addProperty("origin_kind", origin.getKind().name());
            JsonArray origins = new JsonArray();
            if (origin.getKind() == ModOrigin.Kind.PATH) {
                for (Path path : origin.getPaths()) origins.add(memoized(path, memoized));
            } else if (origin.getKind() == ModOrigin.Kind.NESTED) {
                item.addProperty("parent_mod", origin.getParentModId());
                item.addProperty("parent_sub_location", origin.getParentSubLocation());
            }
            item.add("original_artifacts", origins);
            JsonArray roots = new JsonArray();
            for (Path root : mod.getRootPaths()) roots.add(memoized(root, memoized));
            item.add("runtime_roots", roots);
            boolean generatedCommon = isGeneratedCommon(loader, mod, commonCodeSource);
            item.addProperty("canonical_id", generatedCommon ? "terrarium-common-development" : mod.getMetadata().getId());
            if (generatedCommon) {
                item.addProperty("code_resources_sha256", codeResourcesSha256(mod.getRootPaths()));
                item.addProperty("code_resources_hash_algorithm", "terrarium-code-resources-sha256-v1: ordered runtime roots; sorted relative paths, sizes and file hashes; excludes each root's generated fabric.mod.json only");
                item.addProperty("normalization_reason", "Loom generated common development container; marker and loaded common-code origin verified; raw artifacts and runtime root hashes remain above");
            }
            item.addProperty("runtime_bytes_available", !roots.isEmpty());
            if (roots.isEmpty()) item.addProperty("unavailable_reason", "loader exposes no roots for this built-in or synthetic mod");
            result.add(item);
        }
        return result;
    }

    private static boolean isGeneratedCommon(FabricLoader loader, ModContainer mod, Path commonCodeSource) throws IOException {
        CustomValue marker = mod.getMetadata().getCustomValue("fabric-loom:generated");
        if (!loader.isDevelopmentEnvironment() || marker == null || marker.getType() != CustomValue.CvType.BOOLEAN
                || !marker.getAsBoolean() || mod.getOrigin().getKind() != ModOrigin.Kind.PATH) return false;
        for (Path origin : mod.getOrigin().getPaths()) {
            if (origin.toRealPath().equals(commonCodeSource)) return true;
        }
        return false;
    }

    /** Only the verified Loom-generated container uses this additional comparison fingerprint. */
    static String codeResourcesSha256(List<Path> roots) throws IOException {
        MessageDigest hash = digest();
        hash.update("terrarium-code-resources-sha256-v1\0".getBytes(StandardCharsets.UTF_8));
        for (int index = 0; index < roots.size(); index++) {
            Path root = roots.get(index);
            if (!Files.isDirectory(root, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Generated mod runtime root is not a directory: " + root);
            hash.update((index + "\0").getBytes(StandardCharsets.UTF_8));
            try (var walk = Files.walk(root)) {
                for (Path file : walk.filter(entry -> Files.isRegularFile(entry, LinkOption.NOFOLLOW_LINKS))
                        .filter(entry -> !relative(root, entry).equals("fabric.mod.json"))
                        .sorted(Comparator.comparing(entry -> relative(root, entry))).toList()) {
                    String entry = relative(root, file) + "\0" + Files.size(file) + "\0" + FoundationFiles.sha256(file) + "\0";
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

    /** Directory protocol is independent of absolute path, file timestamps and filesystem enumeration order. */
    static JsonObject fingerprint(Path path) throws IOException {
        JsonObject result = new JsonObject();
        result.addProperty("path", path.toUri().toString());
        if (Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) {
            result.addProperty("kind", "file");
            result.addProperty("sha256", FoundationFiles.sha256(path));
            result.addProperty("bytes", Files.size(path));
            return result;
        }
        if (!Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Cannot fingerprint mod artifact: " + path);
        MessageDigest tree = digest();
        tree.update("terrarium-tree-sha256-v1\0".getBytes(StandardCharsets.UTF_8));
        long bytes = 0;
        int count = 0;
        try (var walk = Files.walk(path)) {
            for (Path file : walk.filter(entry -> Files.isRegularFile(entry, LinkOption.NOFOLLOW_LINKS))
                    .sorted(Comparator.comparing(entry -> relative(path, entry))).toList()) {
                long length = Files.size(file);
                String entry = relative(path, file) + "\0" + length + "\0" + FoundationFiles.sha256(file) + "\0";
                tree.update(entry.getBytes(StandardCharsets.UTF_8));
                bytes += length;
                count++;
            }
        }
        result.addProperty("kind", "directory-tree");
        result.addProperty("algorithm", "terrarium-tree-sha256-v1: sorted(relative UTF-8 path, NUL, decimal size, NUL, file SHA-256 hex, NUL)");
        result.addProperty("sha256", HexFormat.of().formatHex(tree.digest()));
        result.addProperty("bytes", bytes);
        result.addProperty("files", count);
        return result;
    }

    private static boolean included(String name) {
        return !name.startsWith("runtime/") && !name.equals("manifest.json") && !name.equals("results.json")
            && !name.endsWith(".partial");
    }

    private static String role(String name) {
        if (name.startsWith("captures/")) return name.endsWith(".png") ? "minecraft-framebuffer" : "capture-metadata";
        if (name.startsWith("configuration/")) return "player-configuration";
        if (name.startsWith("logs/") || name.startsWith("crash-reports/")) return "runtime-log";
        if (name.equals("scenario.json")) return "validated-scenario-request";
        if (name.contains("coverage") || name.contains("catalogue")) return "coverage-ledger";
        if (name.startsWith("cache-")) return "conservative-cache-snapshot";
        return "run-evidence";
    }

    private static String relative(Path root, Path file) { return root.relativize(file).toString().replace('\\', '/'); }

    private static MessageDigest digest() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }
}
