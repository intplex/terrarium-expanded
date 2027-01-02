package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.nio.file.Files;
import java.nio.file.Path;

import javax.imageio.ImageIO;

class RegionReportTest {
    @TempDir Path run;

    @Test
    void mapOnlyReportExplainsOptionalEvidenceWithoutBrokenDiagnosticLinks() throws Exception {
        Files.createDirectories(run.resolve("images"));
        ImageIO.write(
                new BufferedImage(16, 16, BufferedImage.TYPE_INT_RGB),
                "png",
                run.resolve("images/surface.png").toFile());
        JsonObject manifest =
                json(
                        "{evidenceMode:'maps',initialCapturesRequested:false,captures:[],region:{interior:{minX:0,minZ:0,maxXExclusive:16,maxZExclusive:16}}}");
        JsonObject result =
                json(
                        "{status:'passed',assertions:[],stages:[{id:'extraction',status:'not-requested'},{id:'capture',status:'not-requested'}]}");
        RegionReport.write(run, manifest, result);
        String html = Files.readString(run.resolve("report.html"));
        assertTrue(html.contains("src=\"images/surface.png\""));
        assertTrue(html.contains("No initial Minecraft screenshots were requested"));
        assertTrue(html.contains("Full column diagnostics were not requested"));
        assertFalse(html.contains("Missing output: images/ground-height.png"));
        assertFalse(html.contains("href=\"data/columns.json.gz\""));
        assertFalse(html.contains("id=\"diagnostic-layers\""));
        assertEquals(
                "not-requested",
                component(
                                RegionReport.componentOutcomes(run, manifest, result),
                                "capture-usefulness")
                        .get("status")
                        .getAsString());
    }

    @Test
    void surfaceMapStaysVisibleWhileDiagnosticLayersAreCollapsed() throws Exception {
        for (String path :
                java.util.List.of(
                        "images/surface.png",
                        "images/ground-height.png",
                        "data/vertical-section.png",
                        "data/cave-slices/y-0.png")) {
            Path image = run.resolve(path);
            Files.createDirectories(image.getParent());
            ImageIO.write(
                    new BufferedImage(16, 16, BufferedImage.TYPE_INT_RGB), "png", image.toFile());
        }
        JsonObject manifest =
                json(
                        "{runId:'diagnostic',initialCapturesRequested:false,region:{interior:{minX:0,minZ:0,maxXExclusive:16,maxZExclusive:16}}}");
        RegionReport.write(run, manifest, json("{status:'passed',assertions:[]}"));
        String html = Files.readString(run.resolve("report.html"));
        String disclosure =
                "<details id=\"diagnostic-layers\"><summary>Diagnostic layers</summary>";
        int start = html.indexOf(disclosure), end = html.indexOf("</details>", start);
        assertTrue(start > html.indexOf("src=\"images/surface.png\""));
        assertTrue(end > start);
        String diagnostics = html.substring(start, end);
        for (String path :
                java.util.List.of(
                        "images/ground-height.png",
                        "data/vertical-section.png",
                        "data/cave-slices/y-0.png")) {
            assertTrue(
                    diagnostics.contains("src=\"" + path + "\""),
                    "Diagnostic image remains accessible: " + path);
        }
        assertFalse(diagnostics.contains("src=\"images/surface.png\""));
        assertTrue(html.indexOf("Status: passed") < start);
    }

    @Test
    void offlineSuccessHasRelativeMapsEmbeddedMetadataAndNegativeCoordinateMapping()
            throws Exception {
        Files.createDirectories(run.resolve("images"));
        Files.createDirectories(run.resolve("captures"));
        ImageIO.write(
                new BufferedImage(32, 16, BufferedImage.TYPE_INT_ARGB),
                "png",
                run.resolve("images/surface.png").toFile());
        ImageIO.write(
                new BufferedImage(32, 16, BufferedImage.TYPE_INT_ARGB),
                "png",
                run.resolve("captures/overhead.png").toFile());
        JsonObject manifest =
                json(
                        "{runId:'run-1',scenarioId:'negative-boundary',worldPath:'runtime/earth-world',region:{interior:{minX:-17,minZ:-1,maxXExclusive:15,maxZExclusive:15,width:32,depth:16}},captures:[{id:'overhead',path:'captures/overhead.png',status:'complete',serverTick:20,pose:{x:1,y:80,z:1}}],artifacts:[{path:'report.html',sha256:'stale-self-hash'}]}");
        JsonObject result =
                json(
                        "{status:'passed',comparison:{status:'not-requested'},assertions:[],missingArtifacts:[]}");
        RegionReport.write(run, manifest, result);
        String html = Files.readString(run.resolve("report.html"));
        assertTrue(html.contains("src=\"images/surface.png\""));
        assertTrue(html.contains("data-min-x=\"-17\" data-min-z=\"-1\""));
        assertTrue(html.contains("(minX+u,minZ+v)") || html.contains("-17 + u"));
        assertTrue(html.contains("type=\"application/json\""));
        assertTrue(html.contains("Minecraft: overhead (complete)"));
        assertFalse(html.contains("fetch("));
        assertFalse(html.contains("stale-self-hash"));
        assertEquals("passed", result.get("status").getAsString());
        assertTrue(
                manifest.getAsJsonArray("artifacts").get(0).getAsJsonObject().has("sha256"),
                "report must not mutate caller manifest");
    }

