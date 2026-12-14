package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.*;
import org.junit.jupiter.api.Test;

class TerrainInvestigationEvidenceTest {
    @Test void issueSelectionsUseValidatedPlayerProfilesAndRealCaveOptions() throws Exception {
        java.nio.file.Path root = java.nio.file.Path.of(System.getProperty("user.dir")).toAbsolutePath();
        if (!java.nio.file.Files.isDirectory(root.resolve("datapacks/server-earth"))) root = root.getParent();
        try (var inputs = java.nio.file.Files.list(root.resolve("fabric/src/gametest/resources/scenarios"))) {
            for (var path : inputs.filter(p -> p.getFileName().toString().startsWith("issue")).toList()) {
                var scenario = ScenarioDefinition.load(path, root);
                var profile = ScenarioDefinition.profile(scenario.resolvedPreset());
                assertEquals("vanilla", profile.get("biome_integration").getAsString());
                assertTrue(scenario.serverProperties().get("generate-structures").getAsBoolean());
                assertTrue(scenario.request().getAsJsonArray("additionalDatapacks").isEmpty());
                if (scenario.id().startsWith("issue7-cave-water")) {
                    assertTrue(profile.getAsJsonObject("generation").get("caves").getAsBoolean());
                    assertEquals(!scenario.id().endsWith("aquifers-off"), profile.getAsJsonObject("generation").get("aquifers").getAsBoolean());
                }
            }
        }
    }

    @Test void mappedWaterCeilingsMatchProductionOceanAndInlandRules() {
        assertEquals(62, TerrainInvestigationEvidence.mappedWaterSurface(61, 63, null));
        assertNull(TerrainInvestigationEvidence.mappedWaterSurface(62, 63, null));
        assertNull(TerrainInvestigationEvidence.mappedWaterSurface(100, 63, null));
        assertEquals(80, TerrainInvestigationEvidence.mappedWaterSurface(70, 63, 80));
        assertEquals(62, TerrainInvestigationEvidence.mappedWaterSurface(1, 63, 40));
        assertEquals(0, TerrainInvestigationEvidence.mappedWaterSurface(-1, 0, 0));
        assertEquals(20, TerrainInvestigationEvidence.permittedWaterCeiling(20, null, -64, 320));
        assertEquals(62, TerrainInvestigationEvidence.permittedWaterCeiling(20, 62, -64, 320));
        assertEquals(-64, TerrainInvestigationEvidence.permittedWaterCeiling(-100, -64, -64, 320));
        assertEquals(20, TerrainInvestigationEvidence.permittedWaterCeiling(20, -65, -64, 320));
        assertEquals(20, TerrainInvestigationEvidence.permittedWaterCeiling(20, 320, -64, 320));
    }
}
