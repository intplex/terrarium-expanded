package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

class TerrainInvestigationEvidenceTest {
    @Test
    void extractionKeepsTheExistingSourceReferenceVersionAndNullableValues() {
        assertEquals(
                "production-source-reference-v11",
                TerrainInvestigationEvidence.SOURCE_REFERENCE_POLICY);
        assertNull(TerrainInvestigationEvidence.mappedWaterSurface(62, 63, true, null));
        assertEquals(
                Integer.MIN_VALUE,
                TerrainInvestigationEvidence.mappedWaterSurface(0, 63, false, Integer.MIN_VALUE));
    }

    @Test
    void issueSelectionsUseValidatedPlayerProfilesAndRealCaveOptions() throws Exception {
        java.nio.file.Path root =
                java.nio.file.Path.of(System.getProperty("user.dir")).toAbsolutePath();
        if (!java.nio.file.Files.isDirectory(root.resolve("datapacks/server-earth"))) {
            root = root.getParent();
        }
        try (var inputs =
                java.nio.file.Files.list(root.resolve("fabric/src/gametest/resources/scenarios"))) {
            for (var path :
                    inputs.filter(p -> p.getFileName().toString().startsWith("issue")).toList()) {
                var scenario = ScenarioDefinition.load(path, root);
                var profile = ScenarioDefinition.profile(scenario.resolvedPreset());
                assertEquals("vanilla", profile.get("biome_integration").getAsString());
                assertTrue(scenario.serverProperties().get("generate-structures").getAsBoolean());
                assertTrue(scenario.request().getAsJsonArray("additionalDatapacks").isEmpty());
                if (scenario.id().startsWith("issue7-cave-water")) {
                    assertTrue(profile.getAsJsonObject("generation").get("caves").getAsBoolean());
                    assertEquals(
                            !scenario.id().endsWith("aquifers-off"),
                            profile.getAsJsonObject("generation").get("aquifers").getAsBoolean());
                }
            }
        }
    }

    @Test
    void mappedWaterCeilingsMatchProductionOceanAndInlandRules() {
        assertEquals(62, TerrainInvestigationEvidence.mappedWaterSurface(61, 63, true, null));
        assertNull(TerrainInvestigationEvidence.mappedWaterSurface(62, 63, true, null));
        assertNull(TerrainInvestigationEvidence.mappedWaterSurface(100, 63, true, null));
        assertEquals(80, TerrainInvestigationEvidence.mappedWaterSurface(70, 63, false, 80));
        assertEquals(62, TerrainInvestigationEvidence.mappedWaterSurface(1, 63, true, 40));
        assertEquals(0, TerrainInvestigationEvidence.mappedWaterSurface(-1, 0, false, 0));
        assertEquals(20, TerrainInvestigationEvidence.permittedWaterCeiling(20, null, -64, 320));
        assertEquals(62, TerrainInvestigationEvidence.permittedWaterCeiling(20, 62, -64, 320));
        assertEquals(-64, TerrainInvestigationEvidence.permittedWaterCeiling(-100, -64, -64, 320));
        assertEquals(20, TerrainInvestigationEvidence.permittedWaterCeiling(20, -65, -64, 320));
        assertEquals(20, TerrainInvestigationEvidence.permittedWaterCeiling(20, 320, -64, 320));
    }

    @Test
    void positiveLandWithLoweredInlandBedDoesNotAcquireAnOceanCandidate() {
        assertNull(TerrainInvestigationEvidence.mappedWaterSurface(58, 63, false, null));
        assertEquals(61, TerrainInvestigationEvidence.mappedWaterSurface(58, 63, false, 61));
        assertEquals(40, TerrainInvestigationEvidence.mappedWaterSurface(1, 63, false, 40));
    }

    @Test
    void inlandMappedCeilingAndBandRemainDistinctFromOceanFloodEligibility() {
        Integer mappedLake = TerrainInvestigationEvidence.mappedWaterSurface(58, 63, false, 65);
        Integer oceanSeed =
                TerrainInvestigationEvidence.oceanRepairSeedSurface(58, 63, false, -64, 320);

        assertEquals(65, mappedLake);
        assertNull(oceanSeed, "An inland lake cannot seed source-producing cave repair");
        assertEquals(
                65,
                TerrainInvestigationEvidence.permittedWaterCeiling(58, mappedLake, -64, 320),
                "Generic diagnostic context must still include the legitimate mapped inland source band");
        assertEquals(
                58,
                TerrainInvestigationEvidence.permittedWaterCeiling(58, oceanSeed, -64, 320),
                "Ocean repair eligibility uses its own ceiling");
        assertEquals(59, TerrainInvestigationEvidence.inlandBandMin(58, 65, -64, 320));
    }

    @Test
    void oceanRepairSeedRequiresRawOceanSubmergenceAndAnInRangeSurface() {
        assertEquals(
                62, TerrainInvestigationEvidence.oceanRepairSeedSurface(58, 63, true, -64, 320));
        assertNull(TerrainInvestigationEvidence.oceanRepairSeedSurface(62, 63, true, -64, 320));
        assertNull(TerrainInvestigationEvidence.oceanRepairSeedSurface(58, 63, false, -64, 320));
        assertNull(TerrainInvestigationEvidence.oceanRepairSeedSurface(58, 63, true, 63, 320));
        assertNull(TerrainInvestigationEvidence.oceanRepairSeedSurface(58, 63, true, -64, 62));
    }

    @Test
    void inlandCandidateBandRequiresValidHeadAndBedWithoutObservingActualSupport() {
        assertEquals(-63, TerrainInvestigationEvidence.inlandBandMin(-64, -63, -64, 320));
        assertNull(TerrainInvestigationEvidence.inlandBandMin(58, null, -64, 320));
        assertNull(TerrainInvestigationEvidence.inlandBandMin(65, 65, -64, 320));
        assertNull(TerrainInvestigationEvidence.inlandBandMin(66, 65, -64, 320));
        assertNull(TerrainInvestigationEvidence.inlandBandMin(58, 320, -64, 320));
        assertNull(TerrainInvestigationEvidence.inlandBandMin(-65, 65, -64, 320));
        assertNull(TerrainInvestigationEvidence.inlandBandMin(Integer.MAX_VALUE, 65, -64, 320));
    }
}
