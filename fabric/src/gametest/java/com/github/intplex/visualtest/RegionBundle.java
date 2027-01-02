package com.github.intplex.visualtest;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Required output contract. File presence alone never upgrades the owning stage. */
final class RegionBundle {
    static final List<String> REQUIRED_STAGES =
            List.of(
                    "setup",
                    "profile",
                    "generation",
                    "squaremap",
                    "extraction",
                    "assertions",
                    "capture",
                    "save",
                    "report");

    private RegionBundle() {}

    static JsonArray missingArtifacts(Path run, JsonObject manifest) throws IOException {
        JsonArray missing = new JsonArray();
        if (manifest.has("expectedStartupFailure")
                && manifest.get("expectedStartupFailure").getAsBoolean()) {
            return missing;
        }
        Map<String, String> required = new LinkedHashMap<>();
        boolean mapOnly =
                manifest.has("evidenceMode")
                        && "maps".equals(manifest.get("evidenceMode").getAsString());
        for (String layer :
                List.of(
                        "surface",
                        "visible-height",
                        "ground-height",
                        "height-hillshade",
                        "surface-water",
                        "water-surface-height",
                        "water-floor-height",
                        "surface-biomes",
                        "chunk-grid",
                        "structure-starts",
                        "unknown-ground")) {
            if (mapOnly && !layer.equals("surface")) {
                continue;
            }
            required.put(
                    "images/" + layer + ".png",
                    layer.equals("surface") ? "squaremap" : "extraction");
        }
        if (!mapOnly) {
            for (String data :
                    List.of(
                            "columns.json.gz",
                            "biome-palette.json",
                            "structures.json",
                            "diagnostics.json",
                            "vertical-section.png",
                            "vertical-section.bin",
                            "cave-slices/policy.json")) {
                required.put("data/" + data, "extraction");
            }
        }
        required.put("configuration/resolved-earth-preset.json", "setup");
        required.put("configuration/source-identity.json", "setup");
        required.put("configuration/squaremap/config.yml", "squaremap");
        required.put("configuration/squaremap/render.json", "squaremap");
        required.put("runtime/earth-world/level.dat", "save");
        Path cavePolicy = run.resolve("data/cave-slices/policy.json");
        if (Files.isRegularFile(cavePolicy)) {
            try {
                JsonObject policy =
                        JsonParser.parseString(Files.readString(cavePolicy)).getAsJsonObject();
                for (var y : policy.getAsJsonArray("sliceY")) {
                    int level = y.getAsInt();
                    required.put("data/cave-slices/y-" + level + ".png", "extraction");
                    required.put("data/cave-slices/y-" + level + ".bin", "extraction");
                }
            } catch (RuntimeException invalid) {
                JsonObject item = new JsonObject();
                item.addProperty("path", "data/cave-slices/policy.json");
                item.addProperty("stage", "extraction");
                item.addProperty("reason", "Cave slice policy is malformed");
                missing.add(item);
            }
        }
        if (Files.isRegularFile(run.resolve("scenario.json"))) {
            try {
                JsonObject scenario =
                        JsonParser.parseString(Files.readString(run.resolve("scenario.json")))
                                .getAsJsonObject();
                if (scenario.has("rendererCalibration")
                        && scenario.get("rendererCalibration").getAsBoolean()) {
                    required.put("images/renderer-calibration.png", "squaremap");
                    required.put("data/renderer-calibration.json", "squaremap");
                }
                if (scenario.has("captures")
                        && !mapOnly
                        && (!manifest.has("initialCapturesRequested")
                                || manifest.get("initialCapturesRequested").getAsBoolean())) {
                    scenario.getAsJsonArray("captures")
                            .forEach(value -> {
                                String id = value.getAsJsonObject().get("id").getAsString();
                                if (id.matches("[a-z0-9][a-z0-9-]{0,79}")) {
                                    required.put("captures/" + id + ".png", "capture");
                                    required.put("captures/" + id + ".json", "capture");
                                }
                            });
                }
            } catch (RuntimeException ignored) {
                /* The schema stage records malformed input. */
            }
        }
        required.forEach((path, stage) -> {
            if (!Files.isRegularFile(run.resolve(path))) {
                JsonObject item = new JsonObject();
                item.addProperty("path", path);
                item.addProperty("stage", stage);
                item.addProperty("required", true);
                item.addProperty(
                        "reason", "Required output was not produced; inspect owning stage");
                missing.add(item);
            }
        });
        return missing;
    }

    static void completeStages(
            JsonArray stages, boolean expectedSetupFailure, JsonObject manifest) {
        boolean mapOnly =
                manifest.has("evidenceMode")
                        && "maps".equals(manifest.get("evidenceMode").getAsString());
        for (String id : REQUIRED_STAGES) {
            boolean present = false;
            for (var stage : stages) {
                if (id.equals(stage.getAsJsonObject().get("id").getAsString())) {
                    present = true;
                }
            }
            if (present) {
                continue;
            }
            JsonObject item = new JsonObject();
            item.addProperty("id", id);
            boolean notRequested =
                    mapOnly && List.of("extraction", "assertions", "capture").contains(id)
                            || id.equals("capture")
                                    && manifest.has("initialCapturesRequested")
                                    && !manifest.get("initialCapturesRequested").getAsBoolean();
            item.addProperty(
                    "status",
                    notRequested
                            ? "not-requested"
                            : expectedSetupFailure ? "skipped" : "incomplete");
            item.addProperty(
                    "reason",
                    notRequested
                            ? "This observation was not requested by the selected evidence mode"
                            : expectedSetupFailure
                                    ? "Expected precise configuration rejection; no terrain observation requested"
                                    : "An earlier required stage did not complete");
            stages.add(item);
        }
    }
}
