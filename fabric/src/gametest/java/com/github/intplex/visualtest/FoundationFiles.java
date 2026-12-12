package com.github.intplex.visualtest;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;

/** File operations stay outside the directory the official builder is allowed to delete. */
final class FoundationFiles {
    private FoundationFiles() { }

    static Path freshWorld(Path project, Path run, Path gameDirectory) throws IOException {
        Path projectRoot = project.toRealPath();
        Path allowed = projectRoot.resolve("build/visual-tests");
        Path owned = run.toAbsolutePath().normalize();
        if (!owned.startsWith(allowed) || owned.getParent() == null || !owned.getParent().equals(allowed)) {
            throw new IOException("Visual test run must be a direct child of " + allowed);
        }
        // Resolve every existing parent, rejecting junctions/symlinks that escape the owned tree.
        if (!owned.toRealPath().equals(owned)) {
            throw new IOException("Visual test run resolves through a redirected path: " + owned);
        }
        Path runtime = owned.resolve("runtime");
        if (!runtime.toRealPath().equals(runtime) || !gameDirectory.toRealPath().equals(runtime)) {
            throw new IOException("Minecraft must run in this run's owned runtime directory");
        }
        Path world = runtime.resolve("earth-world");
        if (Files.exists(world, LinkOption.NOFOLLOW_LINKS)) {
            throw new IOException("Refusing to recreate any existing world destination: " + world);
        }
        return world;
    }

    static void writeRecord(Path destination, JsonObject record) throws IOException {
        Path temporary = destination.resolveSibling(destination.getFileName() + ".partial");
        Files.writeString(temporary, new GsonBuilder().setPrettyPrinting().create().toJson(record) + "\n");
        try {
            Files.move(temporary, destination, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } catch (AtomicMoveNotSupportedException ignored) {
            Files.move(temporary, destination, StandardCopyOption.REPLACE_EXISTING);
        }
    }

    static String sha256(Path file) throws IOException {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try (var input = Files.newInputStream(file)) {
                byte[] buffer = new byte[65536];
                for (int length; (length = input.read(buffer)) != -1;) {
                    digest.update(buffer, 0, length);
                }
            }
            return HexFormat.of().formatHex(digest.digest());
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }
}
