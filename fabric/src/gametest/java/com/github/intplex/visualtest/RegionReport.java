package com.github.intplex.visualtest;

import com.google.gson.GsonBuilder;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.IOException;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Portable, offline review of retained observations. Writing a report never changes a test result. */
final class RegionReport {
    private static final Map<String, String> LAYERS = layers();
    private RegionReport() { }

    static void write(Path run, JsonObject manifest, JsonObject results) throws IOException {
        Files.createDirectories(run);
        JsonObject metadata = new JsonObject();
        JsonObject portableManifest = manifest.deepCopy();
        // A document cannot contain its own final hash. The external manifest
        // inventories this report after writing it; embedded inventory omits it.
        if (portableManifest.has("artifacts") && portableManifest.get("artifacts").isJsonArray()) {
            JsonArray externalArtifacts = portableManifest.getAsJsonArray("artifacts"), embedded = new JsonArray();
            for (JsonElement artifact : externalArtifacts) if (!artifact.isJsonObject() || !"report.html".equals(value(artifact.getAsJsonObject(), "path", ""))) embedded.add(artifact);
            portableManifest.add("artifacts", embedded);
        }
        metadata.add("manifest", portableManifest); metadata.add("results", results);
        JsonObject bounds = object(object(manifest, "region"), "interior");
        String status = value(results, "status", "incomplete");
        StringBuilder html = new StringBuilder("<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Terrarium region review</title>");
        html.append("<style>").append(STYLE).append("</style><body><main><h1>Terrarium region review</h1>");
        html.append("<p class=\"status ").append(escape(status)).append("\">Status: ").append(escape(status));
        if (results.has("failureCategory")) html.append(" · ").append(escape(value(results, "failureCategory", "")));
        html.append("</p><p>Run <code>").append(escape(value(manifest, "runId", value(results, "runId", "unknown")))).append("</code> · Scenario <code>")
            .append(escape(value(manifest, "scenarioId", value(results, "scenarioId", "unknown")))).append("</code></p>");
        if (results.has("failure")) details(html, "Failure", results.get("failure"), true);
        if (results.has("termination")) details(html, "Process termination", results.get("termination"), true);
        html.append("<h2>Completion and coverage</h2>");
        if (results.has("missingArtifacts")) details(html, "Required missing outputs", results.get("missingArtifacts"), true);
        if (results.has("stages")) details(html, "Stages and timings", results.get("stages"), true);
        details(html, "Generated region and halo", manifest.get("region"), true);
        html.append("<p class=\"notice\">A retained image or successfully written report does not establish a passed terrain test. Missing or partial observations remain explicit. All paths are relative to this bundle.</p>");
        html.append("<h2>Player settings and observation policy</h2><div class=\"columns\">");
        details(html, "Requested settings and seed", selected(manifest, "settings", "requestedSeed", "serverProperties"), true);
        details(html, "Actual Earth profile and dimension", manifest.get("world"), false);
        details(html, "Stabilization and observation ticks", selected(manifest, "stabilization", "stabilizationPolicy", "diagnostics", "squaremap", "save"), false);
        html.append("</div><h2>Aligned regional layers</h2>");
        if (bounds != null && bounds.has("minX") && bounds.has("minZ")) {
            html.append("<p><strong>North ↑ · East →</strong>. Raw pixel <code>(u,v)</code> represents world block <code>(")
                .append(escape(value(bounds, "minX", "?"))).append(" + u, ").append(escape(value(bounds, "minZ", "?")))
                .append(" + v)</code>. X increases east; Z increases south. Bounds are half-open. Each raw pixel is one block column.</p>");
            html.append("<p id=\"coordinate\" class=\"coordinate\" aria-live=\"polite\">Move over a regional map to inspect its absolute block coordinate.</p>");
        } else html.append("<p class=\"notice\">World bounds are unavailable; no coordinate coverage is claimed.</p>");
        html.append("<div class=\"maps\">");
        for (var layer : LAYERS.entrySet()) figure(html, run, layer.getKey(), layer.getValue(), bounds, true);
        figure(html, run, "data/vertical-section.png", "Selected vertical cave / fluid section (X versus Y at fixed Z; see policy)", null, false);
        for (String directory : List.of("data/cave-slices", "images/cave-slices")) {
            Path folder = run.resolve(directory);
            if (Files.isDirectory(folder, LinkOption.NOFOLLOW_LINKS)) {
                try (var paths = Files.list(folder)) {
                    for (Path file : paths.filter(p -> Files.isRegularFile(p, LinkOption.NOFOLLOW_LINKS) && p.getFileName().toString().endsWith(".png")).sorted().toList()) {
                        figure(html, run, relative(run, file), "Cave slice: " + file.getFileName(), bounds, true);
                    }
                }
            }
        }
        html.append("</div>");
        JsonObject calibration = object(manifest, "rendererCalibration");
        if (calibration != null) {
            html.append("<h3>Renderer calibration outside the scored terrain</h3><p>Synthetic vanilla material swatches verify renderer appearance. These blocks are outside the scored interior and are not generated-terrain evidence.</p>");
            JsonObject fixtureBounds = object(calibration, "bounds");
            if (fixtureBounds == null) fixtureBounds = object(calibration, "fixtureBounds");
            figure(html, run, "images/renderer-calibration.png", "Synthetic material calibration (its own bounds)", fixtureBounds, true);
            details(html, "Calibration states, material/color samples and coordinates", calibration, false);
        }
        html.append("<h3>Legends and extraction rules</h3>");
        JsonObject palette = readObject(run.resolve("data/biome-palette.json"));
        if (palette != null) {
            JsonObject colors = object(palette, "colors");
            if (colors != null) {
                html.append("<ul class=\"biomes\">");
                for (var entry : colors.entrySet()) {
                    String color = entry.getValue().isJsonPrimitive() ? entry.getValue().getAsString() : "";
                    if (!color.matches("#[0-9a-fA-F]{6}")) continue;
                    html.append("<li><span style=\"background:").append(color).append("\">&nbsp;</span> ").append(escape(entry.getKey())).append("</li>");
                }
                html.append("</ul>");
            }
            details(html, "Stable namespaced biome palette", palette, false);
        }
        html.append("<p>Heights use fixed extraction color limits; magenta or transparent unknown masks must be read with the numeric data. Surface colors can include canopy, snow, ice and structures. Biome identity comes from generated namespaced IDs, not surface color. Water under a solid roof is not exposed surface water.</p>");
        html.append("<p><a href=\"data/columns.json.gz\">Lossless column measurements</a> · <a href=\"data/structures.json\">Structure starts and bounds</a> · <a href=\"data/biome-palette.json\">Biome palette</a></p>");
        html.append("<h2>Fixed Minecraft captures</h2><p>Perspective images have their own visible footprint; they do not establish regional map coverage.</p><div class=\"maps\">");
        JsonArray captures = array(manifest, "captures");
        if (captures == null || captures.isEmpty()) html.append("<p class=\"missing\">No completed Minecraft captures recorded.</p>");
        else for (JsonElement element : captures) {
            if (!element.isJsonObject()) continue;
            JsonObject capture = element.getAsJsonObject();
            String id = value(capture, "id", "capture"), path = value(capture, "path", "captures/" + id + ".png");
            figure(html, run, path, "Minecraft: " + id + " (" + value(capture, "status", "incomplete") + ")", null, false);
            details(html, "Capture pose, readiness and ticks: " + id, capture, false);
        }
        html.append("</div><h2>Assertions and comparison</h2>");
        if (Files.isDirectory(run.resolve("capture-sessions")) || Boolean.getBoolean("terrarium.visualTest.liveReview"))
            html.append("<p><a href=\"review.html\">Live follow-up observations and receipts</a> · <a href=\"review-session.json\">Session state</a> · <a href=\"reviews/\">Coordinate-linked findings</a></p>");
        details(html, "Measured assertions (expected, observed and tolerance)", results.get("assertions"), true);
        details(html, "Baseline comparison", results.has("comparison") ? results.get("comparison") : results.get("baselineComparison"), true);
        JsonObject comparison = object(results, "comparison");
        if (comparison != null && List.of("passed", "failed").contains(value(comparison, "status", ""))) {
            html.append("<div class=\"maps\">");
            for (String name : List.of("baseline", "current", "comparison")) figure(html, run, "images/" + name + ".png", name, bounds, true);
            html.append("</div>");
        }
        html.append("<h2>Evidence and retention</h2><p><a href=\"manifest.json\">Manifest</a> · <a href=\"results.json\">Structured results</a> · <a href=\"scenario.json\">Scenario</a> · <a href=\"logs/\">Logs</a> · <a href=\"")
            .append(escape(safePath(value(manifest, "worldPath", "runtime/earth-world")))).append("/\">Retained world</a></p>");
        html.append("<p>The owned save remains at <code>").append(escape(value(manifest, "worldPath", "runtime/earth-world")))
            .append("</code>. Preserve the bundle before Gradle clean removes build outputs. No baseline is automatically approved.</p>");
        details(html, "Artifact inventory (final report hash is in manifest.json)", portableManifest.get("artifacts"), false);
        details(html, "Runtime, source data and fingerprints", selected(manifest, "runtime", "data", "comparability", "mappingRecoveryAssets"), false);
        // JSON is embedded rather than fetched so file:// viewing works offline.
        html.append("<script id=\"run-metadata\" type=\"application/json\">")
            .append(new GsonBuilder().create().toJson(metadata).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))
            .append("</script><script>").append(SCRIPT).append("</script></main></body></html>\n");
        Path target = run.resolve("report.html"), partial = run.resolve("report.html." + java.util.UUID.randomUUID() + ".partial");
        try { Files.writeString(partial, html); AtomicFiles.moveReplace(partial, target); }
        finally { Files.deleteIfExists(partial); }
    }

    private static void figure(StringBuilder html, Path run, String path, String title, JsonObject bounds, boolean regional) throws IOException {
        String safe = safePath(path);
        html.append("<figure><figcaption>").append(escape(title)).append("</figcaption>");
        if (safe.isEmpty() || !Files.isRegularFile(run.resolve(safe), LinkOption.NOFOLLOW_LINKS)) html.append("<p class=\"missing\">Missing output: ").append(escape(path)).append("</p>");
        else {
            html.append("<a href=\"").append(escape(safe)).append("\"><img loading=\"lazy\" src=\"").append(escape(safe)).append("\" alt=\"").append(escape(title)).append("\"");
            if (regional && bounds != null) html.append(" class=\"regional\" data-min-x=\"").append(escape(value(bounds, "minX", "0"))).append("\" data-min-z=\"").append(escape(value(bounds, "minZ", "0"))).append("\"");
            html.append("></a>");
        }
        html.append("</figure>");
    }

    private static void details(StringBuilder html, String title, JsonElement value, boolean open) {
        if (value == null || value.isJsonNull()) return;
        html.append("<details").append(open ? " open" : "").append("><summary>").append(escape(title)).append("</summary><pre>")
            .append(escape(new GsonBuilder().setPrettyPrinting().create().toJson(value))).append("</pre></details>");
    }
    private static JsonObject selected(JsonObject source, String... names) {
        JsonObject selected = new JsonObject();
        for (String name : names) if (source.has(name)) selected.add(name, source.get(name));
        return selected;
    }
    private static JsonObject object(JsonObject source, String key) { return source != null && source.has(key) && source.get(key).isJsonObject() ? source.getAsJsonObject(key) : null; }
    private static JsonArray array(JsonObject source, String key) { return source != null && source.has(key) && source.get(key).isJsonArray() ? source.getAsJsonArray(key) : null; }
    private static String value(JsonObject source, String key, String fallback) { return source != null && source.has(key) && source.get(key).isJsonPrimitive() ? source.get(key).getAsString() : fallback; }
    private static JsonObject readObject(Path file) throws IOException {
        if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) return null;
        try { JsonElement value = JsonParser.parseString(Files.readString(file)); return value.isJsonObject() ? value.getAsJsonObject() : null; }
        catch (RuntimeException invalid) { return null; }
    }
    private static String relative(Path run, Path file) { return run.relativize(file).toString().replace('\\', '/'); }
    static String safePath(String path) {
        if (path == null || path.isBlank() || path.startsWith("/") || path.indexOf(':') >= 0 || path.indexOf('\\') >= 0 || path.indexOf('?') >= 0 || path.indexOf('#') >= 0) return "";
        for (String component : path.split("/")) if (component.equals("..") || component.equals(".")) return "";
        return path;
    }
    static String escape(String value) { return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;").replace("'", "&#39;"); }
    private static Map<String, String> layers() {
        Map<String, String> result = new LinkedHashMap<>();
        result.put("images/surface.png", "Squaremap surface"); result.put("images/visible-height.png", "Visible block height (canopy included)");
        result.put("images/ground-height.png", "Accepted ground height"); result.put("images/height-hillshade.png", "Ground hillshade");
        result.put("images/unknown-ground.png", "Unknown ground mask"); result.put("images/surface-water.png", "Exposed surface water classes");
        result.put("images/water-surface-height.png", "Selected water top voxel Y"); result.put("images/water-floor-height.png", "Selected water floor voxel Y");
        result.put("images/surface-biomes.png", "Generated biome IDs"); result.put("images/chunk-grid.png", "Surface with 16-block chunk grid (presentation)");
        result.put("images/structure-starts.png", "Vanilla structure starts and bounds");
        return result;
    }
    private static final String STYLE = """
        :root{font-family:system-ui,sans-serif;color:#e6e9e5;background:#151a18;color-scheme:dark}body{margin:0}main{max-width:1500px;margin:auto;padding:24px}h1{margin-bottom:12px}h2{margin-top:36px;border-top:1px solid #3c4841;padding-top:16px}a{color:#90d6f5}code{overflow-wrap:anywhere}.status{font-size:1.4rem;font-weight:700;padding:14px;background:#4d431b;border-radius:5px}.passed{background:#20543b}.failed,.incomplete,.unsupported{background:#692d31}.notice,.missing{padding:12px;border:1px solid #907439;background:#302b20}.maps,.columns{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:18px}figure{margin:0;min-width:0;padding:10px;background:#202923}figcaption{font-weight:600;margin-bottom:9px}img{display:block;width:100%;height:auto;image-rendering:pixelated}details{min-width:0;margin:10px 0}summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:480px;overflow:auto;padding:12px;background:#101612;font-size:12px}.coordinate{position:sticky;top:0;z-index:1;padding:12px;background:#213a2d;border:1px solid #578269}p{line-height:1.5}
        """;
    private static final String SCRIPT = """
        const readout=document.getElementById('coordinate');
        for(const img of document.querySelectorAll('img.regional'))img.addEventListener('pointermove',event=>{
          if(!readout||!img.naturalWidth||!img.naturalHeight)return;
          const rect=img.getBoundingClientRect(),u=Math.min(img.naturalWidth-1,Math.max(0,Math.floor((event.clientX-rect.left)*img.naturalWidth/rect.width))),v=Math.min(img.naturalHeight-1,Math.max(0,Math.floor((event.clientY-rect.top)*img.naturalHeight/rect.height)));
          readout.textContent=`${img.alt}: pixel (${u}, ${v}) → world block X=${Number(img.dataset.minX)+u}, Z=${Number(img.dataset.minZ)+v}; north ↑, east →`;
        });
        """;
}
