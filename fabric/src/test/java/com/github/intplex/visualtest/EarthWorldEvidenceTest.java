package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.terrain.EarthGenerationProfile;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import com.mojang.serialization.JsonOps;

import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.ListTag;
import net.minecraft.nbt.NbtIo;
import net.minecraft.nbt.NbtOps;
import net.minecraft.nbt.StringTag;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Path;

class EarthWorldEvidenceTest {
    @TempDir Path directory;
    private static final String MIXED_PROFILE =
            """
            {
              "type":"terrarium_expanded:ecoregion_tiles", "biome_integration":"vanilla",
              "sea_level":1, "ocean_floor_y":0, "spawn_latitude":1, "spawn_longitude":1,
              "world_border":true,
              "generation":{"caves":true,"canyons":false,"extra_underground":false,
                            "aquifers":true,"lava_aquifers":false,"villages":false},
              "inland_water":{"enabled":false,"min_water_months":1}
            }
            """;

    @Test
    void decodesBooleanBytesByFieldWithoutChangingOneValuedNumbers() {
        JsonObject expected = JsonParser.parseString(MIXED_PROFILE).getAsJsonObject();
        CompoundTag source = (CompoundTag) JsonOps.INSTANCE.convertTo(NbtOps.INSTANCE, expected);
        // A byte-valued numeric field and a true boolean can both contain 1.
        // The field's codec supplies the type; a global 0/1-to-boolean rewrite would corrupt these
        // numbers.
        source.putByte("sea_level", (byte) 1);
        source.getCompound("inland_water").putByte("min_water_months", (byte) 1);
        CompoundTag original = source.copy();
        EarthGenerationProfile decoded = EarthWorldEvidence.decodeSavedProfile(source);
        assertEquals(
                EarthGenerationProfile.CODEC.codec().parse(JsonOps.INSTANCE, expected).getOrThrow(),
                decoded);
        assertTrue(decoded.worldBorder());
        assertTrue(decoded.worldgenToggles().caves());
        assertTrue(decoded.worldgenToggles().aquifers());
        assertFalse(decoded.worldgenToggles().canyons());
        assertFalse(decoded.worldgenToggles().lavaAquifers());
        assertFalse(decoded.inlandWater().enabled());
        assertEquals(1, decoded.seaLevel());
        assertEquals(1, decoded.inlandWater().minWaterMonths());
        assertEquals(1, decoded.spawnLatitude());
        assertEquals(original, source);
        JsonObject raw = NbtOps.INSTANCE.convertTo(JsonOps.INSTANCE, source).getAsJsonObject();
        assertTrue(raw.get("world_border").getAsJsonPrimitive().isNumber());
        assertTrue(raw.get("sea_level").getAsJsonPrimitive().isNumber());
        assertEquals(1, raw.get("world_border").getAsInt());
        assertEquals(1, raw.get("sea_level").getAsInt());
    }

    @Test
    void savedWorldVerificationReusesTypedProfileAndKeepsRawNbtJsonHonest() throws Exception {
        JsonObject source = JsonParser.parseString(MIXED_PROFILE).getAsJsonObject();
        JsonObject generator =
                JsonParser.parseString(
                                "{type:'minecraft:noise',settings:'terrarium_expanded:earth_overworld'}")
                        .getAsJsonObject();
        generator.add("biome_source", source);
        JsonObject overworld = new JsonObject();
        overworld.addProperty("type", "minecraft:overworld");
        overworld.add("generator", generator);
        JsonObject dimensions = new JsonObject();
        dimensions.add("minecraft:overworld", overworld);
        JsonObject preset = new JsonObject();
        preset.add("dimensions", dimensions);
        long seed = 9007199254740993L;
        CompoundTag settings = new CompoundTag();
        settings.putLong("seed", seed);
        settings.putBoolean("generate_features", true);
        settings.put("dimensions", JsonOps.INSTANCE.convertTo(NbtOps.INSTANCE, dimensions));
        CompoundTag packs = new CompoundTag();
        ListTag enabled = new ListTag();
        enabled.add(StringTag.valueOf("vanilla"));
        packs.put("Enabled", enabled);
        CompoundTag data = new CompoundTag();
        data.put("WorldGenSettings", settings);
        data.put("DataPacks", packs);
        CompoundTag root = new CompoundTag();
        root.put("Data", data);
        NbtIo.writeCompressed(root, directory.resolve("level.dat"));

        JsonObject evidence = EarthWorldEvidence.inspectSavedWorld(directory, seed, preset);
        assertEquals("water_only", evidence.get("aquifer_mode").getAsString());
        JsonObject options = evidence.getAsJsonObject("profile_options");
        assertTrue(options.get("world_border").getAsJsonPrimitive().isBoolean());
        assertTrue(options.get("world_border").getAsBoolean());
        assertTrue(options.getAsJsonObject("generation").get("caves").getAsBoolean());
        assertTrue(options.getAsJsonObject("generation").get("aquifers").getAsBoolean());
        assertFalse(options.getAsJsonObject("generation").get("canyons").getAsBoolean());
        assertFalse(options.getAsJsonObject("inland_water").get("enabled").getAsBoolean());
        assertEquals(1, options.get("sea_level").getAsInt());
        assertEquals(1, options.getAsJsonObject("inland_water").get("min_water_months").getAsInt());
        assertEquals(Long.toString(seed), evidence.get("saved_seed").getAsString());
        JsonObject rawSource =
                evidence.getAsJsonObject("saved_generator").getAsJsonObject("biome_source");
        assertTrue(
                rawSource
                        .getAsJsonObject("generation")
                        .get("caves")
                        .getAsJsonPrimitive()
                        .isNumber());
        assertEquals(1, rawSource.getAsJsonObject("generation").get("caves").getAsInt());
        assertEquals(0, rawSource.getAsJsonObject("generation").get("canyons").getAsInt());
        assertEquals(1, rawSource.get("sea_level").getAsInt());

        // The 1.21.1 CompoundTag getters return zero/false for missing or mistyped keys.
        settings.remove("generate_features");
        NbtIo.writeCompressed(root, directory.resolve("level.dat"));
        assertTrue(
                assertThrows(
                                IllegalStateException.class,
                                () -> EarthWorldEvidence.inspectSavedWorld(directory, seed, preset))
                        .getMessage()
                        .contains("generate_features"));
        settings.putBoolean("generate_features", false);
        settings.putString("seed", "0");
        NbtIo.writeCompressed(root, directory.resolve("level.dat"));
        assertTrue(
                assertThrows(
                                IllegalStateException.class,
                                () -> EarthWorldEvidence.inspectSavedWorld(directory, 0L, preset))
                        .getMessage()
                        .contains("seed"));
    }
}
