package com.github.intplex.visualtest;

import com.github.intplex.earth.EarthGenConfig;
import com.github.intplex.earth.biome.BiomeIntegrationMode;
import com.github.intplex.earth.biome.EcoregionBiomeMappings;
import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.mojang.serialization.JsonOps;

import net.minecraft.SharedConstants;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderGetter;
import net.minecraft.core.HolderLookup;
import net.minecraft.core.QuartPos;
import net.minecraft.core.registries.Registries;
import net.minecraft.data.registries.VanillaRegistries;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.biome.Biome;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;
import java.util.function.Function;

/** Surface-only production biome decisions, retaining one result per horizontal quart cell. */
public final class PreviewBiomes {
    public static final String MAPPING_RESOURCE =
            "/data/terrarium_expanded/ecoregions/color_biome_map.csv";
    public static final String TEMPERATURE_RESOURCE =
            "/data/terrarium_expanded/ocean/woa23_sst_1deg_surface_annual_1991_2020.i16le";
    private final EcoregionBiomeSource source;
    private final HolderGetter<Biome> registry;
    // Retain locality without growing with the entire regional area.
    private final Map<Long, String> cells =
            new LinkedHashMap<>(32768, 0.75f, true) {
                @Override
                protected boolean removeEldestEntry(Map.Entry<Long, String> entry) {
                    return size() > 32768;
                }
            };
    private int quartCellsSampled;
    private final JsonObject identity = new JsonObject();

    /** The source must use its constructor without an underground delegate. */
    public PreviewBiomes(EcoregionBiomeSource source, HolderGetter<Biome> registry) {
        this.source = Objects.requireNonNull(source, "source");
        this.registry = Objects.requireNonNull(registry, "registry");
    }

    public static PreviewBiomes load(EarthGenerationProfile profile, BiomeIntegrationMode mode) {
        return load(profile, mode, PreviewBiomes.class::getResourceAsStream);
    }

    static PreviewBiomes load(
            EarthGenerationProfile profile,
            BiomeIntegrationMode mode,
            Function<String, InputStream> resources) {
        if (mode != BiomeIntegrationMode.VANILLA && mode != BiomeIntegrationMode.AUTO) {
            throw new IllegalArgumentException(
                    "Surface biome preview supports only vanilla mappings; requested " + mode);
        }
        // This is Minecraft's real worldgen registry bootstrap, including registered biome values,
        // their placed/configured features and dependencies. It never constructs a server or world.
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
        JsonArray resourceIdentity = new JsonArray();
        resourceIdentity.add(resourceIdentity(MAPPING_RESOURCE, resources, -1));
        resourceIdentity.add(
                resourceIdentity(TEMPERATURE_RESOURCE, resources, 180 * 360 * Short.BYTES));
        HolderLookup.Provider provider = VanillaRegistries.createLookup();
        HolderLookup.RegistryLookup<Biome> lookup = provider.lookupOrThrow(Registries.BIOME);
        int maxTerrainY = EarthGenConfig.activeMaxTerrainY();
        EcoregionBiomeSource source =
                new EcoregionBiomeSource(lookup, profile, BiomeIntegrationMode.VANILLA);
        if (EarthGenConfig.activeMaxTerrainY() != maxTerrainY
                || EarthGenConfig.activeZoom() != profile.zoom()
                || EarthGenConfig.activeMaxMountainY()
                        != Math.min(profile.maxMountainY(), maxTerrainY)
                || EarthGenConfig.activeOceanFloorY() != profile.oceanFloorY()
                || EarthGenConfig.activeSeaLevel() != profile.seaLevel()
                || EarthGenConfig.activeBelowSeaHeightMode() != profile.belowSeaHeightMode()
                || EarthGenConfig.activeAboveSeaHeightMode() != profile.aboveSeaHeightMode()) {
            throw new IllegalStateException(
                    "Surface biome construction changed the intended effective Earth profile");
        }
        PreviewBiomes result = new PreviewBiomes(source, lookup);
        JsonObject identity = result.identity;
        identity.addProperty("label", "Surface biome source");
        identity.addProperty("policy", "surface-only-no-underground-delegate-v1");
        identity.addProperty("quartRule", "floorDiv(block,4); production QuartPos.toBlock origin");
        identity.addProperty("quartY", 0);
        identity.addProperty(
                "quartYMeaning",
                "Ignored by this surface-only source; not an observed generated-chunk height");
        identity.addProperty(
                "bootstrap", "net.minecraft.data.registries.VanillaRegistries.createLookup");
        identity.addProperty("minecraftVersion", SharedConstants.getCurrentVersion().name());
        identity.addProperty("requestedIntegration", mode.serializedName());
        identity.addProperty("effectiveIntegration", BiomeIntegrationMode.VANILLA.serializedName());
        identity.add("resources", resourceIdentity);

        JsonArray registryEntries = new JsonArray();
        var ops = provider.createSerializationContext(JsonOps.INSTANCE);
        lookup.listElements()
                .sorted(
                        java.util.Comparator.comparing(
                                holder -> holder.key().identifier().toString()))
                .forEach(holder -> {
                    JsonObject entry = new JsonObject();
                    entry.addProperty("id", result.registeredId(holder));
                    var encoded = Biome.DIRECT_CODEC.encodeStart(ops, holder.value()).getOrThrow();
                    entry.addProperty(
                            "valueSha256",
                            digest(canonical(encoded).toString().getBytes(StandardCharsets.UTF_8)));
                    registryEntries.add(entry);
                });
        identity.add("registry", registryEntries);
        identity.addProperty(
                "registrySha256",
                digest(registryEntries.toString().getBytes(StandardCharsets.UTF_8)));
        JsonArray mappingEntries = new JsonArray();
        source.baseBiomeMappings().entrySet().stream()
                .sorted(Map.Entry.comparingByKey())
                .forEach(entry -> {
                    JsonObject row = new JsonObject();
                    row.addProperty(
                            "color", String.format(java.util.Locale.ROOT, "#%06x", entry.getKey()));
                    String actual = result.registeredId(entry.getValue());
                    String expected =
                            EcoregionBiomeMappings.requireColorToBiomeIds()
                                    .get(entry.getKey())
                                    .fallbackBiomeId()
                                    .toString();
                    if (!actual.equals(expected)) {
                        throw new IllegalStateException(
                                "Vanilla ecoregion mapping selected "
                                        + actual
                                        + " instead of "
                                        + expected);
                    }
                    row.addProperty("biomeId", actual);
                    mappingEntries.add(row);
                });
        source.possibleBiomes().forEach(result::registeredId);
        identity.add("resolvedMappings", mappingEntries);
        identity.addProperty(
                "resolvedMappingsSha256",
                digest(mappingEntries.toString().getBytes(StandardCharsets.UTF_8)));
        return result;
    }

