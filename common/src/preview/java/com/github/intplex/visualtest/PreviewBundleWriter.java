package com.github.intplex.visualtest;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.UUID;
import java.util.zip.GZIPOutputStream;

/** Lossless, immutable tile attempts, published before the Java worker's terminal receipt. */
final class PreviewBundleWriter {
    private static final Gson JSON =
            new GsonBuilder().setPrettyPrinting().serializeNulls().create();
    private final Path output;

    PreviewBundleWriter(Path output) {
        this.output = output.toAbsolutePath().normalize();
    }

    JsonObject writeTile(PreviewPlanes planes, double wallTimeSeconds) throws IOException {
        return writeTile(planes, wallTimeSeconds, null);
    }

    JsonObject writeTile(PreviewPlanes planes, double wallTimeSeconds, JsonObject qualityReference)
            throws IOException {
        Path attempt = output.resolve("tiles/0000/attempt-1");
        Files.createDirectories(attempt.getParent());
        Files.createDirectory(attempt);
        JsonObject fields = new JsonObject();
        for (var plane : planes.integers.entrySet()) {
            String name = plane.getKey();
            Path path = attempt.resolve(name + ".bin.gz");
            atomicStream(
                    path,
                    stream -> {
                        try (var gzip = new GZIPOutputStream(stream)) {
                            writeIntegers(gzip, plane.getValue());
                        }
                    });
            boolean biome = name.equals("biomeId");
            JsonObject metadata =
                    metadata(
                            path,
                            biome ? "uint32" : "int32",
                            biome ? "registry-id-index" : "block-y",
                            planes,
                            plane.getValue().length * 4);
            metadata.addProperty(
                    "validity",
                    biome || name.equals("inlandWaterY") || name.equals("mappedWaterSurfaceY")
                            ? name + "Valid"
                            : "columnValid");
            if (biome) {
                JsonArray dictionary = new JsonArray();
                planes.biomeDictionary.forEach(dictionary::add);
                metadata.add("dictionary", dictionary);
            }
            fields.add(name, metadata);
        }
        for (var plane : planes.bytes.entrySet()) {
            String name = plane.getKey();
            Path path = attempt.resolve(name + ".bin.gz");
            atomicStream(
                    path,
                    stream -> {
                        try (var gzip = new GZIPOutputStream(stream)) {
                            gzip.write(plane.getValue());
                        }
                    });
            boolean mask = name.endsWith("Valid");
            JsonObject metadata =
                    metadata(
                            path,
                            "uint8",
                            mask
                                    ? "validity-code"
                                    : name.equals("waterBodyKind") ? "enum" : "boolean",
                            planes,
                            plane.getValue().length);
            if (mask) {
                metadata.addProperty("role", "validity");
                JsonObject codes = new JsonObject();
                codes.addProperty("0", "unobserved");
                codes.addProperty("1", "valid");
                codes.addProperty("2", "inapplicable");
                metadata.add("codes", codes);
            } else {
                metadata.addProperty("validity", "columnValid");
            }
            if (name.equals("waterBodyKind")) {
                JsonObject codes = new JsonObject();
                codes.addProperty("0", "NONE");
                codes.addProperty("1", "LAKE");
                codes.addProperty("2", "RIVER");
                metadata.add("codes", codes);
            }
            fields.add(name, metadata);
        }
        JsonObject receipt = record("preview-tile", "0000");
        receipt.addProperty("status", "complete");
        if (planes.dense) {
            receipt.addProperty("generationMode", PreviewGrid.DENSE_MODE);
        }
        receipt.add("selection", planes.selection.toJson());
        receipt.add("blockBounds", planes.bounds.toJson());
        JsonObject grid = new JsonObject();
        grid.addProperty("width", planes.width);
        grid.addProperty("height", planes.height);
        grid.addProperty("blocksPerPixel", planes.spacing);
        grid.addProperty("anchorX", planes.anchorX);
        grid.addProperty("anchorZ", planes.anchorZ);
        grid.addProperty("sampleRule", "clamped-cell-centre-v1");
        grid.addProperty("rowOrder", "z-south-x-east");
        if (planes.dense) {
            grid.addProperty("storagePolicy", PreviewGrid.DENSE_STORAGE);
        }
        receipt.add("grid", grid);
        if (planes.globalGrid != null) {
            receipt.add("globalGrid", planes.globalGrid.deepCopy());
            receipt.add("sampleWindow", planes.sampleWindow.deepCopy());
        }
        receipt.add("fields", fields);
        receipt.add("statistics", planes.statistics());
        if (planes.biomeDictionary != null) {
            JsonObject policy = new JsonObject();
            policy.addProperty("label", "Surface biome source");
            policy.addProperty("policy", "surface-only-quart-v1");
            policy.addProperty("quartCoordinates", "floorDiv(sampleX,4), floorDiv(sampleZ,4)");
            policy.addProperty(
                    "sourceBlockCoordinates", "QuartPos.toBlock(quartX), QuartPos.toBlock(quartZ)");
            policy.addProperty("quartY", 0);
            policy.addProperty("undergroundDelegate", false);
            policy.addProperty(
                    "limitations",
                    "Surface source only; generated chunks can differ at observed sampleY, underground heights or blended boundaries");
            receipt.add("biomeSampling", policy);
        }
        receipt.addProperty("wallTimeSeconds", wallTimeSeconds);
        JsonObject support = new JsonObject();
        support.addProperty(
                "waterDisabled",
                "inlandWaterEnabled=0 has no required water inputs; source availability defaults do not certify a tile read");
        support.addProperty(
                "waterIncomplete",
                "waterDataComplete=0 means required observation-halo tiles were missing; valid modeled terrain is retained");
        support.addProperty(
                "waterUnknown",
                "enabled water with sourceWaterPixelKnown=0 lacks a known seasonal-water pixel");
        support.addProperty(
                "missing",
                "columnValid=0 is unavailable/unobserved; columnValid=2 is observed outside Earth coverage; payload bytes must be ignored");
        receipt.add("sourceSupport", support);
        if (qualityReference != null) {
            receipt.add("sourceQuality", qualityReference.deepCopy());
        }
        Path tile = attempt.resolve("tile.json");
        writeJson(tile, receipt);
        return reference(tile);
    }

