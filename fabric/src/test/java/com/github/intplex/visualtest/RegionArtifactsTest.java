package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.nio.file.Files;
import java.nio.file.Path;

import javax.imageio.ImageIO;

class RegionArtifactsTest {
    @TempDir Path temporary;

    @Test
    void mapOnlyStructureStartsUseTheirPinnedObserverInsteadOfUnrequestedDiagnostics()
            throws Exception {
        JsonObject manifest = structureFixture(temporary);
        assertFalse(manifest.has("diagnostics"));
        JsonObject artifact = structureArtifact(temporary, manifest);
        assertTrue(artifact.get("complete").getAsBoolean());
        assertTrue(artifact.get("required").getAsBoolean());
        assertEquals("verification", artifact.get("owningStage").getAsString());
        assertEquals("structures-v1", artifact.get("samplePolicyVersion").getAsString());
        assertEquals(123, artifact.get("snapshotTick").getAsInt());
        assertEquals(456, artifact.get("snapshotGameTime").getAsLong());
    }

    @Test
    void structureOwnershipRejectsMissingUnrequestedMalformedOrMismatchedEvidence()
            throws Exception {
        for (int attempt = 0; attempt < 10; attempt++) {
            Path run = Files.createDirectory(temporary.resolve("case-" + attempt));
            JsonObject manifest = structureFixture(run);
            JsonObject request =
                    JsonParser.parseString(
                                    Files.readString(run.resolve("verification-request.json")))
                            .getAsJsonObject();
            JsonObject receipt =
                    JsonParser.parseString(
                                    Files.readString(run.resolve("verification-observations.json")))
                            .getAsJsonObject();
            JsonObject outcome = receipt.getAsJsonObject("probes").getAsJsonObject("structures");
            JsonObject evidence = outcome.getAsJsonObject("evidence");
            switch (attempt) {
                case 0 -> receipt.getAsJsonObject("probes").remove("structures");
                case 1 -> outcome.addProperty("status", "failed");
                case 2 ->
                        evidence.getAsJsonObject("startRecords")
                                .addProperty("path", "data/other.json");
                case 3 ->
                        evidence.getAsJsonObject("startRecords")
                                .addProperty("sha256", "a".repeat(64));
                case 4 -> evidence.getAsJsonObject("startRecords").addProperty("bytes", 1);
                case 5 -> outcome.addProperty("tick", 124);
                case 6 -> evidence.addProperty("phase", "later-phase");
                case 7 -> request.add("probes", new com.google.gson.JsonArray());
                case 8 -> evidence.addProperty("kind", "unrelated-evidence");
                case 9 -> receipt.remove("tick");
                default -> fail("Unhandled case");
            }
            pinStructureReceipt(run, manifest, request, receipt);
            // An unrelated successful extraction must never repair a bad verification owner.
            manifest.add("diagnostics", JsonParser.parseString("{status:'complete'}"));
            assertFalse(
                    structureArtifact(run, manifest).get("complete").getAsBoolean(),
                    "case " + attempt);
        }
        Path malformed = Files.createDirectory(temporary.resolve("malformed"));
        JsonObject manifest = structureFixture(malformed);
        Files.writeString(malformed.resolve("verification-observations.json"), "{}");
        assertFalse(structureArtifact(malformed, manifest).get("complete").getAsBoolean());
        Path missing = Files.createDirectory(temporary.resolve("missing"));
        manifest = structureFixture(missing);
        Files.delete(missing.resolve("verification-observations.json"));
        assertFalse(structureArtifact(missing, manifest).get("complete").getAsBoolean());
    }

    @Test
    void omittedStructuresKeepOrdinaryMapOnlyAndDiagnosticOwnershipUnchanged() throws Exception {
        JsonObject manifest = JsonParser.parseString("{evidenceMode:'maps'}").getAsJsonObject();
        assertEquals(0, RegionArtifacts.inventory(temporary, manifest).size());
        assertFalse(Files.exists(temporary.resolve("data/structures.json")));
        Files.createDirectories(temporary.resolve("data"));
        Files.writeString(temporary.resolve("data/structures.json"), "{starts:[]}");
        manifest.add(
                "diagnostics",
                JsonParser.parseString(
                        "{status:'complete',extractionPolicyVersion:'generated-columns-v2'}"));
        JsonObject artifact = structureArtifact(temporary, manifest);
        assertTrue(artifact.get("complete").getAsBoolean());
        assertEquals("extraction", artifact.get("owningStage").getAsString());
    }

