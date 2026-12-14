package com.github.intplex.visualtest;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.awt.image.BufferedImage;
import java.nio.file.Files;
import java.nio.file.Path;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.*;

class RegionArtifactsTest {
    @TempDir Path temporary;

    @Test void treeHashDependsOnNamesAndBytesButNotAbsoluteRootOrCreationOrder() throws Exception {
        Path first = Files.createDirectories(temporary.resolve("one/sub" )).getParent();
        Path second = Files.createDirectories(temporary.resolve("two/sub")).getParent();
        Files.writeString(first.resolve("sub/b.txt"), "beta");
        Files.writeString(first.resolve("a.txt"), "alpha");
        Files.writeString(second.resolve("a.txt"), "alpha");
        Files.writeString(second.resolve("sub/b.txt"), "beta");
        String baseline = RegionArtifacts.fingerprint(first).get("sha256").getAsString();
        assertEquals(baseline, RegionArtifacts.fingerprint(second).get("sha256").getAsString());
        Files.writeString(second.resolve("sub/b.txt"), "changed");
        assertNotEquals(baseline, RegionArtifacts.fingerprint(second).get("sha256").getAsString());
        Files.writeString(second.resolve("sub/b.txt"), "beta");
        Files.move(second.resolve("a.txt"), second.resolve("renamed.txt"));
        assertNotEquals(baseline, RegionArtifacts.fingerprint(second).get("sha256").getAsString());
    }

    @Test void inventoryExcludesMutableSelfRecordsAndOwnedRuntimeWhileHashingEvidence() throws Exception {
        Files.createDirectories(temporary.resolve("captures"));
        Files.createDirectories(temporary.resolve("runtime/earth-world"));
        Files.writeString(temporary.resolve("captures/first.json"), "camera");
        Files.writeString(temporary.resolve("scenario.json"), "scenario");
        Files.writeString(temporary.resolve("runtime/earth-world/level.dat"), "world");
        Files.writeString(temporary.resolve("manifest.json"), "manifest");
        Files.writeString(temporary.resolve("results.json"), "results");
        Files.writeString(temporary.resolve("manifest.json.partial"), "partial");
        var result = RegionArtifacts.inventory(temporary);
        assertEquals(2, result.size());
        assertEquals("captures/first.json", result.get(0).getAsJsonObject().get("path").getAsString());
        assertEquals(FoundationFiles.sha256(temporary.resolve("captures/first.json")),
            result.get(0).getAsJsonObject().get("sha256").getAsString());
        assertTrue(result.get(0).getAsJsonObject().get("complete").getAsBoolean());
        assertEquals("scenario.json", result.get(1).getAsJsonObject().get("path").getAsString());
    }

    @Test void generatedContainerComparisonExcludesOnlyItsRootMetadataAndStillDetectsCodeChanges() throws Exception {
        Path first = Files.createDirectories(temporary.resolve("first/nested")).getParent();
        Path second = Files.createDirectories(temporary.resolve("second/nested")).getParent();
        for (Path root : java.util.List.of(first, second)) {
            Files.writeString(root.resolve("Common.class"), "same compiled common code");
            Files.writeString(root.resolve("nested/fabric.mod.json"), "nested resource remains compared");
        }
        Files.writeString(first.resolve("fabric.mod.json"), "generated_1111111");
        Files.writeString(second.resolve("fabric.mod.json"), "generated_2222222");
        assertNotEquals(RegionArtifacts.fingerprint(first).get("sha256"), RegionArtifacts.fingerprint(second).get("sha256"));
        String expected = RegionArtifacts.codeResourcesSha256(java.util.List.of(first));
        assertEquals(expected, RegionArtifacts.codeResourcesSha256(java.util.List.of(second)));
        Files.writeString(second.resolve("nested/fabric.mod.json"), "changed nested resource");
        assertNotEquals(expected, RegionArtifacts.codeResourcesSha256(java.util.List.of(second)));
        Files.writeString(second.resolve("nested/fabric.mod.json"), "nested resource remains compared");
        Files.writeString(second.resolve("Common.class"), "changed compiled common code");
        assertNotEquals(expected, RegionArtifacts.codeResourcesSha256(java.util.List.of(second)));
    }

    @Test void regionalInventoryRecordsAlignedBoundsPolicyAndIncompleteOwningStage() throws Exception {
        Files.createDirectories(temporary.resolve("images"));
        ImageIO.write(new BufferedImage(18, 17, BufferedImage.TYPE_INT_ARGB), "png", temporary.resolve("images/surface.png").toFile());
        JsonObject manifest = JsonParser.parseString("{region:{interior:{minX:-17,minZ:-1,maxXExclusive:1,maxZExclusive:16,width:18,depth:17}},squaremap:{status:'incomplete',complete:false}}").getAsJsonObject();
        JsonObject artifact = RegionArtifacts.inventory(temporary, manifest).get(0).getAsJsonObject();
        assertEquals(18, artifact.get("width").getAsInt());
        assertEquals(17, artifact.get("height").getAsInt());
        assertEquals(-17, artifact.getAsJsonObject("blockBounds").get("minX").getAsInt());
        assertEquals("squaremap-1.3.12-full-detail-v1", artifact.get("samplePolicyVersion").getAsString());
        assertFalse(artifact.get("complete").getAsBoolean());
        assertTrue(artifact.get("required").getAsBoolean());
        manifest.getAsJsonObject("squaremap").addProperty("status", "complete");
        manifest.getAsJsonObject("squaremap").addProperty("complete", true);
        assertTrue(RegionArtifacts.inventory(temporary, manifest).get(0).getAsJsonObject().get("complete").getAsBoolean());
    }