    private static void writeIntegers(OutputStream output, int[] values) throws IOException {
        byte[] buffer = new byte[65_536];
        for (int first = 0; first < values.length; ) {
            int count = Math.min(values.length - first, buffer.length / Integer.BYTES);
            for (int index = 0; index < count; index++) {
                int value = values[first + index], offset = index * Integer.BYTES;
                buffer[offset] = (byte) value;
                buffer[offset + 1] = (byte) (value >>> 8);
                buffer[offset + 2] = (byte) (value >>> 16);
                buffer[offset + 3] = (byte) (value >>> 24);
            }
            output.write(buffer, 0, count * Integer.BYTES);
            first += count;
        }
    }

    JsonObject reference(Path path) throws IOException {
        Path normalized = path.toAbsolutePath().normalize();
        if (!normalized.startsWith(output)) {
            throw new IOException("Artifact escapes preview output: " + path);
        }
        JsonObject result = new JsonObject();
        result.addProperty("path", output.relativize(normalized).toString().replace('\\', '/'));
        result.addProperty("sha256", sha256(normalized));
        return result;
    }

    private JsonObject metadata(
            Path path, String type, String units, PreviewPlanes planes, int decodedLength)
            throws IOException {
        JsonObject result = reference(path);
        result.addProperty("type", type);
        result.addProperty("units", units);
        result.addProperty("decodedLength", decodedLength);
        JsonArray shape = new JsonArray();
        shape.add(planes.height);
        shape.add(planes.width);
        result.add("shape", shape);
        return result;
    }

    static JsonObject record(String kind, String id) {
        JsonObject record = new JsonObject();
        record.addProperty("schemaVersion", 1);
        record.addProperty("kind", kind);
        record.addProperty("id", id);
        return record;
    }

    static void writeJson(Path path, JsonObject record) throws IOException {
        writeBytes(path, (JSON.toJson(record) + "\n").getBytes(StandardCharsets.UTF_8));
    }

    static void writeBytes(Path path, byte[] bytes) throws IOException {
        atomicStream(path, stream -> stream.write(bytes));
    }

    private static synchronized void atomicStream(Path path, StreamWriter writer)
            throws IOException {
        if (Files.exists(path)) {
            throw new IOException("Refusing to overwrite preview artifact: " + path);
        }
        Files.createDirectories(path.getParent());
        Path temporary = path.resolveSibling(path.getFileName() + ".tmp-" + UUID.randomUUID());
        try {
            try (OutputStream stream =
                    Files.newOutputStream(
                            temporary, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE)) {
                writer.write(stream);
            }
            try {
                Files.move(temporary, path, StandardCopyOption.ATOMIC_MOVE);
            } catch (AtomicMoveNotSupportedException unsupported) {
                Files.move(temporary, path);
            }
        } finally {
            Files.deleteIfExists(temporary);
        }
    }

    @FunctionalInterface
    private interface StreamWriter {
        void write(OutputStream stream) throws IOException;
    }

    static String sha256(Path path) throws IOException {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try (var stream = Files.newInputStream(path)) {
                byte[] buffer = new byte[65536];
                for (int count; (count = stream.read(buffer)) != -1; ) {
                    digest.update(buffer, 0, count);
                }
            }
            return HexFormat.of().formatHex(digest.digest());
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }
}
