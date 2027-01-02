package com.github.intplex.earth.terrain;

import com.mojang.serialization.Codec;
import com.mojang.serialization.MapCodec;
import com.mojang.serialization.codecs.RecordCodecBuilder;

import java.util.Optional;

public record InlandWaterSettings(
        boolean enabled, int minWaterMonths, boolean waterSuppression, boolean waterInfill) {
    public static final boolean DEFAULT_ENABLED = true;
    public static final int DEFAULT_MIN_WATER_MONTHS = 10;
    public static final boolean DEFAULT_WATER_SUPPRESSION = true;
    public static final boolean DEFAULT_WATER_INFILL = true;
    public static final InlandWaterSettings DEFAULT =
            new InlandWaterSettings(
                    DEFAULT_ENABLED,
                    DEFAULT_MIN_WATER_MONTHS,
                    DEFAULT_WATER_SUPPRESSION,
                    DEFAULT_WATER_INFILL);
    public static final Codec<InlandWaterSettings> CODEC =
            RecordCodecBuilder.create(instance ->
                    instance.group(
                                    Codec.BOOL
                                            .optionalFieldOf("enabled", DEFAULT_ENABLED)
                                            .forGetter(InlandWaterSettings::enabled),
                                    Codec.intRange(1, 12)
                                            .optionalFieldOf(
                                                    "min_water_months", DEFAULT_MIN_WATER_MONTHS)
                                            .forGetter(InlandWaterSettings::minWaterMonths),
                                    Codec.BOOL
                                            .optionalFieldOf(
                                                    "water_suppression", DEFAULT_WATER_SUPPRESSION)
                                            .forGetter(InlandWaterSettings::waterSuppression),
                                    Codec.BOOL
                                            .optionalFieldOf("water_infill", DEFAULT_WATER_INFILL)
                                            .forGetter(InlandWaterSettings::waterInfill))
                            .apply(instance, InlandWaterSettings::new));

    // Resolve missing legacy values at decode time, not codec initialization time.
    // Always write the object back, even for defaults, so subsequent loads cannot
    // pick up different machine-local properties.
    public static final MapCodec<InlandWaterSettings> WORLDGEN_CODEC =
            CODEC.optionalFieldOf("inland_water")
                    .xmap(
                            value ->
                                    value.orElseGet(() ->
                                            loadFromRuntimeConfig(TerrainServices.runtimeConfig())),
                            Optional::of);

    public InlandWaterSettings(boolean enabled, int minWaterMonths) {
        this(enabled, minWaterMonths, DEFAULT_WATER_SUPPRESSION, DEFAULT_WATER_INFILL);
    }

    public InlandWaterSettings {
        if (minWaterMonths < 1 || minWaterMonths > 12) {
            throw new IllegalArgumentException(
                    "inland_water.min_water_months must be between 1 and 12");
        }
    }

    static InlandWaterSettings loadFromRuntimeConfig(TerrariumRuntimeConfig runtimeConfig) {
        TerrariumRuntimeConfig.InlandWaterConfig config = runtimeConfig.inlandWater();
        return new InlandWaterSettings(config.enabled(), config.minWaterMonths());
    }
}
