package com.github.intplex.visualtest;

import com.github.intplex.TerrariumExpanded;
import com.google.gson.JsonObject;

import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassWriter;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.Map;
import java.util.TreeMap;
import java.util.zip.ZipFile;

/** Tool-only identity of common production classes, independent of loaders and observers. */
public final class SharedProductionIdentity {
    public static final String POLICY = "common-loaded-class-canonical-v2";
    public static final String RAW_POLICY = "common-loaded-class-bytes-v1";
    private static final String ASM_VERSION = "9.9";
    private static JsonObject loadedIdentity;

    private SharedProductionIdentity() {}

    public static synchronized JsonObject capture() throws IOException {
        if (loadedIdentity != null) {
            return loadedIdentity.deepCopy();
        }
        Path root;
        try {
            root =
                    Path.of(
                            TerrariumExpanded.class
                                    .getProtectionDomain()
                                    .getCodeSource()
                                    .getLocation()
                                    .toURI());
        } catch (java.net.URISyntaxException failure) {
            throw new IOException("Cannot identify common production code", failure);
        }
        loadedIdentity = capture(root);
        return loadedIdentity.deepCopy();
    }

    static JsonObject capture(Path root) throws IOException {
        Map<String, String> classes = new TreeMap<>(), rawClasses = new TreeMap<>();
        if (!ASM_VERSION.equals(ClassReader.class.getPackage().getImplementationVersion())) {
            throw new IOException("Common class identity requires pinned ASM " + ASM_VERSION);
        }
        if (Files.isDirectory(root, LinkOption.NOFOLLOW_LINKS)) {
            try (var paths = Files.walk(root)) {
                for (Path path :
                        paths.filter(value -> Files.isRegularFile(value, LinkOption.NOFOLLOW_LINKS))
                                .toList()) {
                    String name = root.relativize(path).toString().replace('\\', '/');
                    if (included(name)) {
                        recordClass(classes, rawClasses, name, Files.readAllBytes(path));
                    }
                }
            }
        } else {
            try (ZipFile archive = new ZipFile(root.toFile())) {
                for (var item :
                        archive.stream()
                                .filter(value -> !value.isDirectory() && included(value.getName()))
                                .toList()) {
                    try (var input = archive.getInputStream(item)) {
                        recordClass(classes, rawClasses, item.getName(), input.readAllBytes());
                    }
                }
            }
        }
        if (!classes.containsKey("com/github/intplex/TerrariumExpanded.class")) {
            throw new IOException("Common production class identity is empty or incomplete");
        }
        JsonObject result = new JsonObject();
        result.addProperty("schemaVersion", 1);
        result.addProperty("kind", "shared-production-identity");
        result.addProperty("policy", POLICY);
        result.addProperty("status", "complete");
        result.addProperty("sha256", classDigest(classes, POLICY));
        result.addProperty("classes", classes.size());
        result.addProperty("rawPolicy", RAW_POLICY);
        result.addProperty("rawSha256", classDigest(rawClasses, RAW_POLICY));
        result.addProperty("asmVersion", ASM_VERSION);
        result.addProperty(
                "normalization",
                "ASM ClassReader -> fresh ClassWriter(0), SKIP_FRAMES only: reconstruct constant-pool layout and omit verifier StackMapTable. Preserve executable instructions, annotations, signatures, source/debug metadata and max stack/local limits. Canonical bytes are hashed, never executed.");
        result.addProperty(
                "scope",
                "All common com/github/intplex production class bytes in the loaded TerrariumExpanded code source; excludes visualtest tool classes, resources, loader metadata and transformed in-memory bytecode.");
        return result;
    }

    private static void recordClass(
            Map<String, String> classes, Map<String, String> raw, String name, byte[] bytes)
            throws IOException {
        if (raw.putIfAbsent(name, sha256(bytes)) != null) {
            throw new IOException("Duplicate common production class " + name);
        }
        try {
            classes.put(name, sha256(canonicalClass(bytes)));
        } catch (RuntimeException invalid) {
            throw new IOException("Cannot canonicalize common production class " + name, invalid);
        }
    }

    static byte[] canonicalClass(byte[] bytes) {
        ClassWriter writer = new ClassWriter(0);
        new ClassReader(bytes).accept(writer, ClassReader.SKIP_FRAMES);
        return writer.toByteArray();
    }

    private static String classDigest(Map<String, String> classes, String policy) {
        MessageDigest hash = digest();
        hash.update((policy + "\0").getBytes(StandardCharsets.UTF_8));
        classes.forEach((name, value) ->
                hash.update((name + "\0" + value + "\0").getBytes(StandardCharsets.UTF_8)));
        return HexFormat.of().formatHex(hash.digest());
    }

    private static boolean included(String name) {
        return name.startsWith("com/github/intplex/")
                && !name.startsWith("com/github/intplex/visualtest/")
                && name.endsWith(".class");
    }

    private static MessageDigest digest() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    public static String sha256(byte[] bytes) {
        return HexFormat.of().formatHex(digest().digest(bytes));
    }
}
