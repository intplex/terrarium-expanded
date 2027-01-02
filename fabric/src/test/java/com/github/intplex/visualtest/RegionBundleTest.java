package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

class RegionBundleTest {
    @TempDir Path run;

    @Test
    void mapOnlyNeedsActualRenderAndSaveButNoSkippedDiagnostics() throws Exception {
        for (String file :
                List.of(
                        "images/surface.png",
                        "configuration/resolved-earth-preset.json",
                        "configuration/source-identity.json",
                        "configuration/squaremap/config.yml",
                        "configuration/squaremap/render.json",
                        "runtime/earth-world/level.dat")) {
            Files.createDirectories(run.resolve(file).getParent());
            Files.writeString(run.resolve(file), "retained");
        }
        JsonObject manifest = json("{evidenceMode:'maps',initialCapturesRequested:false}");
        assertTrue(RegionBundle.missingArtifacts(run, manifest).isEmpty());
        Files.delete(run.resolve("images/surface.png"));
        var missing = RegionBundle.missingArtifacts(run, manifest);
        assertEquals(1, missing.size());
        assertEquals(
                "images/surface.png", missing.get(0).getAsJsonObject().get("path").getAsString());
    }

    @Test
    void explicitlyDisabledScreenshotsDoNotBecomeMissingArtifacts() throws Exception {
        Files.writeString(run.resolve("scenario.json"), "{\"captures\":[{\"id\":\"overview\"}]}");
        var missing = RegionBundle.missingArtifacts(run, json("{initialCapturesRequested:false}"));
        for (var item : missing) {
            assertFalse(item.getAsJsonObject().get("path").getAsString().startsWith("captures/"));
        }
        var legacy = RegionBundle.missingArtifacts(run, new JsonObject());
        assertTrue(
                legacy.asList().stream()
                        .anyMatch(item ->
                                item.getAsJsonObject()
                                        .get("path")
                                        .getAsString()
                                        .equals("captures/overview.png")));
        assertTrue(
                missing.asList().stream()
                        .anyMatch(item ->
                                item.getAsJsonObject()
                                        .get("path")
                                        .getAsString()
                                        .equals("data/columns.json.gz")));
    }

    @Test
    void disabledStagesRemainNotRequestedWhenAnEarlierStageFails() {
        JsonArray stages = new JsonArray();
        RegionBundle.completeStages(
                stages, false, json("{evidenceMode:'maps',initialCapturesRequested:false}"));
        for (var value : stages) {
            JsonObject stage = value.getAsJsonObject();
            assertEquals(
                    List.of("capture", "extraction", "assertions")
                                    .contains(stage.get("id").getAsString())
                            ? "not-requested"
                            : "incomplete",
                    stage.get("status").getAsString());
        }
    }

    private static JsonObject json(String value) {
        return JsonParser.parseString(value).getAsJsonObject();
    }
}
