package com.github.intplex.earth.biome;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import net.minecraft.core.Holder;
import net.minecraft.core.HolderGetter;
import net.minecraft.core.HolderOwner;
import net.minecraft.core.HolderSet;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.tags.TagKey;
import net.minecraft.world.level.biome.Biome;

import org.junit.jupiter.api.Test;

import java.io.StringReader;
import java.util.Map;
import java.util.Optional;
import java.util.Set;

class EcoregionBiomeMappingsTest {
    private static final String HEADER = EcoregionBiomeMappings.CSV_HEADER;

    @Test
    void explicitVanillaLookupReachesRegistryWithoutRequiringAPlatformLoader() {
        HolderGetter<Biome> lookup =
                new HolderGetter<>() {
                    @Override
                    public Optional<Holder.Reference<Biome>> get(ResourceKey<Biome> key) {
                        throw new UnsupportedOperationException(
                                "fixture registry reached without a loader");
                    }

                    @Override
                    public Optional<HolderSet.Named<Biome>> get(TagKey<Biome> tag) {
                        return Optional.empty();
                    }
                };
        IllegalStateException failure =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                EcoregionBiomeMappings.resolveForBiomeLookup(
                                        lookup, BiomeIntegrationMode.VANILLA));
        Throwable cause = failure;
        while (cause.getCause() != null) {
            cause = cause.getCause();
        }
        assertEquals("fixture registry reached without a loader", cause.getMessage());
    }

    @Test
    void effectiveIntegrationModeUsesVanillaWhenAutoAndProvidersMissing() {
        assertEquals(
                BiomeIntegrationMode.VANILLA,
                EcoregionBiomeMappings.effectiveIntegrationMode(
                        BiomeIntegrationMode.AUTO, false, false));
    }

    @Test
    void effectiveIntegrationModeKeepsAutoWhenAnyProviderPresent() {
        assertEquals(
                BiomeIntegrationMode.AUTO,
                EcoregionBiomeMappings.effectiveIntegrationMode(
                        BiomeIntegrationMode.AUTO, true, false));
        assertEquals(
                BiomeIntegrationMode.AUTO,
                EcoregionBiomeMappings.effectiveIntegrationMode(
                        BiomeIntegrationMode.AUTO, false, true));
        assertEquals(
                BiomeIntegrationMode.AUTO,
                EcoregionBiomeMappings.effectiveIntegrationMode(
                        BiomeIntegrationMode.AUTO, false, false, true));
    }

    @Test
    void legacyExpandedModeDeserializesAsBiomesOPlenty() {
        assertEquals(
                BiomeIntegrationMode.BIOMES_O_PLENTY,
                BiomeIntegrationMode.fromSerializedName("expanded"));
    }

    @Test
    void naturesSpiritModeDeserializes() {
        assertEquals(
                BiomeIntegrationMode.NATURES_SPIRIT,
                BiomeIntegrationMode.fromSerializedName("natures_spirit"));
    }

    @Test
    void parseMappingsCsvParsesValidRows() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,, ,regions_unexplored:rainforest,90,natures_spirit:tropical_woods,80,minecraft:plains
                        #AABBCC,Other Eco,Other Biome,Palearctic,biomesoplenty:maple_woods,100,regions_unexplored:maple_forest,90,natures_spirit:maple_woodlands,80,minecraft:forest
                        """;

        Map<Integer, EcoregionBiomeMappings.BiomeSelectionIds> mappings =
                EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv));

        assertEquals(2, mappings.size());
        assertEquals(
                Identifier.parse("minecraft:plains"), mappings.get(0x112233).fallbackBiomeId());
        assertEquals(
                Identifier.parse("regions_unexplored:rainforest"),
                mappings.get(0x112233)
                        .providerBiomes()
                        .get(EcoregionBiomeMappings.BiomeProvider.REGIONS_UNEXPLORED)
                        .biomeId());
        assertEquals(
                Identifier.parse("biomesoplenty:maple_woods"),
                mappings.get(0xAABBCC)
                        .providerBiomes()
                        .get(EcoregionBiomeMappings.BiomeProvider.BIOMES_O_PLENTY)
                        .biomeId());
        assertEquals(
                Identifier.parse("natures_spirit:maple_woodlands"),
                mappings.get(0xAABBCC)
                        .providerBiomes()
                        .get(EcoregionBiomeMappings.BiomeProvider.NATURES_SPIRIT)
                        .biomeId());
    }

    @Test
    void parseMappingsCsvRejectsLegacyHeader() {
        String csv =
                """
                UNIQUE_ECOREGION_COLOR,MINECRAFT_BIOME
                #112233,minecraft:plains
                """;

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () -> EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv)));
        assertTrue(exception.getMessage().contains("expected " + HEADER));
    }

    @Test
    void parseMappingsCsvRejectsBlankBiome() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,biomesoplenty:maple_woods,100,regions_unexplored:maple_forest,90,natures_spirit:maple_woodlands,80,
                        """;

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () -> EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv)));
        assertTrue(exception.getMessage().contains("Blank MINECRAFT_BIOME"));
    }

    @Test
    void parseMappingsCsvAcceptsBlankProviderBiomesAndPriorities() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,,,,,,,minecraft:plains
                        """;

        Map<Integer, EcoregionBiomeMappings.BiomeSelectionIds> mappings =
                EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv));
        assertEquals(
                Identifier.parse("minecraft:plains"), mappings.get(0x112233).fallbackBiomeId());
        assertTrue(mappings.get(0x112233).providerBiomes().isEmpty());
    }

    @Test
    void parseMappingsCsvRejectsBlankPriorityForProviderBiome() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,biomesoplenty:maple_woods,,regions_unexplored:maple_forest,90,natures_spirit:maple_woodlands,80,minecraft:forest
                        """;

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () -> EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv)));
        assertTrue(exception.getMessage().contains("Blank BIOMES_O_PLENTY_BIOME_PRIORITY"));
    }

    @Test
    void parseMappingsCsvRejectsPriorityWithoutProviderBiome() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,,100,regions_unexplored:maple_forest,90,natures_spirit:maple_woodlands,80,minecraft:forest
                        """;

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () -> EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv)));
        assertTrue(
                exception
                        .getMessage()
                        .contains("Blank BIOMES_O_PLENTY_BIOME with nonblank priority"));
    }

    @Test
    void parseMappingsCsvHandlesQuotedBiomeNameWithComma() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,"Mediterranean Forests, Woodlands & Scrub",Nearctic,biomesoplenty:maple_woods,100,regions_unexplored:maple_forest,90,natures_spirit:chaparral,80,minecraft:forest
                        """;

        Map<Integer, EcoregionBiomeMappings.BiomeSelectionIds> mappings =
                EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv));
        assertEquals(
                Identifier.parse("minecraft:forest"), mappings.get(0x112233).fallbackBiomeId());
    }

    @Test
    void cataloguePreservesQuotedMetadataAlongsideBiomeSelections() {
        String csv =
                HEADER
                        + """

                        #112233,"Eco ""quoted"", name","Biome ""quoted"", name","Realm ""quoted"", name",,,,,,,minecraft:plains
                        """;

        EcoregionBiomeMappings.MappingCatalogue catalogue =
                EcoregionBiomeMappings.parseCatalogueCsv(new StringReader(csv));
        EcoregionBiomeMappings.EcoregionMetadata metadata = catalogue.metadata().get(0x112233);

        assertEquals("Eco \"quoted\", name", metadata.ecoregionName());
        assertEquals("Biome \"quoted\", name", metadata.biomeName());
        assertEquals("Realm \"quoted\", name", metadata.realm());
        assertEquals(
                Identifier.parse("minecraft:plains"),
                catalogue.biomeSelections().get(0x112233).fallbackBiomeId());
        assertThrows(UnsupportedOperationException.class, () -> catalogue.metadata().clear());
        assertThrows(
                UnsupportedOperationException.class, () -> catalogue.biomeSelections().clear());
    }

    @Test
    void parseMappingsCsvRejectsConflictingDuplicateMetadata() {
        for (String metadata :
                new String[] {
                    "Other Eco,Test Biome,Nearctic",
                    "Test Eco,Other Biome,Nearctic",
                    "Test Eco,Test Biome,Palearctic"
                }) {
            String csv =
                    HEADER
                            + "\n"
                            + "#112233,Test Eco,Test Biome,Nearctic,,,,,,,minecraft:plains\n"
                            + "#112233,"
                            + metadata
                            + ",,,,,,,minecraft:plains\n";

            IllegalStateException exception =
                    assertThrows(
                            IllegalStateException.class,
                            () -> EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv)));
            assertTrue(exception.getMessage().contains("Conflicting ecoregion metadata"));
        }
    }

    @Test
    void catalogueAcceptsIdenticalDuplicateColors() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,,,,,,,minecraft:plains
                        #112233,Test Eco,Test Biome,Nearctic,,,,,,,minecraft:plains
                        """;

        EcoregionBiomeMappings.MappingCatalogue catalogue =
                EcoregionBiomeMappings.parseCatalogueCsv(new StringReader(csv));

        assertEquals(1, catalogue.biomeSelections().size());
        assertEquals(1, catalogue.metadata().size());
    }

    @Test
    void ecoregionNameForColorUsesSourceNameAndLeavesUnknownColorsEmpty() {
        assertEquals(
                "Changjiang Plain evergreen forests",
                EcoregionBiomeMappings.ecoregionNameForColor(0x004928).orElseThrow());
        assertTrue(EcoregionBiomeMappings.ecoregionNameForColor(0x000000).isEmpty());
    }

    @Test
    void parseMappingsCsvRejectsInvalidProviderBiome() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,not a biome,100,regions_unexplored:maple_forest,90,natures_spirit:maple_woodlands,80,minecraft:plains
                        """;

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () -> EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv)));
        assertTrue(exception.getMessage().contains("Invalid BIOMES_O_PLENTY_BIOME"));
    }

    @Test
    void parseMappingsCsvRejectsWrongProviderNamespace() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,biomesoplenty:maple_woods,100,minecraft:plains,90,natures_spirit:maple_woodlands,80,minecraft:plains
                        """;

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () -> EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv)));
        assertTrue(exception.getMessage().contains("Invalid REGIONS_UNEXPLORED_BIOME namespace"));
    }

    @Test
    void parseMappingsCsvRejectsDuplicateProviderPriority() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,biomesoplenty:maple_woods,1,regions_unexplored:maple_forest,2,natures_spirit:maple_woodlands,2,minecraft:forest
                        """;

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () -> EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv)));
        assertTrue(exception.getMessage().contains("Duplicate provider biome priority 2"));
    }

    @Test
    void parseMappingsCsvRejectsConflictingDuplicateColor() {
        String csv =
                HEADER
                        + """

                        #112233,Test Eco,Test Biome,Nearctic,biomesoplenty:maple_woods,100,regions_unexplored:maple_forest,90,natures_spirit:maple_woodlands,80,minecraft:forest
                        #112233,Test Eco,Test Biome,Nearctic,biomesoplenty:origin_valley,100,regions_unexplored:maple_forest,90,natures_spirit:maple_woodlands,80,minecraft:forest
                        """;

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () -> EcoregionBiomeMappings.parseMappingsCsv(new StringReader(csv)));
        assertTrue(exception.getMessage().contains("Conflicting biome ids"));
    }

    @Test
    void resolveMappingsAutoUsesLowestPriorityLoadedProvider() {
        Holder<Biome> bopHolder = dummyBiomeHolder();
        Holder<Biome> regionsHolder = dummyBiomeHolder();
        Holder<Biome> fallbackHolder = dummyBiomeHolder();

        EcoregionBiomeMappings.ResolvedBiomeMapping resolved =
                EcoregionBiomeMappings.resolveMappings(
                        Map.of(0x010203, selection(100, 90)),
                        BiomeIntegrationMode.AUTO,
                        Set.of(
                                EcoregionBiomeMappings.BiomeProvider.BIOMES_O_PLENTY,
                                EcoregionBiomeMappings.BiomeProvider.REGIONS_UNEXPLORED),
                        biomeId -> {
                            if ("biomesoplenty:maple_woods".equals(biomeId.toString())) {
                                return bopHolder;
                            }
                            if ("regions_unexplored:maple_forest".equals(biomeId.toString())) {
                                return regionsHolder;
                            }
                            if ("minecraft:plains".equals(biomeId.toString())) {
                                return fallbackHolder;
                            }
                            return dummyBiomeHolder();
                        });

        assertEquals(regionsHolder, resolved.byColor().get(0x010203));
    }

    @Test
    void resolveMappingsAutoUsesNaturesSpiritWhenLowestPriorityLoadedProvider() {
        Holder<Biome> bopHolder = dummyBiomeHolder();
        Holder<Biome> regionsHolder = dummyBiomeHolder();
        Holder<Biome> naturesSpiritHolder = dummyBiomeHolder();
        Holder<Biome> fallbackHolder = dummyBiomeHolder();

        EcoregionBiomeMappings.ResolvedBiomeMapping resolved =
                EcoregionBiomeMappings.resolveMappings(
                        Map.of(0x010203, selection(100, 90, 80)),
                        BiomeIntegrationMode.AUTO,
                        Set.of(
                                EcoregionBiomeMappings.BiomeProvider.BIOMES_O_PLENTY,
                                EcoregionBiomeMappings.BiomeProvider.REGIONS_UNEXPLORED,
                                EcoregionBiomeMappings.BiomeProvider.NATURES_SPIRIT),
                        biomeId -> {
                            if ("biomesoplenty:maple_woods".equals(biomeId.toString())) {
                                return bopHolder;
                            }
                            if ("regions_unexplored:maple_forest".equals(biomeId.toString())) {
                                return regionsHolder;
                            }
                            if ("natures_spirit:maple_woodlands".equals(biomeId.toString())) {
                                return naturesSpiritHolder;
                            }
                            if ("minecraft:plains".equals(biomeId.toString())) {
                                return fallbackHolder;
                            }
                            return dummyBiomeHolder();
                        });

        assertEquals(naturesSpiritHolder, resolved.byColor().get(0x010203));
    }

    @Test
    void resolveMappingsAutoSkipsUnloadedProvider() {
        Holder<Biome> fallbackHolder = dummyBiomeHolder();
        Holder<Biome> regionsHolder = dummyBiomeHolder();

        EcoregionBiomeMappings.ResolvedBiomeMapping resolved =
                EcoregionBiomeMappings.resolveMappings(
                        Map.of(0x010203, selection(80, 90)),
                        BiomeIntegrationMode.AUTO,
                        Set.of(EcoregionBiomeMappings.BiomeProvider.REGIONS_UNEXPLORED),
                        biomeId -> {
                            if ("biomesoplenty:maple_woods".equals(biomeId.toString())) {
                                throw new IllegalStateException(
                                        "bop lookup should not happen when unloaded");
                            }
                            if ("regions_unexplored:maple_forest".equals(biomeId.toString())) {
                                return regionsHolder;
                            }
                            if ("minecraft:plains".equals(biomeId.toString())) {
                                return fallbackHolder;
                            }
                            return dummyBiomeHolder();
                        });

        assertEquals(regionsHolder, resolved.byColor().get(0x010203));
    }

    @Test
    void resolveMappingsAutoFallsBackWhenNoProvidersLoaded() {
        Holder<Biome> fallbackHolder = dummyBiomeHolder();

        EcoregionBiomeMappings.ResolvedBiomeMapping resolved =
                EcoregionBiomeMappings.resolveMappings(
                        Map.of(0x010203, selection(80, 90)),
                        BiomeIntegrationMode.AUTO,
                        Set.of(),
                        biomeId -> {
                            if ("minecraft:plains".equals(biomeId.toString())) {
                                return fallbackHolder;
                            }
                            if (biomeId.getNamespace().equals("minecraft")) {
                                return dummyBiomeHolder();
                            }
                            throw new IllegalStateException(
                                    "provider lookup should not happen when none are loaded");
                        });

        assertEquals(fallbackHolder, resolved.byColor().get(0x010203));
    }

    @Test
    void resolveMappingsInVanillaModeSkipsProviderLookup() {
        Holder<Biome> fallbackHolder = dummyBiomeHolder();

        EcoregionBiomeMappings.ResolvedBiomeMapping resolved =
                EcoregionBiomeMappings.resolveMappings(
                        Map.of(0x010203, selection(100, 90)),
                        BiomeIntegrationMode.VANILLA,
                        Set.of(
                                EcoregionBiomeMappings.BiomeProvider.BIOMES_O_PLENTY,
                                EcoregionBiomeMappings.BiomeProvider.REGIONS_UNEXPLORED),
                        biomeId -> {
                            if ("minecraft:plains".equals(biomeId.toString())) {
                                return fallbackHolder;
                            }
                            if (biomeId.getNamespace().equals("minecraft")) {
                                return dummyBiomeHolder();
                            }
                            throw new IllegalStateException(
                                    "provider lookup should not happen in vanilla mode");
                        });

        assertEquals(fallbackHolder, resolved.byColor().get(0x010203));
    }

    @Test
    void explicitProviderModeFailsFastWhenProviderBiomeMissing() {
        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                EcoregionBiomeMappings.resolveMappings(
                                        Map.of(0x010203, selection(100, 90)),
                                        BiomeIntegrationMode.REGIONS_UNEXPLORED,
                                        Set.of(),
                                        biomeId -> {
                                            if ("minecraft:plains".equals(biomeId.toString())) {
                                                return dummyBiomeHolder();
                                            }
                                            if ("regions_unexplored:maple_forest"
                                                    .equals(biomeId.toString())) {
                                                throw new IllegalStateException("missing");
                                            }
                                            return dummyBiomeHolder();
                                        }));
        assertTrue(exception.getMessage().contains("Unknown preferred biome id"));
    }

    @Test
    void explicitProviderModeUsesFallbackWhenProviderColumnBlank() {
        Holder<Biome> fallbackHolder = dummyBiomeHolder();
        EcoregionBiomeMappings.BiomeSelectionIds selection =
                new EcoregionBiomeMappings.BiomeSelectionIds(
                        Identifier.parse("minecraft:plains"), Map.of());

        EcoregionBiomeMappings.ResolvedBiomeMapping resolved =
                EcoregionBiomeMappings.resolveMappings(
                        Map.of(0x010203, selection),
                        BiomeIntegrationMode.REGIONS_UNEXPLORED,
                        Set.of(),
                        biomeId -> {
                            if ("minecraft:plains".equals(biomeId.toString())) {
                                return fallbackHolder;
                            }
                            return dummyBiomeHolder();
                        });

        assertEquals(fallbackHolder, resolved.byColor().get(0x010203));
    }

    @Test
    void explicitNaturesSpiritModeUsesNaturesSpiritBiome() {
        Holder<Biome> naturesSpiritHolder = dummyBiomeHolder();
        Holder<Biome> fallbackHolder = dummyBiomeHolder();

        EcoregionBiomeMappings.ResolvedBiomeMapping resolved =
                EcoregionBiomeMappings.resolveMappings(
                        Map.of(0x010203, selection(100, 90, 80)),
                        BiomeIntegrationMode.NATURES_SPIRIT,
                        Set.of(),
                        biomeId -> {
                            if ("natures_spirit:maple_woodlands".equals(biomeId.toString())) {
                                return naturesSpiritHolder;
                            }
                            if ("minecraft:plains".equals(biomeId.toString())) {
                                return fallbackHolder;
                            }
                            return dummyBiomeHolder();
                        });

        assertEquals(naturesSpiritHolder, resolved.byColor().get(0x010203));
    }

    @Test
    void explicitNaturesSpiritModeUsesFallbackWhenNaturesSpiritColumnBlank() {
        Holder<Biome> fallbackHolder = dummyBiomeHolder();
        EcoregionBiomeMappings.BiomeSelectionIds selection =
                new EcoregionBiomeMappings.BiomeSelectionIds(
                        Identifier.parse("minecraft:plains"), Map.of());

        EcoregionBiomeMappings.ResolvedBiomeMapping resolved =
                EcoregionBiomeMappings.resolveMappings(
                        Map.of(0x010203, selection),
                        BiomeIntegrationMode.NATURES_SPIRIT,
                        Set.of(),
                        biomeId -> {
                            if ("minecraft:plains".equals(biomeId.toString())) {
                                return fallbackHolder;
                            }
                            return dummyBiomeHolder();
                        });

        assertEquals(fallbackHolder, resolved.byColor().get(0x010203));
    }

    @Test
    void resolveMappingsFailsWhenPreferredBiomeHolderIsUnboundInAutoMode() {
        Holder<Biome> fallbackHolder = dummyBiomeHolder();
        Holder<Biome> unboundPreferredHolder =
                Holder.Reference.createStandAlone(
                        new HolderOwner<>() {},
                        ResourceKey.create(
                                Registries.BIOME,
                                Identifier.parse("regions_unexplored:maple_forest")));

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                EcoregionBiomeMappings.resolveMappings(
                                        Map.of(0x010203, selection(100, 90)),
                                        BiomeIntegrationMode.AUTO,
                                        Set.of(
                                                EcoregionBiomeMappings.BiomeProvider
                                                        .REGIONS_UNEXPLORED),
                                        biomeId -> {
                                            if ("minecraft:plains".equals(biomeId.toString())) {
                                                return fallbackHolder;
                                            }
                                            if ("regions_unexplored:maple_forest"
                                                    .equals(biomeId.toString())) {
                                                return unboundPreferredHolder;
                                            }
                                            return dummyBiomeHolder();
                                        }));

        assertTrue(!unboundPreferredHolder.isBound());
        assertTrue(exception.getMessage().contains("Unknown preferred biome id"));
    }

    @Test
    void resolveMappingsFailsWhenFallbackBiomeMissing() {
        EcoregionBiomeMappings.BiomeSelectionIds selection =
                new EcoregionBiomeMappings.BiomeSelectionIds(
                        Identifier.parse("minecraft:not_a_real_biome"), Map.of());

        IllegalStateException exception =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                EcoregionBiomeMappings.resolveMappings(
                                        Map.of(0x010203, selection),
                                        BiomeIntegrationMode.VANILLA,
                                        Set.of(),
                                        biomeId -> {
                                            throw new IllegalStateException("missing fallback");
                                        }));
        assertTrue(exception.getMessage().contains("Unknown fallback biome id"));
    }

    @Test
    void startupMappingLoadsExpectedGeneratedRows() {
        assertEquals(847, EcoregionBiomeMappings.requireColorToBiomeIds().size());
    }

    @Test
    void startupValidationAcceptsGeneratedMapping() {
        assertDoesNotThrow(EcoregionBiomeMappings::validateStartupBiomeMapping);
    }

    @Test
    void startupMappingUsesBiomesOPlenty12111BiomeIds() {
        Map<Integer, EcoregionBiomeMappings.BiomeSelectionIds> mappings =
                EcoregionBiomeMappings.requireColorToBiomeIds();
        Set<Identifier> removedBiomeIds =
                Set.of(
                        Identifier.parse("biomesoplenty:aspen_glade"),
                        Identifier.parse("biomesoplenty:grassland"),
                        Identifier.parse("biomesoplenty:jacaranda_glade"));

        assertTrue(
                mappings.values().stream()
                        .noneMatch(selection -> {
                            EcoregionBiomeMappings.ProviderBiome providerBiome =
                                    selection
                                            .providerBiomes()
                                            .get(
                                                    EcoregionBiomeMappings.BiomeProvider
                                                            .BIOMES_O_PLENTY);
                            return providerBiome != null
                                    && removedBiomeIds.contains(providerBiome.biomeId());
                        }));
        assertEquals(
                Identifier.parse("biomesoplenty:pumpkin_patch"), bopBiomeId(mappings, 0x005340));
        assertEquals(
                Identifier.parse("biomesoplenty:lavender_field"), bopBiomeId(mappings, 0x22BE00));
        assertEquals(Identifier.parse("biomesoplenty:subtropics"), bopBiomeId(mappings, 0xE9F079));
    }

    @Test
    void resolvedPossibleBiomesIncludeRiverAndFrozenRiver() {
        Map<Identifier, Holder<Biome>> holdersById = new java.util.HashMap<>();
        EcoregionBiomeMappings.ResolvedBiomeMapping resolved =
                EcoregionBiomeMappings.resolveMappings(
                        Map.of(
                                0x123456,
                                new EcoregionBiomeMappings.BiomeSelectionIds(
                                        Identifier.parse("minecraft:plains"), Map.of())),
                        BiomeIntegrationMode.AUTO,
                        Set.of(),
                        biomeId ->
                                holdersById.computeIfAbsent(
                                        biomeId, ignored -> dummyBiomeHolder()));

        assertTrue(resolved.possibleBiomes().contains(resolved.riverBiome()));
        assertTrue(resolved.possibleBiomes().contains(resolved.frozenRiverBiome()));
    }

    private static EcoregionBiomeMappings.BiomeSelectionIds selection(
            int bopPriority, int regionsPriority) {
        return selection(bopPriority, regionsPriority, 80);
    }

    private static EcoregionBiomeMappings.BiomeSelectionIds selection(
            int bopPriority, int regionsPriority, int naturesSpiritPriority) {
        return new EcoregionBiomeMappings.BiomeSelectionIds(
                Identifier.parse("minecraft:plains"),
                Map.of(
                        EcoregionBiomeMappings.BiomeProvider.BIOMES_O_PLENTY,
                        new EcoregionBiomeMappings.ProviderBiome(
                                Identifier.parse("biomesoplenty:maple_woods"), bopPriority),
                        EcoregionBiomeMappings.BiomeProvider.REGIONS_UNEXPLORED,
                        new EcoregionBiomeMappings.ProviderBiome(
                                Identifier.parse("regions_unexplored:maple_forest"),
                                regionsPriority),
                        EcoregionBiomeMappings.BiomeProvider.NATURES_SPIRIT,
                        new EcoregionBiomeMappings.ProviderBiome(
                                Identifier.parse("natures_spirit:maple_woodlands"),
                                naturesSpiritPriority)));
    }

    private static Identifier bopBiomeId(
            Map<Integer, EcoregionBiomeMappings.BiomeSelectionIds> mappings, int color) {
        return mappings.get(color)
                .providerBiomes()
                .get(EcoregionBiomeMappings.BiomeProvider.BIOMES_O_PLENTY)
                .biomeId();
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private static Holder<Biome> dummyBiomeHolder() {
        return (Holder<Biome>) (Holder) Holder.direct(new Object());
    }
}
