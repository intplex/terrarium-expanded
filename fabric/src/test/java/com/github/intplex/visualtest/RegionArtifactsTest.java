package com.github.intplex.visualtest;

import java.nio.file.Files;
import java.nio.file.Path;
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
}
