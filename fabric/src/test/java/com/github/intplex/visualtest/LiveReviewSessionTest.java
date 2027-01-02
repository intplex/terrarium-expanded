package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

import javax.imageio.ImageIO;

class LiveReviewSessionTest {
    @TempDir Path temporary;

    @Test
    void missingOrIncompleteChunkCannotBecomeReady() {
        for (String json :
                new String[] {
                    "{}", "{complete:false,requested_chunk_count:81,completed_chunk_count:80}"
                }) {
            Throwable failure =
                    assertThrows(
                            IllegalStateException.class,
                            () ->
                                    LiveReviewSession.requireFull(
                                            JsonParser.parseString(json).getAsJsonObject()));
            assertEquals("missing-chunk", LiveReviewSession.failureReason("chunks", failure));
        }
        assertDoesNotThrow(() ->
                LiveReviewSession.requireFull(
                        JsonParser.parseString("{complete:true}").getAsJsonObject()));
    }

    @Test
    void invalidTruncatedOrWrongSizePngDoesNotComplete() throws Exception {
        Path invalid =
                Files.writeString(temporary.resolve("incomplete.png"), "partial image bytes");
        Throwable failure =
                assertThrows(
                        IllegalStateException.class,
                        () -> LiveReviewSession.validatePng(invalid, 320, 240));
        assertEquals("incomplete-image", LiveReviewSession.failureReason("image-decode", failure));
        Path small = temporary.resolve("wrong-size.png");
        ImageIO.write(new BufferedImage(16, 16, BufferedImage.TYPE_INT_RGB), "PNG", small.toFile());
        assertThrows(
                IllegalStateException.class, () -> LiveReviewSession.validatePng(small, 320, 240));
        Path valid = temporary.resolve("valid.png");
        ImageIO.write(
                new BufferedImage(320, 240, BufferedImage.TYPE_INT_RGB), "PNG", valid.toFile());
        assertDoesNotThrow(() -> LiveReviewSession.validatePng(valid, 320, 240));
    }

    @Test
    void actualPoseDimensionOrFramebufferMismatchCannotPass() {
        var request =
                new CaptureProtocol.Request(
                        new JsonObject(),
                        temporary,
                        "request",
                        "capture",
                        "minecraft:overworld",
                        0,
                        180,
                        0,
                        180,
                        65,
                        320,
                        240,
                        4);
        JsonObject actual =
                JsonParser.parseString(
                                "{dimension:'minecraft:overworld',position:{x:0,y:180,z:0},yaw:180,pitch:65,width:320,height:240,spectator:true,renderDistance:4}")
                        .getAsJsonObject();
        assertDoesNotThrow(() -> LiveReviewSession.requireActual(request, actual));
        actual.addProperty("width", 640);
        var mismatch =
                assertThrows(
                        IllegalStateException.class,
                        () -> LiveReviewSession.requireActual(request, actual));
        assertEquals("actual-view-mismatch", LiveReviewSession.failureReason("render", mismatch));
        actual.addProperty("width", 320);
        actual.addProperty("dimension", "minecraft:the_nether");
        assertThrows(
                IllegalStateException.class,
                () -> LiveReviewSession.requireActual(request, actual));
    }

    @Test
    void writeFailureRetainsExplicitCaptureReasonAndAtomicRecordsDoNotLeavePartial()
            throws Exception {
        Path directory = Files.createDirectory(temporary.resolve("image-is-a-directory.png"));
        IOException writeFailure =
                assertThrows(IOException.class, () -> Files.writeString(directory, "image bytes"));
        assertEquals(
                "image-write-failed", LiveReviewSession.failureReason("image-write", writeFailure));
        Path blocked = Files.createDirectory(temporary.resolve("receipt.json"));
        assertThrows(
                IOException.class, () -> CaptureProtocol.writeAtomic(blocked, new JsonObject()));
        try (var entries = Files.list(temporary)) {
            assertTrue(entries.noneMatch(p -> p.toString().endsWith(".partial")));
        }
    }

    @Test
    void nightVisionMustActuallyReachTheClientBeforeCapture() {
        JsonObject requested =
                JsonParser.parseString("{presentation:{nightVision:true}}").getAsJsonObject();
        var request =
                new CaptureProtocol.Request(
                        requested,
                        temporary,
                        "request",
                        "capture",
                        "minecraft:overworld",
                        0,
                        180,
                        0,
                        180,
                        65,
                        320,
                        240,
                        4);
        JsonObject actual =
                JsonParser.parseString(
                                "{dimension:'minecraft:overworld',position:{x:0,y:180,z:0},yaw:180,pitch:65,width:320,height:240,spectator:true,renderDistance:4,nightVision:false}")
                        .getAsJsonObject();
        assertThrows(
                IllegalStateException.class,
                () -> LiveReviewSession.requireActual(request, actual));
        actual.addProperty("nightVision", true);
        assertDoesNotThrow(() -> LiveReviewSession.requireActual(request, actual));
    }

    @Test
    void failedEarthFullChunkCannotBeRetriedAsExpansion() {
        var failed =
                JsonParser.parseString(
                                "{complete:false,chunks:[{x:-11,z:0,status:'minecraft:full',complete:false,generation_failed:true}]}")
                        .getAsJsonObject();
        var error =
                assertThrows(
                        IllegalStateException.class,
                        () -> LiveReviewSession.requireNoFailedFull(failed));
        assertEquals(
                "failed-earth-chunk",
                LiveReviewSession.failureReason("expansion-generation", error));
        var missing =
                JsonParser.parseString(
                                "{complete:false,chunks:[{x:-11,z:0,status:'not_loaded',complete:false,generation_failed:false}]}")
                        .getAsJsonObject();
        assertDoesNotThrow(() -> LiveReviewSession.requireNoFailedFull(missing));
    }

    @Test
    void ownExpansionTicketsExcludeAllOriginalParentHaloChunks() {
        var bounds = new RegionBounds(-128, -128, 128, 128, 2, 8, 0, 0, "block-bounds");
        assertFalse(LiveReviewSession.outsideParent(bounds, -10, -10));
        assertFalse(LiveReviewSession.outsideParent(bounds, 9, 9));
        assertTrue(LiveReviewSession.outsideParent(bounds, -11, -10));
        assertTrue(LiveReviewSession.outsideParent(bounds, 10, 9));
        assertTrue(LiveReviewSession.outsideParent(bounds, 0, 10));
    }
}
