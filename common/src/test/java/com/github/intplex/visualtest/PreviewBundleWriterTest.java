package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.zip.GZIPInputStream;

class PreviewBundleWriterTest {
    @TempDir Path output;

    @Test
    void denseIntegerPlanesKeepExactLittleEndianBitsAcrossEncodingBuffers() throws Exception {
        PreviewPlanes.Bounds bounds = new PreviewPlanes.Bounds(-256, -16, 256, 17);
        PreviewPlanes planes =
                new PreviewPlanes(
                        PreviewGrid.create(bounds, 1, null, null, PreviewGrid.DENSE_MODE));
        int[] values = planes.integers.get("terrainY");
        for (int i = 0; i < values.length; i++) {
            values[i] = i * 0x1234567 ^ Integer.MIN_VALUE;
        }
        values[0] = Integer.MIN_VALUE;
        values[1] = Integer.MAX_VALUE;
        values[2] = -1;
        values[3] = 0;
        JsonObject reference = new PreviewBundleWriter(output).writeTile(planes, 0);
        JsonObject receipt =
                JsonParser.parseString(
                                Files.readString(
                                        output.resolve(reference.get("path").getAsString())))
                        .getAsJsonObject();
        assertEquals(PreviewGrid.DENSE_MODE, receipt.get("generationMode").getAsString());
        assertEquals(
                PreviewGrid.DENSE_STORAGE,
                receipt.getAsJsonObject("grid").get("storagePolicy").getAsString());
        JsonObject metadata = receipt.getAsJsonObject("fields").getAsJsonObject("terrainY");
        assertEquals(values.length * 4, metadata.get("decodedLength").getAsInt());
        byte[] decoded;
        try (var gzip =
                new GZIPInputStream(
                        Files.newInputStream(output.resolve(metadata.get("path").getAsString())))) {
            decoded = gzip.readAllBytes();
        }
        var integers = ByteBuffer.wrap(decoded).order(ByteOrder.LITTLE_ENDIAN).asIntBuffer();
        int[] retained = new int[integers.remaining()];
        integers.get(retained);
        assertArrayEquals(values, retained);
    }
}
