package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.github.intplex.earth.EarthGenConfig;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;

class RegionBoundsTest {
    @Test
    void geographicCenterUsesProductionProjectionAndFloorsNegativeChunk() {
        JsonObject request =
                json(
                        "{center:{latitude:35.979335,longitude:-5.368864},chunks:{width:16,depth:16},haloChunks:2}");
        RegionBounds bounds = RegionBounds.resolve(request, 10);
        var anchor = EarthGenConfig.geoToBlock(35.979335, -5.368864, 10).orElseThrow();
        assertTrue(anchor.x() < 0);
        assertEquals((Math.floorDiv(anchor.x(), 16) - 8) * 16, bounds.minX());
        assertEquals((Math.floorDiv(anchor.z(), 16) - 8) * 16, bounds.minZ());
        assertEquals(256, bounds.maxXExclusive() - bounds.minX());
        assertEquals(256, bounds.interiorChunkCount());
        assertEquals(400, bounds.requestedChunkCount());
        assertEquals(
                bounds.centerX() - anchor.x(),
                bounds.toJson().get("centering_offset_x").getAsDouble());
    }

    @Test
    void nonAlignedNegativeBoundsIncludeEveryContainingChunkAndHaloExactlyOnce() {
        RegionBounds bounds =
                RegionBounds.resolve(
                        json(
                                "{blockBounds:{minX:-17,minZ:-1,maxXExclusive:1,maxZExclusive:16},haloChunks:1}"),
                        8);
        assertEquals(-2, bounds.minChunkX());
        assertEquals(-1, bounds.minChunkZ());
        assertEquals(1, bounds.maxChunkXExclusive());
        assertEquals(1, bounds.maxChunkZExclusive());
        assertEquals(6, bounds.interiorChunkCount());
        var chunks = bounds.requestedChunks("sequential");
        assertEquals(20, chunks.size());
        assertEquals(chunks.size(), new HashSet<>(chunks).size());
        assertEquals(new RegionBounds.Chunk(-3, -2), chunks.getFirst());
        assertEquals(new RegionBounds.Chunk(1, 1), chunks.getLast());
        assertEquals(-48, bounds.toJson().getAsJsonObject("halo").get("minX").getAsInt());
    }

    @Test
    void exclusiveAlignedEdgeDoesNotRequestAnExtraInteriorChunk() {
        RegionBounds bounds =
                RegionBounds.resolve(
                        json(
                                "{blockBounds:{minX:-16,minZ:0,maxXExclusive:0,maxZExclusive:16},haloChunks:0}"),
                        8);
        assertEquals(1, bounds.interiorChunkCount());
        assertEquals(
                java.util.List.of(new RegionBounds.Chunk(-1, 0)),
                bounds.requestedChunks("sequential"));
    }

    @Test
    void reversedAndBoundedParallelHaveStableIdenticalCoverage() {
        RegionBounds bounds =
                RegionBounds.resolve(
                        json(
                                "{center:{latitude:0,longitude:0},chunks:{width:3,depth:5},haloChunks:2}"),
                        12);
        var forward = bounds.requestedChunks("sequential");
        var reverse = new ArrayList<>(forward);
        Collections.reverse(reverse);
        assertEquals(reverse, bounds.requestedChunks("reversed"));
        assertEquals(forward, bounds.requestedChunks("bounded-parallel"));
        assertThrows(IllegalArgumentException.class, () -> bounds.requestedChunks("unbounded"));
    }

    @Test
    void eastGeographicEndpointUsesTheLastBlockOfTheHalfOpenEarthExtent() {
        RegionBounds bounds =
                RegionBounds.resolve(
                        json(
                                "{center:{latitude:0,longitude:180},chunks:{width:1,depth:1},haloChunks:0}"),
                        8);
        assertEquals(EarthGenConfig.halfSpanForZoom(8) - 16, bounds.minX());
        assertEquals(EarthGenConfig.halfSpanForZoom(8), bounds.maxXExclusive());
        assertEquals(1, bounds.requestedChunkCount());
    }

    @Test
    void boundsRejectEmptyOverflowAndExcessiveWorkloads() {
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        RegionBounds.resolve(
                                json(
                                        "{blockBounds:{minX:0,minZ:0,maxXExclusive:0,maxZExclusive:16}}"),
                                8));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        RegionBounds.resolve(
                                json(
                                        "{blockBounds:{minX:0,minZ:0,maxXExclusive:513,maxZExclusive:16}}"),
                                8));
        assertThrows(
                ArithmeticException.class,
                () ->
                        new RegionBounds(
                                Integer.MIN_VALUE,
                                0,
                                Integer.MIN_VALUE + 16,
                                16,
                                1,
                                8,
                                0,
                                0,
                                "block-bounds"));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        RegionBounds.resolve(
                                json(
                                        "{blockBounds:{minX:0.5,minZ:0,maxXExclusive:16,maxZExclusive:16}}"),
                                8));
    }

    private static JsonObject json(String source) {
        return JsonParser.parseString(source).getAsJsonObject();
    }
}
