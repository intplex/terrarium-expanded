package com.github.intplex.visualtest;

import com.github.intplex.earth.biome.BiomeIntegrationMode;
import com.github.intplex.earth.biome.EcoregionBiomeSource;
import com.github.intplex.earth.terrain.ArcticTerrainFixture;
import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.github.intplex.earth.terrain.EarthSamplingFacade;
import com.github.intplex.earth.terrain.MappedWaterPolicy;
import com.github.intplex.earth.terrain.SourceInputInventory;
import com.github.intplex.earth.terrain.TerrainService;
import com.github.intplex.earth.terrain.TerrainServices;
import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.mojang.serialization.JsonOps;

import net.minecraft.SharedConstants;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderGetter;
import net.minecraft.core.HolderSet;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.Bootstrap;
import net.minecraft.tags.TagKey;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.levelgen.DensityFunction;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Optional;

/** Cold-process checks cannot inherit a registry bootstrap from another test class. */
public final class PreviewBootstrapProcess {
    private PreviewBootstrapProcess() {}

    public static void main(String[] arguments) throws Exception {
        String mode = arguments[0];
        Path runtime = Path.of(arguments[1]), output = Path.of(arguments[2]);
        long started = System.nanoTime();
        PreviewBootstrap.initialize(!mode.equals("terrain"));
        double bootstrapSeconds = (System.nanoTime() - started) / 1_000_000_000.0;
        JsonObject result = new JsonObject();
        result.addProperty("bootstrapSeconds", bootstrapSeconds);
        result.addProperty("minecraftVersion", SharedConstants.getCurrentVersion().getName());
        try (SourceInputInventory inventory = SourceInputInventory.start("cold-preview-parity")) {
            ArcticTerrainFixture.install(runtime);
            result.add("columns", columns());
            if (mode.equals("biomes")) {
                verifyBiomes(result);
            }
            var field = Bootstrap.class.getDeclaredField("isBootstrapped");
            field.setAccessible(true);
            result.addProperty("registriesBootstrapped", field.getBoolean(null));
            result.add("sources", sourceIdentities(inventory));
        } finally {
            TerrainServices.shutdown();
        }
        result.addProperty("elapsedSeconds", (System.nanoTime() - started) / 1_000_000_000.0);
        Files.writeString(output, result.toString() + "\n");
    }

    private static JsonArray columns() {
        List<int[]> points = new ArrayList<>(ArcticTerrainFixture.oceanColumns());
        points.addAll(ArcticTerrainFixture.landColumns());
        int[] land = ArcticTerrainFixture.recoveredLandColumn();
        points.add(land);
        points.add(new int[] {land[0] + 13, land[1]});
        points.add(new int[] {land[0], land[1] + 11});
        points.add(new int[] {land[0] + 13, land[1] + 11});
        points.add(new int[] {land[0] + 14, land[1]});
        points.add(new int[] {land[0], land[1] + 12});
        points.add(new int[] {0, 0});
        JsonArray result = new JsonArray();
        for (int[] point : points) {
            int x = point[0], z = point[1];
            var view = TerrainService.chunkViewAt(x, z);
            int bed = view.effectiveSolidTopY(x, z);
            var trace =
                    EarthSamplingFacade.replayTerrainSample(
                            x, z, EarthSamplingFacade.LocalTileCaches.hotPathCaches());
            JsonObject row = new JsonObject();
            row.addProperty("x", x);
            row.addProperty("z", z);
            row.addProperty("terrainY", view.terrainY(x, z));
            row.addProperty("bed", bed);
            row.addProperty("ocean", view.oceanAt(x, z));
            row.addProperty(
                    "waterSurface",
                    MappedWaterPolicy.mappedWaterSurfaceY(bed, 63, view.oceanAt(x, z), false, 0));
            row.addProperty(
                    "densityAtBed",
                    TerrainService.envelopeDensityAtXYZ(
                            new DensityFunction.SinglePointContext(x, bed, z)));
            row.addProperty(
                    "densityAboveBed",
                    TerrainService.envelopeDensityAtXYZ(
                            new DensityFunction.SinglePointContext(x, bed + 1, z)));
            row.addProperty("meters", trace.effectiveMeters());
            row.addProperty("reason", trace.configuredOverride().reason());
            row.addProperty("sourceZoom", trace.configuredOverride().sourceZoom());
            result.add(row);
        }
        return result;
    }

    private static void verifyBiomes(JsonObject result) {
        EarthGenerationProfile profile =
                EarthGenerationProfile.CODEC
                        .codec()
                        .parse(
                                JsonOps.INSTANCE,
                                JsonParser.parseString(
                                        "{\"zoom\":8,\"inland_water\":{\"enabled\":false}}"))
                        .getOrThrow();
        PreviewBiomes biomes = PreviewBiomes.load(profile, BiomeIntegrationMode.VANILLA);
        result.addProperty("biome", biomes.idAt(0, 0));
        result.add("biomeIdentity", biomes.identity());
        HolderGetter<Biome> missing =
                new HolderGetter<>() {
                    @Override
                    public Optional<Holder.Reference<Biome>> get(ResourceKey<Biome> key) {
                        return Optional.empty();
                    }

                    @Override
                    public Optional<HolderSet.Named<Biome>> get(TagKey<Biome> key) {
                        return Optional.empty();
                    }
                };
        try {
            new EcoregionBiomeSource(missing, profile, BiomeIntegrationMode.VANILLA);
            throw new AssertionError("A missing biome registry must not produce a surface preview");
        } catch (IllegalStateException expected) {
            result.addProperty("missingRegistryRejected", true);
        }
    }

    private static JsonArray sourceIdentities(SourceInputInventory inventory) {
        List<JsonObject> rows = new ArrayList<>();
        for (var element : inventory.toJson().getAsJsonArray("records")) {
            JsonObject record = element.getAsJsonObject();
            JsonObject row = new JsonObject();
            for (String key : List.of("dataset", "zoom", "resource", "x", "y", "versions")) {
                if (record.has(key)) {
                    row.add(key, record.get(key).deepCopy());
                }
            }
            rows.add(row);
        }
        rows.sort(Comparator.comparing(JsonObject::toString));
        JsonArray result = new JsonArray();
        rows.forEach(result::add);
        return result;
    }
}
