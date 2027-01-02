package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

class RegionCacheFilesTest {
    @TempDir Path temporary;

    @Test
    void mapOnlyObservesCacheBytesWithoutPublishingANewSharedCopy() throws IOException {
        Path first = run("001");
        RegionCacheFiles.Session cold =
                RegionCacheFiles.restore(temporary, first, new JsonObject(), false);
        write(first, "terrarium/8/1/1.png", "temporary source bytes");
        JsonObject receipt = cold.finish();
        assertEquals("not-requested", receipt.get("sharedSnapshotPublication").getAsString());
        assertFalse(receipt.has("sharedSnapshot"));
        assertEquals(1, receipt.getAsJsonArray("after").size());
        Path identityRoot =
                temporary
                        .resolve("build/visual-test-cache")
                        .resolve(receipt.get("sourceIdentity").getAsString());
        try (var snapshots = Files.list(identityRoot)) {
            assertEquals(0, snapshots.count());
        }
        assertEquals(receipt, cold.finish(), "Repeated finalization must not publish a cache copy");
        assertTrue(Files.isRegularFile(first.resolve("cache-session.json")));
    }

    @Test
    void mapOnlyRestoresExistingDiagnosticSnapshotWithoutChangingIt() throws IOException {
        Path diagnostic = run("001");
        RegionCacheFiles.Session original =
                RegionCacheFiles.restore(temporary, diagnostic, new JsonObject());
        write(diagnostic, "terrarium/8/1/1.png", "existing diagnostic bytes");
        JsonObject existing = original.finish();
        Path retained = temporary.resolve(existing.get("sharedSnapshot").getAsString());
        String originalReceipt = Files.readString(retained.resolve("complete.json"));
        Path mapping = run("002");
        RegionCacheFiles.Session map =
                RegionCacheFiles.restore(temporary, mapping, new JsonObject(), false);
        assertEquals(
                "existing diagnostic bytes",
                Files.readString(cache(mapping).resolve("terrarium/8/1/1.png")));
        write(mapping, "terrarium/8/2/1.png", "new temporary map bytes");
        JsonObject receipt = map.finish();
        assertEquals(1, receipt.getAsJsonArray("restoredFrom").size());
        assertEquals(2, receipt.getAsJsonArray("after").size());
        assertFalse(Files.exists(retained.getParent().resolve("002")));
        assertEquals(originalReceipt, Files.readString(retained.resolve("complete.json")));
        assertFalse(Files.exists(retained.resolve("cache/terrarium/8/2/1.png")));
    }

    @Test
    void preservesTileBytesMissingMarkersAndLowerZoomDependenciesAcrossWarmRuns()
            throws IOException {
        Path first = run("001");
        RegionCacheFiles.Session cold =
                RegionCacheFiles.restore(temporary, first, new JsonObject());
        write(first, "terrarium/10/512/400.png", "terrain tile bytes");
        write(first, "terrarium/8/128/100.png", "recovery dependency");
        write(first, "surface_water/10/512/400.png.missing", "status=404\n");
        write(first, "terrarium/10/512/uncommitted.png.part", "incomplete download");
        JsonObject coldEvidence = cold.finish();
        assertEquals(3, coldEvidence.getAsJsonArray("after").size());
        Path second = run("002");
        RegionCacheFiles.Session warm =
                RegionCacheFiles.restore(temporary, second, new JsonObject());
        assertEquals(
                "terrain tile bytes",
                Files.readString(cache(second).resolve("terrarium/10/512/400.png")));
        assertEquals(
                "recovery dependency",
                Files.readString(cache(second).resolve("terrarium/8/128/100.png")));
        assertTrue(
                Files.isRegularFile(cache(second).resolve("surface_water/10/512/400.png.missing")));
        assertFalse(Files.exists(cache(second).resolve("terrarium/10/512/uncommitted.png.part")));
        JsonObject warmEvidence = warm.finish();
        assertEquals(coldEvidence.get("sourceIdentity"), warmEvidence.get("sourceIdentity"));
        assertEquals(1, warmEvidence.getAsJsonArray("restoredFrom").size());
        warmEvidence
                .getAsJsonArray("after")
                .forEach(value ->
                        assertEquals(
                                "unchanged-from-restored-cache",
                                value.getAsJsonObject().get("originObservation").getAsString()));
        assertEquals(
                warmEvidence,
                warm.finish(),
                "Finishing twice must not overwrite a retained snapshot");
    }