    private static JsonObject structureFixture(Path run) throws Exception {
        Files.createDirectories(run.resolve("data"));
        JsonObject document =
                JsonParser.parseString(
                                "{schemaVersion:1,policyVersion:'structures-v1',phase:'server-post-tick-after-full-v1',tick:123,gameTime:456,blockBounds:{minX:-16,minZ:-16,maxXExclusive:16,maxZExclusive:16},surveyedFootprint:{minX:-32,minZ:-32,maxXExclusive:32,maxZExclusive:32,chunkCount:16},generation:{requested:{generateStructures:true,villages:false},actual:{generateStructures:true,villages:false},settingsMatch:true},starts:[]}")
                        .getAsJsonObject();
        Files.writeString(run.resolve("data/structures.json"), document.toString());
        JsonObject request =
                JsonParser.parseString(
                                "{schemaVersion:1,kind:'minecraft-verification-request',id:'structures-inventory',probes:['structures'],structures:{generateStructures:true,villages:false}}")
                        .getAsJsonObject();
        request.add("blockBounds", document.get("blockBounds").deepCopy());
        JsonObject evidence = document.deepCopy();
        evidence.remove("starts");
        evidence.addProperty("kind", "structures-evidence");
        JsonObject reference = new JsonObject();
        reference.addProperty("path", "data/structures.json");
        reference.addProperty(
                "sha256", FoundationFiles.sha256(run.resolve("data/structures.json")));
        reference.addProperty("bytes", Files.size(run.resolve("data/structures.json")));
        evidence.add("startRecords", reference);
        JsonObject receipt =
                JsonParser.parseString(
                                "{schemaVersion:1,kind:'minecraft-verification-observations',id:'structures-inventory',runId:'inventory-run',status:'complete',phase:'server-post-tick-after-full-v1',tick:123,gameTime:456,probes:{structures:{status:'complete',phase:'server-post-tick-after-full-v1',tick:123,gameTime:456}}}")
                        .getAsJsonObject();
        receipt.add("blockBounds", document.get("blockBounds").deepCopy());
        receipt.getAsJsonObject("probes").getAsJsonObject("structures").add("evidence", evidence);
        JsonObject manifest =
                JsonParser.parseString(
                                "{evidenceMode:'maps',runId:'inventory-run',region:{interior:{minX:-16,minZ:-16,maxXExclusive:16,maxZExclusive:16,width:32,depth:32}}}")
                        .getAsJsonObject();
        pinStructureReceipt(run, manifest, request, receipt);
        return manifest;
    }

    private static void pinStructureReceipt(
            Path run, JsonObject manifest, JsonObject request, JsonObject receipt)
            throws Exception {
        Files.writeString(run.resolve("verification-request.json"), request.toString());
        receipt.addProperty(
                "requestSha256", FoundationFiles.sha256(run.resolve("verification-request.json")));
        Files.writeString(run.resolve("verification-observations.json"), receipt.toString());
        JsonObject link =
                JsonParser.parseString(
                                "{path:'verification-observations.json',phase:'server-post-tick-after-full-v1',tick:123,gameTime:456,status:'complete'}")
                        .getAsJsonObject();
        link.addProperty(
                "sha256", FoundationFiles.sha256(run.resolve("verification-observations.json")));
        manifest.add("verification", link);
    }

    private static JsonObject structureArtifact(Path run, JsonObject manifest) throws Exception {
        for (var value : RegionArtifacts.inventory(run, manifest)) {
            JsonObject artifact = value.getAsJsonObject();
            if ("data/structures.json".equals(artifact.get("path").getAsString())) {
                return artifact;
            }
        }
        throw new AssertionError("Missing structures inventory entry");
    }

