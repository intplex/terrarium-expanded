package com.github.intplex.earth.terrain;

import com.github.intplex.earth.EarthGenConfig;
import java.net.URI;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class EcoregionTileServiceTest {
    @Test
    void reducedTileValidatorUses64By64GridBounds() {
        int max = EarthGenConfig.ECOREGION_REDUCED_TILE_COUNT_PER_AXIS - 1;
        assertTrue(EcoregionTileService.isValidReducedTileKey(new TileKey(0, 0)));
        assertTrue(EcoregionTileService.isValidReducedTileKey(new TileKey(max, max)));
        assertFalse(EcoregionTileService.isValidReducedTileKey(new TileKey(-1, 0)));
        assertFalse(EcoregionTileService.isValidReducedTileKey(new TileKey(0, -1)));
        assertFalse(EcoregionTileService.isValidReducedTileKey(new TileKey(max + 1, 0)));
        assertFalse(EcoregionTileService.isValidReducedTileKey(new TileKey(0, max + 1)));
    }

    @Test
    void uriBuilderTargetsReducedPath() {
        URI uri = EcoregionTileService.buildTileUri(new TileKey(12, 34));
        assertEquals("https://d127t6piqu53ls.cloudfront.net/tiles-reduced/8/12/34.png", uri.toString());
        URI customUri = EcoregionTileService.buildTileUri("https://example.com/biomes/", new TileKey(12, 34));
        assertEquals("https://example.com/biomes/8/12/34.png", customUri.toString());
    }

    @Test
    void defaultMemoryCacheIsReducedForLargerTiles() {
        assertTrue(EcoregionTileService.DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES > 0L);
        assertTrue(EcoregionTileService.DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES < TerrariumTileService.DEFAULT_MEMORY_CACHE_MAX_WEIGHT_BYTES);
    }

    @Test
    void sourceCacheNamespaceUsesNormalizedUrlAndNeverLegacyDirectory() {
        Path gameDir = Path.of("game");
        Path first = EcoregionTileService.cacheRoot(gameDir, " https://example.com/first/// ");
        assertEquals(first, EcoregionTileService.cacheRoot(gameDir, "https://example.com/first"));
        assertNotEquals(first, EcoregionTileService.cacheRoot(gameDir, "https://example.com/second"));
        assertNotEquals(
            gameDir.resolve(Path.of("cache", "terrarium_expanded", "ecoregions", "8")),
            EcoregionTileService.cacheRoot(gameDir, EarthGenerationProfile.DEFAULT_BIOMES_BASE_URL)
        );
        assertTrue(first.getParent().getFileName().toString().matches("[0-9a-f]{64}"));
    }
}
