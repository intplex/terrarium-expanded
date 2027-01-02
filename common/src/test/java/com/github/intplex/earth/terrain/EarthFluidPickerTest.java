package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertTrue;

import net.minecraft.SharedConstants;
import net.minecraft.server.Bootstrap;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.levelgen.Aquifer;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

class EarthFluidPickerTest {
    private static final int SEA_LEVEL = 63;
    private static final Aquifer.FluidPicker LAVA_DELEGATE =
            (x, y, z) -> new Aquifer.FluidStatus(SEA_LEVEL, Blocks.LAVA.defaultBlockState());

    @BeforeAll
    static void bootstrapMinecraftRegistries() {
        SharedConstants.tryDetectVersion();
        Bootstrap.bootStrap();
    }

    @Test
    void dryModeFillsCaveVoidsBelowOceanColumns() {
        Aquifer.FluidPicker picker =
                EarthFluidPicker.create(
                        LAVA_DELEGATE,
                        SEA_LEVEL,
                        Blocks.WATER.defaultBlockState(),
                        true,
                        (x, z) -> 10);

        assertTrue(picker.computeFluid(0, 9, 0).at(9).is(Blocks.WATER));
        assertTrue(picker.computeFluid(0, 40, 0).at(40).is(Blocks.WATER));
        assertTrue(picker.computeFluid(0, 62, 0).at(62).is(Blocks.WATER));
    }

    @Test
    void dryModeKeepsUndergroundLandCavesDry() {
        Aquifer.FluidPicker picker =
                EarthFluidPicker.create(
                        LAVA_DELEGATE,
                        SEA_LEVEL,
                        Blocks.WATER.defaultBlockState(),
                        true,
                        (x, z) -> 80);

        assertTrue(picker.computeFluid(0, 40, 0).at(40).isAir());
    }

    @Test
    void shorelineIsNotMistakenForAColumnWithOceanAboveIt() {
        assertTrue(EarthFluidPicker.isSubmergedColumn(61, SEA_LEVEL));
        assertTrue(!EarthFluidPicker.isSubmergedColumn(62, SEA_LEVEL));
    }

    @Test
    void aquiferModeStillDelegatesBelowSolidTerrain() {
        Aquifer.FluidPicker picker =
                EarthFluidPicker.create(
                        LAVA_DELEGATE,
                        SEA_LEVEL,
                        Blocks.WATER.defaultBlockState(),
                        false,
                        (x, z) -> 80);

        assertTrue(picker.computeFluid(0, 40, 0).at(40).is(Blocks.LAVA));
    }

    @Test
    void loweredPositiveInlandBedDoesNotTurnItsCaveOrSurfaceBandIntoOcean() {
        Aquifer.FluidPicker picker =
                EarthFluidPicker.create(
                        LAVA_DELEGATE,
                        SEA_LEVEL,
                        Blocks.WATER.defaultBlockState(),
                        true,
                        (x, z) -> 57,
                        (x, z) -> false);
        assertTrue(picker.computeFluid(0, 40, 0).at(40).isAir());
        assertTrue(picker.computeFluid(0, 60, 0).at(60).isAir());
    }

    @Test
    void sourceOceanStillSubmergesCavesAndInlandAquifersStillDelegateWhenEnabled() {
        Aquifer.FluidPicker ocean =
                EarthFluidPicker.create(
                        LAVA_DELEGATE,
                        SEA_LEVEL,
                        Blocks.WATER.defaultBlockState(),
                        true,
                        (x, z) -> 57,
                        (x, z) -> true);
        assertTrue(ocean.computeFluid(0, 40, 0).at(40).is(Blocks.WATER));
        Aquifer.FluidPicker inland =
                EarthFluidPicker.create(
                        LAVA_DELEGATE,
                        SEA_LEVEL,
                        Blocks.WATER.defaultBlockState(),
                        false,
                        (x, z) -> 57,
                        (x, z) -> false);
        assertTrue(inland.computeFluid(0, 40, 0).at(40).is(Blocks.LAVA));
        assertTrue(inland.computeFluid(0, 60, 0).at(60).isAir());
    }
}