    @Test void calibrationUsesItsOwnBoundsAndCannotMasqueradeAsScoredTerrain() throws Exception {
        Files.createDirectories(temporary.resolve("images"));
        ImageIO.write(new BufferedImage(16, 8, BufferedImage.TYPE_INT_ARGB), "png", temporary.resolve("images/renderer-calibration.png").toFile());
        JsonObject manifest = JsonParser.parseString("{region:{interior:{minX:0,minZ:0,width:256,depth:256}},rendererCalibration:{status:'complete',bounds:{minX:-16,minZ:-16,maxXExclusive:0,maxZExclusive:-8}}}").getAsJsonObject();
        JsonObject artifact = RegionArtifacts.inventory(temporary, manifest).get(0).getAsJsonObject();
        assertTrue(artifact.get("complete").getAsBoolean());
        assertEquals(-16, artifact.getAsJsonObject("blockBounds").get("minX").getAsInt());
        assertTrue(artifact.get("role").getAsString().contains("synthetic"));
        manifest.getAsJsonObject("rendererCalibration").addProperty("status", "incomplete");
        assertFalse(RegionArtifacts.inventory(temporary, manifest).get(0).getAsJsonObject().get("complete").getAsBoolean());
    }

    @Test void rasterDimensionsAndScreenshotReadinessAreValidatedIndependentlyOfPresence() throws Exception {
        Files.createDirectories(temporary.resolve("images")); Files.createDirectories(temporary.resolve("captures"));
        ImageIO.write(new BufferedImage(2, 2, BufferedImage.TYPE_INT_ARGB), "png", temporary.resolve("images/ground-height.png").toFile());
        ImageIO.write(new BufferedImage(2, 2, BufferedImage.TYPE_INT_ARGB), "png", temporary.resolve("captures/first.png").toFile());
        Files.writeString(temporary.resolve("captures/first.json"), "{status:'incomplete',serverTick:88,pose:{x:1,y:70,z:2}}");
        JsonObject manifest = JsonParser.parseString("{region:{interior:{minX:0,minZ:0,width:16,depth:16}},diagnostics:{status:'complete',extractionPolicyVersion:'test-v3'}}").getAsJsonObject();
        var result = RegionArtifacts.inventory(temporary, manifest);
        JsonObject capture = result.get(1).getAsJsonObject(), raster = result.get(2).getAsJsonObject();
        assertEquals("captures/first.png", capture.get("path").getAsString());
        assertFalse(capture.get("complete").getAsBoolean());
        assertEquals(88, capture.get("serverTick").getAsInt());
        assertEquals(70, capture.getAsJsonObject("pose").get("y").getAsInt());
        assertFalse(raster.get("complete").getAsBoolean());
        assertEquals("test-v3", raster.get("samplePolicyVersion").getAsString());
    }

    @Test void successfulRetryKeepsRejectedFramesWithoutFailingRequiredInventory() throws Exception {
        Files.createDirectories(temporary.resolve("captures/attempts"));
        Path rejected = temporary.resolve("captures/attempts/overhead-attempt-1.png");
        Path selected = temporary.resolve("captures/overhead.png");
        ImageIO.write(new BufferedImage(2, 2, BufferedImage.TYPE_INT_ARGB), "png", rejected.toFile());
        ImageIO.write(new BufferedImage(2, 2, BufferedImage.TYPE_INT_ARGB), "png", selected.toFile());
        JsonObject capture = JsonParser.parseString("{status:'complete',width:2,height:2,attempts:[{attempt:1,path:'attempts/overhead-attempt-1.png',selected:false,usefulness:{status:'unusable'}}]}").getAsJsonObject();
        capture.addProperty("sha256", FoundationFiles.sha256(selected));
        capture.getAsJsonArray("attempts").get(0).getAsJsonObject().addProperty("sha256", FoundationFiles.sha256(rejected));
        Files.writeString(temporary.resolve("captures/overhead.json"), capture.toString());

        var inventory = RegionArtifacts.inventory(temporary);
        JsonObject attempt = inventory.get(0).getAsJsonObject();
        assertEquals("captures/attempts/overhead-attempt-1.png", attempt.get("path").getAsString());
        assertFalse(attempt.get("required").getAsBoolean());
        assertTrue(attempt.get("complete").getAsBoolean());
        assertFalse(attempt.getAsJsonObject("attempt").get("selected").getAsBoolean());
        assertEquals("unusable", attempt.getAsJsonObject("attempt").getAsJsonObject("usefulness").get("status").getAsString());
        for (var value : inventory) {
            JsonObject artifact = value.getAsJsonObject();
            assertFalse(artifact.get("required").getAsBoolean() && !artifact.get("complete").getAsBoolean());
        }
        Files.writeString(temporary.resolve("captures/overhead.json"), "{status:'incomplete'}");
        JsonObject finalImage = RegionArtifacts.inventory(temporary).get(2).getAsJsonObject();
        assertEquals("captures/overhead.png", finalImage.get("path").getAsString());
        assertTrue(finalImage.get("required").getAsBoolean());
        assertFalse(finalImage.get("complete").getAsBoolean());
    }
}
