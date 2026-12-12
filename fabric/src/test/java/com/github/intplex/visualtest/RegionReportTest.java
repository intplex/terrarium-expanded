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

class RegionReportTest {
    @TempDir Path run;

    @Test void offlineSuccessHasRelativeMapsEmbeddedMetadataAndNegativeCoordinateMapping() throws Exception {
        Files.createDirectories(run.resolve("images"));
        Files.createDirectories(run.resolve("captures"));
        ImageIO.write(new BufferedImage(32, 16, BufferedImage.TYPE_INT_ARGB), "png", run.resolve("images/surface.png").toFile());
        ImageIO.write(new BufferedImage(32, 16, BufferedImage.TYPE_INT_ARGB), "png", run.resolve("captures/overhead.png").toFile());
        JsonObject manifest = json("{runId:'run-1',scenarioId:'negative-boundary',worldPath:'runtime/earth-world',region:{interior:{minX:-17,minZ:-1,maxXExclusive:15,maxZExclusive:15,width:32,depth:16}},captures:[{id:'overhead',path:'captures/overhead.png',status:'complete',serverTick:20,pose:{x:1,y:80,z:1}}],artifacts:[{path:'report.html',sha256:'stale-self-hash'}]}");
        JsonObject result = json("{status:'passed',comparison:{status:'not-requested'},assertions:[],missingArtifacts:[]}");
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
        assertTrue(manifest.getAsJsonArray("artifacts").get(0).getAsJsonObject().has("sha256"), "report must not mutate caller manifest");
    }

    @Test void failedReportKeepsFailureFirstAndUsesMissingPlaceholdersWithoutClaimingCoverage() throws Exception {
        JsonObject result = json("{status:'failed',failureCategory:'infrastructure',failure:{message:'Render timed out'},missingArtifacts:[{path:'images/surface.png',stage:'squaremap'}],comparison:{status:'not-requested'},assertions:[]}");
        RegionReport.write(run, json("{runId:'failed',scenarioId:'failed-map'}"), result);
        String html = Files.readString(run.resolve("report.html"));
        assertTrue(html.contains("Status: failed"));
        assertTrue(html.indexOf("Render timed out") < html.indexOf("Aligned regional layers"));
        assertTrue(html.contains("Missing output: images/surface.png"));
        assertTrue(html.contains("World bounds are unavailable"));
        assertFalse(html.contains("src=\"images/surface.png\""));
        assertEquals("failed", result.get("status").getAsString());
    }

    @Test void hostileMetadataCannotEscapeHtmlOrEmbeddedJsonAndUnsafePathsNeverBecomeLinks() throws Exception {
        JsonObject manifest = json("{runId:'safe',captures:[{id:'bad',path:'javascript:alert(1)',status:'incomplete'}]}");
        manifest.addProperty("scenarioId", "</script><img src=x onerror=alert(1)>");
        RegionReport.write(run, manifest, json("{status:'failed',assertions:[]}"));
        String html = Files.readString(run.resolve("report.html"));
        assertFalse(html.contains("</script><img"));
        assertFalse(html.contains("href=\"javascript:"));
        assertFalse(html.contains("src=\"javascript:"));
        assertTrue(html.contains("&lt;/script&gt;"));
        for (String unsafe : new String[] {"../player-save/level.dat", "C:/private", "https://example.com", "/absolute", "a\\b", "a?b", "a#b"}) assertEquals("", RegionReport.safePath(unsafe));
    }

    private static JsonObject json(String value) { return JsonParser.parseString(value).getAsJsonObject(); }
}