    @Test
    void isolatesCustomEndpointsAndNormalizesTheProductionTrailingSlash() throws IOException {
        JsonObject original = new JsonObject();
        original.addProperty("terrain_base_url", "https://example.test/a/");
        Path first = run("001");
        RegionCacheFiles.Session a = RegionCacheFiles.restore(temporary, first, original);
        write(first, "terrarium/8/1/1.png", "source a");
        a.finish();
        JsonObject equivalent = original.deepCopy();
        equivalent.addProperty("terrain_base_url", "https://example.test/a");
        Path second = run("002");
        RegionCacheFiles.restore(temporary, second, equivalent);
        assertTrue(Files.exists(cache(second).resolve("terrarium/8/1/1.png")));
        JsonObject different = original.deepCopy();
        different.addProperty("terrain_base_url", "https://example.test/b");
        Path third = run("003");
        RegionCacheFiles.restore(temporary, third, different);
        assertFalse(Files.exists(cache(third).resolve("terrarium/8/1/1.png")));
        JsonObject differentCoast = original.deepCopy();
        differentCoast.addProperty("coastline_base_url", "https://example.test/coasts/v2");
        Path fourth = run("004");
        RegionCacheFiles.restore(temporary, fourth, differentCoast);
        assertFalse(Files.exists(cache(fourth).resolve("terrarium/8/1/1.png")));
    }

    @Test
    void selectsLatestSnapshotWithoutResurrectingDeletedMissingMarkers() throws IOException {
        Path first = run("001");
        RegionCacheFiles.Session a = RegionCacheFiles.restore(temporary, first, new JsonObject());
        write(first, "terrarium/8/1/1.png.missing", "status=404");
        a.finish();
        Path second = run("002");
        RegionCacheFiles.Session b = RegionCacheFiles.restore(temporary, second, new JsonObject());
        Files.delete(cache(second).resolve("terrarium/8/1/1.png.missing"));
        write(second, "terrarium/8/1/1.png", "recovered tile");
        b.finish();
        Path third = run("003");
        RegionCacheFiles.restore(temporary, third, new JsonObject());
        assertFalse(Files.exists(cache(third).resolve("terrarium/8/1/1.png.missing")));
        assertEquals(
                "recovered tile", Files.readString(cache(third).resolve("terrarium/8/1/1.png")));
    }

    @Test
    void preservesTheModsStartupRegistryWhileRestoringCachedTiles() throws IOException {
        String registry = "terrain/bad_tile_registry/registry-v1-" + "A".repeat(43) + ".bin";
        Path first = run("001");
        write(first, registry, "first process initialization");
        RegionCacheFiles.Session cold =
                RegionCacheFiles.restore(temporary, first, new JsonObject());
        assertEquals(
                "first process initialization", Files.readString(cache(first).resolve(registry)));
        write(first, "terrarium/8/1/1.png", "cached terrain");
        cold.finish();
        Path second = run("002");
        write(second, registry, "current process initialization");
        RegionCacheFiles.Session warm =
                RegionCacheFiles.restore(temporary, second, new JsonObject());
        assertEquals(
                "current process initialization",
                Files.readString(cache(second).resolve(registry)));
        assertEquals(
                "cached terrain", Files.readString(cache(second).resolve("terrarium/8/1/1.png")));
        assertEquals(2, warm.finish().getAsJsonArray("before").size());
        Path third = run("003");
        write(third, "terrain/bad_tile_registry/unrecognized.bin", "not a startup registry");
        assertThrows(
                IOException.class,
                () -> RegionCacheFiles.restore(temporary, third, new JsonObject()));
    }

    @Test
    void rejectsModifiedSharedSnapshotBytesAndExistingRuntimeData() throws IOException {
        Path first = run("001");
        RegionCacheFiles.Session a = RegionCacheFiles.restore(temporary, first, new JsonObject());
        write(first, "terrarium/8/1/1.png", "original bytes");
        JsonObject receipt = a.finish();
        Path shared = temporary.resolve(receipt.get("sharedSnapshot").getAsString());
        Files.writeString(shared.resolve("cache/terrarium/8/1/1.png"), "modified bytes");
        Path second = run("002");
        assertThrows(
                IOException.class,
                () -> RegionCacheFiles.restore(temporary, second, new JsonObject()));
        Path third = run("003");
        write(third, "keep.txt", "existing data");
        assertThrows(
                IOException.class,
                () -> RegionCacheFiles.restore(temporary, third, new JsonObject()));
        assertEquals("existing data", Files.readString(cache(third).resolve("keep.txt")));
    }

    private Path run(String id) throws IOException {
        Path result =
                temporary.resolve("build/visual-tests").resolve(id).toAbsolutePath().normalize();
        Files.createDirectories(result.resolve("runtime"));
        return result;
    }

    private Path cache(Path run) {
        return run.resolve("runtime/cache/terrarium_expanded");
    }

    private void write(Path run, String path, String value) throws IOException {
        Path target = cache(run).resolve(path);
        Files.createDirectories(target.getParent());
        Files.writeString(target, value);
    }
}
