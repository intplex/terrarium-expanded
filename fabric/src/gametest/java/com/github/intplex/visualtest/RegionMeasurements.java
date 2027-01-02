package com.github.intplex.visualtest;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;

/** Numeric expectations apply only to scenes that declare them. */
final class RegionMeasurements {
    private RegionMeasurements() {}

    static void evaluate(JsonArray expectations, JsonObject diagnostics, JsonArray assertions) {
        JsonObject m = diagnostics.getAsJsonObject("measurements");
        for (JsonElement value : expectations) {
            JsonObject e = value.getAsJsonObject();
            String kind = e.get("kind").getAsString();
            if (kind.equals("active-earth-profile") || kind.equals("all-requested-chunks-full")) {
                continue;
            }
            JsonElement observed = JsonNull.INSTANCE;
            boolean passed = false;
            if (m != null) {
                switch (kind) {
                    case "surface-water-fraction" -> {
                        if (number(m, "waterColumns")
                                && number(m, "totalColumns")
                                && m.get("totalColumns").getAsLong() > 0) {
                            double fraction =
                                    m.get("waterColumns").getAsDouble()
                                            / m.get("totalColumns").getAsDouble();
                            observed = new JsonPrimitive(fraction);
                            passed =
                                    fraction >= e.get("min").getAsDouble()
                                            && fraction <= e.get("max").getAsDouble();
                        }
                    }
                    case "ground-height-range" -> {
                        observed = m.deepCopy();
                        if (number(m, "minGroundY")
                                && number(m, "maxGroundY")
                                && number(m, "unknownGroundColumns")
                                && number(m, "totalColumns")
                                && m.get("totalColumns").getAsLong() > 0) {
                            passed =
                                    m.get("minGroundY").getAsInt() >= e.get("minY").getAsInt()
                                            && m.get("maxGroundY").getAsInt()
                                                    <= e.get("maxY").getAsInt()
                                            && m.get("unknownGroundColumns").getAsDouble()
                                                            / m.get("totalColumns").getAsDouble()
                                                    <= e.get("maxUnknownFraction").getAsDouble();
                        }
                    }
                    case "neighbor-ground-step" -> {
                        observed =
                                m.has("maxNeighborGroundStep")
                                        ? m.get("maxNeighborGroundStep")
                                        : JsonNull.INSTANCE;
                        passed =
                                number(m, "maxNeighborGroundStep")
                                        && observed.getAsInt() <= e.get("maxStep").getAsInt();
                    }
                    case "sampled-biomes" -> {
                        JsonArray ids = m.getAsJsonArray("surfaceBiomeIds");
                        observed = ids == null ? JsonNull.INSTANCE : ids;
                        passed = ids != null;
                        if (ids != null) {
                            for (JsonElement id : e.getAsJsonArray("ids")) {
                                passed &= ids.contains(id);
                            }
                        }
                    }
                    case "structure-count" -> {
                        JsonObject counts = m.getAsJsonObject("structureCounts");
                        if (counts != null) {
                            String id = e.get("structureId").getAsString();
                            int count = counts.has(id) ? counts.get(id).getAsInt() : 0;
                            observed = new JsonPrimitive(count);
                            passed =
                                    count >= e.get("min").getAsInt()
                                            && count <= e.get("max").getAsInt();
                        }
                    }
                    default -> throw new IllegalArgumentException("Unknown expectation: " + kind);
                }
            }
            JsonObject a = new JsonObject();
            a.addProperty("id", "terrain:" + kind + ":" + assertions.size());
            a.addProperty("status", passed ? "passed" : "failed");
            a.addProperty("result", passed ? "passed" : "failed");
            a.add("expected", e.deepCopy());
            a.add("observed", observed);
            a.add("bounds", diagnostics.get("bounds"));
            a.addProperty("tolerance", "inclusive scenario limits; no implicit tolerance");
            a.addProperty(
                    "evidence",
                    "data/columns.json.gz; data/structures.json; manifest.json#diagnostics");
            assertions.add(a);
        }
    }

    private static boolean number(JsonObject m, String key) {
        return m.has(key) && m.get(key).isJsonPrimitive() && m.getAsJsonPrimitive(key).isNumber();
    }
}
