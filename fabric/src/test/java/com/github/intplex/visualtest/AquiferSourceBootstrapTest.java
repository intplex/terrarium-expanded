package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.terrain.SourceInputInventory;
import com.github.intplex.earth.terrain.SourceInputObservation;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

class AquiferSourceBootstrapTest {
    @TempDir Path temporary;

    @Test
    void ordinaryAndOtherVerificationRunsInstallNoObserver() throws Exception {
        var scope = new AquiferSourceBootstrap.Scope();
        assertNull(scope.start(null));
        assertFalse(SourceInputObservation.enabled());
        Path input = temporary.resolve("request.json");
        Files.writeString(input, "{\"probes\":[\"caves\"]}");
        assertNull(scope.start(input));
        assertFalse(SourceInputObservation.enabled());
    }

    @Test
    void preLaunchAndHeadlessSetupReuseOneScopeIncludingEarlyDecodedResources() throws Exception {
        Path input = temporary.resolve("request.json");
        Files.writeString(input, "{\"probes\":[\"aquifers\"]}");
        var scope = new AquiferSourceBootstrap.Scope();
        try (SourceInputInventory early = scope.start(input)) {
            String csv =
                    SourceInputObservation.resource(
                            "ecoregion-mapping",
                            "/data/ecoregions/color_biome_map.csv",
                            new byte[] {1, 2});
            String rules =
                    SourceInputObservation.resource(
                            "recovery-rules",
                            "/data/terrain/bad_tile_recovery.geojson",
                            new byte[] {3, 4, 5});
            assertSame(early, scope.start(input));
            SourceInputObservation.resourceIdentity(
                    "ecoregion-mapping", "/data/ecoregions/color_biome_map.csv", csv, 2);
            SourceInputObservation.resourceIdentity(
                    "recovery-rules", "/data/terrain/bad_tile_recovery.geojson", rules, 3);
            var inventory = early.toJson();
            assertEquals(2, inventory.get("recordCount").getAsInt());
            assertTrue(inventory.get("stableBatchIdentity").getAsBoolean());
            for (var value : inventory.getAsJsonArray("records")) {
                var record = value.getAsJsonObject();
                assertEquals(2, record.get("observations").getAsInt());
                assertEquals("decoded", record.getAsJsonArray("outcomes").get(0).getAsString());
            }
        }
        assertFalse(SourceInputObservation.enabled());
    }

    @Test
    void bootstrapBytecodeDoesNotResolveGameOrSessionClasses() throws Exception {
        for (String name :
                new String[] {
                    "AquiferSourceBootstrap.class", "AquiferSourceBootstrap$Scope.class"
                }) {
            try (var input = AquiferSourceBootstrap.class.getResourceAsStream(name)) {
                assertNotNull(input);
                String bytecode = new String(input.readAllBytes(), StandardCharsets.ISO_8859_1);
                assertFalse(bytecode.contains("net/minecraft/"));
                assertFalse(bytecode.contains("VerificationSession"));
                assertFalse(bytecode.contains("HeadlessVisualTest"));
            }
        }
    }

    @Test
    void waterPlacementAloneInstallsTheEarlyGenerationInventory() throws Exception {
        Path input = temporary.resolve("water.json");
        Files.writeString(input, "{\"probes\":[\"water-placement\"]}");
        try (SourceInputInventory source = new AquiferSourceBootstrap.Scope().start(input)) {
            assertNotNull(source);
            assertTrue(SourceInputObservation.enabled());
            assertEquals("minecraft-generation", source.toJson().get("phase").getAsString());
        }
        assertFalse(SourceInputObservation.enabled());
    }
}