    @Test
    void failedReportKeepsFailureFirstAndUsesMissingPlaceholdersWithoutClaimingCoverage()
            throws Exception {
        JsonObject result =
                json(
                        "{status:'failed',failureCategory:'infrastructure',failure:{message:'Render timed out'},missingArtifacts:[{path:'images/surface.png',stage:'squaremap'}],comparison:{status:'not-requested'},assertions:[]}");
        RegionReport.write(run, json("{runId:'failed',scenarioId:'failed-map'}"), result);
        String html = Files.readString(run.resolve("report.html"));
        assertTrue(html.contains("Status: failed"));
        assertTrue(html.indexOf("Render timed out") < html.indexOf("Aligned regional layers"));
        assertTrue(html.contains("Missing output: images/surface.png"));
        assertTrue(html.contains("World bounds are unavailable"));
        assertFalse(html.contains("src=\"images/surface.png\""));
        assertEquals("failed", result.get("status").getAsString());
    }

    @Test
    void hostileMetadataCannotEscapeHtmlOrEmbeddedJsonAndUnsafePathsNeverBecomeLinks()
            throws Exception {
        JsonObject manifest =
                json(
                        "{runId:'safe',captures:[{id:'bad',path:'javascript:alert(1)',status:'incomplete'}]}");
        manifest.addProperty("scenarioId", "</script><img src=x onerror=alert(1)>");
        RegionReport.write(run, manifest, json("{status:'failed',assertions:[]}"));
        String html = Files.readString(run.resolve("report.html"));
        assertFalse(html.contains("</script><img"));
        assertFalse(html.contains("href=\"javascript:"));
        assertFalse(html.contains("src=\"javascript:"));
        assertTrue(html.contains("&lt;/script&gt;"));
        for (String unsafe :
                new String[] {
                    "../player-save/level.dat",
                    "C:/private",
                    "https://example.com",
                    "/absolute",
                    "a\\b",
                    "a?b",
                    "a#b"
                }) {
            assertEquals("", RegionReport.safePath(unsafe));
        }
    }

    @Test
    void componentOutcomesExplainIndependentFailuresAndDoNotInventTerrainPass() throws Exception {
        JsonObject manifest =
                json(
                        "{liveSaveCompleted:true,serverClosedNormally:true,captures:[{id:'map',usefulness:{status:'needs-review'}}]}");
        JsonObject result =
                json(
                        "{status:'failed',failedStage:'squaremap',failure:{message:'Renderer timed out'},stages:[{id:'generation',status:'passed'},{id:'squaremap',status:'failed',completionEvidence:'Renderer timed out'}],assertions:[]}");
        Files.writeString(run.resolve("launch-status.json"), "{\"status\":\"failed\"}");
        var components = RegionReport.componentOutcomes(run, manifest, result);
        assertEquals(
                "passed", component(components, "stage:generation").get("status").getAsString());
        assertEquals(
                "failed", component(components, "stage:squaremap").get("status").getAsString());
        assertTrue(
                component(components, "stage:squaremap")
                        .get("explanation")
                        .getAsString()
                        .contains("Renderer timed out"));
        assertEquals(
                "not-requested",
                component(components, "terrain-expectations").get("status").getAsString());
        assertEquals(
                "needs-review",
                component(components, "capture-usefulness").get("status").getAsString());
        assertEquals("passed", component(components, "closure").get("status").getAsString());
        assertEquals("failed", component(components, "launcher").get("status").getAsString());
        assertEquals("failed", result.get("status").getAsString());
    }

    @Test
    void unusableImagesAreRetainedInCollapsedSectionWithReadableAssertions() throws Exception {
        Files.createDirectories(run.resolve("captures"));
        ImageIO.write(
                new BufferedImage(16, 16, BufferedImage.TYPE_INT_RGB),
                "png",
                run.resolve("captures/sky.png").toFile());
        JsonObject manifest =
                json(
                        "{captures:[{id:'sky',path:'captures/sky.png',status:'complete',usefulness:{status:'unusable',explanation:'A downward request showed the sky'}}],failureRetentionSaveCompletedTick:50}");
        JsonObject result =
                json(
                        "{status:'failed',assertions:[{id:'terrain:surface-water-fraction:0',status:'failed',expected:{min:0.9,max:1},observed:0.2}]}");
        RegionReport.write(run, manifest, result);
        String html = Files.readString(run.resolve("report.html"));
        assertTrue(html.contains("<details><summary>Unusable capture retained: sky</summary>"));
        assertTrue(html.contains("src=\"captures/sky.png\""));
        assertTrue(html.contains("A downward request showed the sky"));
        assertTrue(html.contains("<th>Expected</th><th>Observed</th>"));
        assertTrue(html.contains("1 declared terrain expectation(s); 1 did not pass"));
        assertTrue(html.contains("normal completion and closure are not both certified"));
    }

    private static JsonObject component(com.google.gson.JsonArray components, String id) {
        for (var value : components) {
            if (id.equals(value.getAsJsonObject().get("id").getAsString())) {
                return value.getAsJsonObject();
            }
        }
        throw new AssertionError("Missing component " + id);
    }

    @Test
    void ambiguousViewsAreAvailableWithoutFillingTheMainGallery() throws Exception {
        Files.createDirectories(run.resolve("captures"));
        ImageIO.write(
                new BufferedImage(16, 16, BufferedImage.TYPE_INT_RGB),
                "png",
                run.resolve("captures/flat.png").toFile());
        JsonObject manifest =
                json(
                        "{captures:[{id:'flat',path:'captures/flat.png',status:'complete',usefulness:{status:'needs-review',explanation:'The image contains little visible detail'}}]}");
        RegionReport.write(run, manifest, json("{status:'passed',assertions:[]}"));
        String html = Files.readString(run.resolve("report.html"));
        assertTrue(html.contains("<details><summary>Capture needs review: flat</summary>"));
        assertTrue(html.contains("src=\"captures/flat.png\""));
        assertTrue(html.contains("The image contains little visible detail"));
    }

    private static JsonObject json(String value) {
        return JsonParser.parseString(value).getAsJsonObject();
    }
}
