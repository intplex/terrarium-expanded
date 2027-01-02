package com.github.intplex.earth;

import com.github.intplex.earth.biome.EcoregionBiomeMappings;
import com.github.intplex.earth.terrain.TerrainServices;
import com.github.intplex.earth.terrain.TileUnavailableException;

import net.minecraft.core.Holder;
import net.minecraft.world.level.biome.Biome;

import java.util.Map;
import java.util.Objects;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.RejectedExecutionException;

/**
 * Read-only Earth configuration snapshot. Projection is independent of the active runtime;
 * asynchronous data queries require an active service for the same source. Biome holders belong to
 * the source's registry lifetime; reacquire after world reload.
 */
public final class EarthContext {
    private final EarthProjection projection;
    private final String ecoregionSourceUrl;
    private final Map<Integer, Holder<Biome>> mappedBiomes;

    EarthContext(int zoom, String ecoregionSourceUrl, Map<Integer, Holder<Biome>> mappedBiomes) {
        this.projection = new EarthProjection(zoom);
        this.ecoregionSourceUrl = Objects.requireNonNull(ecoregionSourceUrl, "ecoregionSourceUrl");
        this.mappedBiomes = Map.copyOf(mappedBiomes);
    }

    public EarthProjection projection() {
        return projection;
    }

    /**
     * Samples only ecoregion data, never elevation, surface water, or generated chunks. Outside
     * Earth returns empty without fetching. An unknown/no-data color returns a present sample with
     * absent fields. Expected service or fetch failures complete exceptionally with {@link
     * TerrariumAPI.DataUnavailableException}. Each caller receives its own stage; cancellation
     * cannot cancel shared fetching.
     */
    public CompletionStage<Optional<EcoregionSample>> sampleEcoregion(int blockX, int blockZ) {
        if (!projection.containsBlock(blockX, blockZ)) {
            return CompletableFuture.completedFuture(Optional.empty());
        }
        return TerrainServices.sampleEcoregionColorAsync(
                        blockX, blockZ, projection.zoom(), ecoregionSourceUrl)
                .handle((color, failure) -> {
                    if (failure != null) {
                        Throwable cause = failure;
                        while (cause instanceof CompletionException && cause.getCause() != null) {
                            cause = cause.getCause();
                        }
                        if (cause instanceof TileUnavailableException
                                || cause instanceof RejectedExecutionException) {
                            throw new TerrariumAPI.DataUnavailableException(
                                    "Ecoregion data is unavailable", cause);
                        }
                        if (cause instanceof RuntimeException runtimeException) {
                            throw runtimeException;
                        }
                        if (cause instanceof Error error) {
                            throw error;
                        }
                        throw new CompletionException(cause);
                    }
                    return Optional.of(
                            new EcoregionSample(
                                    EcoregionBiomeMappings.ecoregionNameForColor(color),
                                    Optional.ofNullable(mappedBiomes.get(color))));
                });
    }

    /** Returns ECO_NAME as a display string, not a permanent dataset identifier. */
    public CompletionStage<Optional<String>> getEcoregion(int blockX, int blockZ) {
        return sampleEcoregion(blockX, blockZ)
                .thenApply(sample -> sample.flatMap(EcoregionSample::ecoregionName));
    }

    /** Returns the base ecoregion mapping, excluding water, ocean-depth and cave overrides. */
    public CompletionStage<Optional<Holder<Biome>>> getMappedBiome(int blockX, int blockZ) {
        return sampleEcoregion(blockX, blockZ)
                .thenApply(sample -> sample.flatMap(EcoregionSample::mappedBiome));
    }

    /** The mapped biome may be modded, according to the captured source's integration settings. */
    public record EcoregionSample(
            Optional<String> ecoregionName, Optional<Holder<Biome>> mappedBiome) {}
}