    public String idAt(int blockX, int blockZ) {
        int quartX = QuartPos.fromBlock(blockX);
        int quartZ = QuartPos.fromBlock(blockZ);
        long key = ((long) quartX << 32) ^ (quartZ & 0xffffffffL);
        String cached = cells.get(key);
        if (cached != null) {
            return cached;
        }
        try {
            String id = registeredId(source.getNoiseBiome(quartX, 0, quartZ, null));
            cells.put(key, id);
            quartCellsSampled++;
            return id;
        } catch (RuntimeException failure) {
            throw new IllegalStateException(
                    "Surface biome source failed: blockX="
                            + blockX
                            + " blockZ="
                            + blockZ
                            + " quartX="
                            + quartX
                            + " quartZ="
                            + quartZ
                            + " sourceBlockX="
                            + QuartPos.toBlock(quartX)
                            + " sourceBlockZ="
                            + QuartPos.toBlock(quartZ),
                    failure);
        }
    }

    public int quartCellsSampled() {
        return quartCellsSampled;
    }

    public JsonObject identity() {
        return identity.deepCopy();
    }

    private String registeredId(Holder<Biome> holder) {
        if (holder == null || !holder.isBound()) {
            throw new IllegalStateException(
                    "Surface source returned a missing or unbound biome holder");
        }
        var key =
                holder.unwrapKey()
                        .orElseThrow(() ->
                                new IllegalStateException(
                                        "Surface source returned an unregistered biome holder"));
        if (registry.get(key).filter(registered -> registered == holder).isEmpty()) {
            throw new IllegalStateException(
                    "Surface source biome holder is absent from the loaded registry: "
                            + key.identifier());
        }
        return key.identifier().toString();
    }

    private static JsonObject resourceIdentity(
            String path, Function<String, InputStream> resources, int expectedLength) {
        try (InputStream stream = resources.apply(path)) {
            if (stream == null) {
                throw new IllegalStateException("Missing surface biome resource: " + path);
            }
            byte[] bytes = stream.readAllBytes();
            if (expectedLength >= 0 && bytes.length != expectedLength) {
                throw new IllegalStateException(
                        "Invalid surface biome resource length: "
                                + path
                                + " expected="
                                + expectedLength
                                + " actual="
                                + bytes.length);
            }
            JsonObject result = new JsonObject();
            result.addProperty("resource", path);
            result.addProperty("bytes", bytes.length);
            result.addProperty("sha256", digest(bytes));
            return result;
        } catch (IOException failure) {
            throw new IllegalStateException("Cannot read surface biome resource: " + path, failure);
        }
    }

    private static String digest(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    private static JsonElement canonical(JsonElement value) {
        if (value.isJsonObject()) {
            JsonObject result = new JsonObject();
            value.getAsJsonObject().entrySet().stream()
                    .sorted(Map.Entry.comparingByKey())
                    .forEach(entry -> result.add(entry.getKey(), canonical(entry.getValue())));
            return result;
        }
        if (value.isJsonArray()) {
            JsonArray result = new JsonArray();
            value.getAsJsonArray().forEach(item -> result.add(canonical(item)));
            return result;
        }
        return value.deepCopy();
    }
}
