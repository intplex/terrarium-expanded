package com.github.intplex.visualtest;

import com.google.gson.Gson;
import com.google.gson.JsonObject;

import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.function.Function;

/** Immutable structure observations shared by ordinary diagnostics and the opt-in probe. */
final class StructuresDiagnostics {
    static final String POLICY = "structures-v1";

    private StructuresDiagnostics() {}

    record Candidate(boolean valid, String id, int chunkX, int chunkZ, WorldDiagnostics.Box box) {}

    record ChunkRecords(boolean full, List<Candidate> starts) {
        ChunkRecords {
            starts = List.copyOf(starts);
        }
    }

    /** Every required chunk is checked; no missing chunk is silently interpreted as zero starts. */
    static List<WorldDiagnostics.Structure> collect(
            RegionBounds bounds, Function<RegionBounds.Chunk, ChunkRecords> read) {
        Map<String, WorldDiagnostics.Structure> unique = new TreeMap<>();
        for (var chunk : bounds.requestedChunks("sequential")) {
            ChunkRecords observed = read.apply(chunk);
            if (observed == null || !observed.full()) {
                throw new IllegalStateException(
                        "Structure snapshot has no successful FULL chunk at "
                                + chunk.x()
                                + ","
                                + chunk.z());
            }
            for (Candidate candidate : observed.starts()) {
                if (!candidate.valid()) {
                    continue;
                }
                WorldDiagnostics.Box box = candidate.box();
                if (candidate.id() == null
                        || !candidate.id().matches("[a-z0-9_.-]+:[a-z0-9_./-]+")
                        || box == null
                        || box.minX() > box.maxXInclusive()
                        || box.minY() > box.maxYInclusive()
                        || box.minZ() > box.maxZInclusive()) {
                    throw new IllegalStateException("Invalid valid structure start record");
                }
                long x = (long) candidate.chunkX() * 16, z = (long) candidate.chunkZ() * 16;
                boolean inside =
                        x >= bounds.minX()
                                && x < bounds.maxXExclusive()
                                && z >= bounds.minZ()
                                && z < bounds.maxZExclusive();
                boolean intersects =
                        box.maxXInclusive() >= bounds.minX()
                                && box.minX() < bounds.maxXExclusive()
                                && box.maxZInclusive() >= bounds.minZ()
                                && box.minZ() < bounds.maxZExclusive();
                var start =
                        new WorldDiagnostics.Structure(
                                candidate.id(),
                                candidate.chunkX(),
                                candidate.chunkZ(),
                                box,
                                intersects,
                                inside);
                String key = candidate.id() + ":" + candidate.chunkX() + ":" + candidate.chunkZ();
                var previous = unique.putIfAbsent(key, start);
                if (previous != null && !previous.equals(start)) {
                    throw new IllegalStateException(
                            "Conflicting duplicate structure start: " + key);
                }
            }
        }
        return List.copyOf(unique.values());
    }

    static JsonObject footprint(RegionBounds bounds) {
        JsonObject footprint = WorldDiagnostics.caveBounds(bounds.toJson().getAsJsonObject("halo"));
        footprint.addProperty("chunkCount", bounds.requestedChunkCount());
        return footprint;
    }

    static JsonObject records(RegionBounds bounds, List<WorldDiagnostics.Structure> starts) {
        JsonObject record = new JsonObject();
        record.addProperty("schemaVersion", 1);
        record.addProperty("policyVersion", POLICY);
        record.addProperty(
                "scope",
                "valid unique starts in completed interior plus declared halo chunks; starts beyond halo may overlap interior and are not claimed complete");
        record.addProperty(
                "eligibilityContext",
                "Column booleans use actual biome tags minecraft:has_structure/ocean_monument and minecraft:is_ocean at surface sampleY; not the monument's full radius eligibility predicate");
        record.add(
                "blockBounds",
                WorldDiagnostics.caveBounds(bounds.toJson().getAsJsonObject("interior")));
        record.add("surveyedFootprint", footprint(bounds));
        record.add("starts", new Gson().toJsonTree(starts));
        return record;
    }
}