    @Test
    void treeHashDependsOnNamesAndBytesButNotAbsoluteRootOrCreationOrder() throws Exception {
        Path first = Files.createDirectories(temporary.resolve("one/sub")).getParent();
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

    @Test
    void inventoryExcludesMutableSelfRecordsAndOwnedRuntimeWhileHashingEvidence() throws Exception {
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
        assertEquals(
                "captures/first.json", result.get(0).getAsJsonObject().get("path").getAsString());
        assertEquals(
                FoundationFiles.sha256(temporary.resolve("captures/first.json")),
                result.get(0).getAsJsonObject().get("sha256").getAsString());
        assertTrue(result.get(0).getAsJsonObject().get("complete").getAsBoolean());
        assertEquals("scenario.json", result.get(1).getAsJsonObject().get("path").getAsString());
    }

    @Test
    void generatedContainerComparisonExcludesOnlyItsRootMetadataAndStillDetectsCodeChanges()
            throws Exception {
        Path first = Files.createDirectories(temporary.resolve("first/nested")).getParent();
        Path second = Files.createDirectories(temporary.resolve("second/nested")).getParent();
        for (Path root : java.util.List.of(first, second)) {
            Files.writeString(root.resolve("Common.class"), "same compiled common code");
            Files.writeString(
                    root.resolve("nested/fabric.mod.json"), "nested resource remains compared");
        }
        Files.writeString(first.resolve("fabric.mod.json"), "generated_1111111");
        Files.writeString(second.resolve("fabric.mod.json"), "generated_2222222");
        assertNotEquals(
                RegionArtifacts.fingerprint(first).get("sha256"),
                RegionArtifacts.fingerprint(second).get("sha256"));
        String expected = RegionArtifacts.codeResourcesSha256(java.util.List.of(first));
        assertEquals(expected, RegionArtifacts.codeResourcesSha256(java.util.List.of(second)));
        Files.writeString(second.resolve("nested/fabric.mod.json"), "changed nested resource");
        assertNotEquals(expected, RegionArtifacts.codeResourcesSha256(java.util.List.of(second)));
        Files.writeString(
                second.resolve("nested/fabric.mod.json"), "nested resource remains compared");
        Files.writeString(second.resolve("Common.class"), "changed compiled common code");
        assertNotEquals(expected, RegionArtifacts.codeResourcesSha256(java.util.List.of(second)));
    }

    @Test
    void regionalInventoryRecordsAlignedBoundsPolicyAndIncompleteOwningStage() throws Exception {
        Files.createDirectories(temporary.resolve("images"));
        ImageIO.write(
                new BufferedImage(18, 17, BufferedImage.TYPE_INT_ARGB),
                "png",
                temporary.resolve("images/surface.png").toFile());
        JsonObject manifest =
                JsonParser.parseString(
                                "{region:{interior:{minX:-17,minZ:-1,maxXExclusive:1,maxZExclusive:16,width:18,depth:17}},squaremap:{status:'incomplete',complete:false}}")
                        .getAsJsonObject();
        JsonObject artifact =
                RegionArtifacts.inventory(temporary, manifest).get(0).getAsJsonObject();
        assertEquals(18, artifact.get("width").getAsInt());
        assertEquals(17, artifact.get("height").getAsInt());
        assertEquals(-17, artifact.getAsJsonObject("blockBounds").get("minX").getAsInt());
        assertEquals(
                "squaremap-1.3.12-full-detail-v1",
                artifact.get("samplePolicyVersion").getAsString());
        assertFalse(artifact.get("complete").getAsBoolean());
        assertTrue(artifact.get("required").getAsBoolean());
        manifest.getAsJsonObject("squaremap").addProperty("status", "complete");
        manifest.getAsJsonObject("squaremap").addProperty("complete", true);
        assertTrue(
                RegionArtifacts.inventory(temporary, manifest)
                        .get(0)
                        .getAsJsonObject()
                        .get("complete")
                        .getAsBoolean());
    }

    @Test
    void calibrationUsesItsOwnBoundsAndCannotMasqueradeAsScoredTerrain() throws Exception {
        Files.createDirectories(temporary.resolve("images"));
        ImageIO.write(
                new BufferedImage(16, 8, BufferedImage.TYPE_INT_ARGB),
                "png",
                temporary.resolve("images/renderer-calibration.png").toFile());
        JsonObject manifest =
                JsonParser.parseString(
                                "{region:{interior:{minX:0,minZ:0,width:256,depth:256}},rendererCalibration:{status:'complete',bounds:{minX:-16,minZ:-16,maxXExclusive:0,maxZExclusive:-8}}}")
                        .getAsJsonObject();
        JsonObject artifact =
                RegionArtifacts.inventory(temporary, manifest).get(0).getAsJsonObject();
        assertTrue(artifact.get("complete").getAsBoolean());
        assertEquals(-16, artifact.getAsJsonObject("blockBounds").get("minX").getAsInt());
        assertTrue(artifact.get("role").getAsString().contains("synthetic"));
        manifest.getAsJsonObject("rendererCalibration").addProperty("status", "incomplete");
        assertFalse(
                RegionArtifacts.inventory(temporary, manifest)
                        .get(0)
                        .getAsJsonObject()
                        .get("complete")
                        .getAsBoolean());
    }

    @Test
    void rasterDimensionsAndScreenshotReadinessAreValidatedIndependentlyOfPresence()
            throws Exception {
        Files.createDirectories(temporary.resolve("images"));
        Files.createDirectories(temporary.resolve("captures"));
        ImageIO.write(
                new BufferedImage(2, 2, BufferedImage.TYPE_INT_ARGB),
                "png",
                temporary.resolve("images/ground-height.png").toFile());
        ImageIO.write(
                new BufferedImage(2, 2, BufferedImage.TYPE_INT_ARGB),
                "png",
                temporary.resolve("captures/first.png").toFile());
        Files.writeString(
                temporary.resolve("captures/first.json"),
                "{status:'incomplete',serverTick:88,pose:{x:1,y:70,z:2}}");
        JsonObject manifest =
                JsonParser.parseString(
                                "{region:{interior:{minX:0,minZ:0,width:16,depth:16}},diagnostics:{status:'complete',extractionPolicyVersion:'test-v3'}}")
                        .getAsJsonObject();
        var result = RegionArtifacts.inventory(temporary, manifest);
        JsonObject capture = result.get(1).getAsJsonObject(),
                raster = result.get(2).getAsJsonObject();
        assertEquals("captures/first.png", capture.get("path").getAsString());
        assertFalse(capture.get("complete").getAsBoolean());
        assertEquals(88, capture.get("serverTick").getAsInt());
        assertEquals(70, capture.getAsJsonObject("pose").get("y").getAsInt());
        assertFalse(raster.get("complete").getAsBoolean());
        assertEquals("test-v3", raster.get("samplePolicyVersion").getAsString());
    }

    @Test
    void successfulRetryKeepsRejectedFramesWithoutFailingRequiredInventory() throws Exception {
        Files.createDirectories(temporary.resolve("captures/attempts"));
        Path rejected = temporary.resolve("captures/attempts/overhead-attempt-1.png");
        Path selected = temporary.resolve("captures/overhead.png");
        ImageIO.write(
                new BufferedImage(2, 2, BufferedImage.TYPE_INT_ARGB), "png", rejected.toFile());
        ImageIO.write(
                new BufferedImage(2, 2, BufferedImage.TYPE_INT_ARGB), "png", selected.toFile());
        JsonObject capture =
                JsonParser.parseString(
                                "{status:'complete',width:2,height:2,attempts:[{attempt:1,path:'attempts/overhead-attempt-1.png',selected:false,usefulness:{status:'unusable'}}]}")
                        .getAsJsonObject();
        capture.addProperty("sha256", FoundationFiles.sha256(selected));
        capture.getAsJsonArray("attempts")
                .get(0)
                .getAsJsonObject()
                .addProperty("sha256", FoundationFiles.sha256(rejected));
        Files.writeString(temporary.resolve("captures/overhead.json"), capture.toString());

        var inventory = RegionArtifacts.inventory(temporary);
        JsonObject attempt = inventory.get(0).getAsJsonObject();
        assertEquals("captures/attempts/overhead-attempt-1.png", attempt.get("path").getAsString());
        assertFalse(attempt.get("required").getAsBoolean());
        assertTrue(attempt.get("complete").getAsBoolean());
        assertFalse(attempt.getAsJsonObject("attempt").get("selected").getAsBoolean());
        assertEquals(
                "unusable",
                attempt.getAsJsonObject("attempt")
                        .getAsJsonObject("usefulness")
                        .get("status")
                        .getAsString());
        for (var value : inventory) {
            JsonObject artifact = value.getAsJsonObject();
            assertFalse(
                    artifact.get("required").getAsBoolean()
                            && !artifact.get("complete").getAsBoolean());
        }
        Files.writeString(temporary.resolve("captures/overhead.json"), "{status:'incomplete'}");
        JsonObject finalImage = RegionArtifacts.inventory(temporary).get(2).getAsJsonObject();
        assertEquals("captures/overhead.png", finalImage.get("path").getAsString());
        assertTrue(finalImage.get("required").getAsBoolean());
        assertFalse(finalImage.get("complete").getAsBoolean());
    }
}
