package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.zip.GZIPInputStream;

class FluidUpdatesProbeTest {
    @TempDir Path temporary;
    private final List<FluidUpdatesProbe.Eligibility> eligible =
            List.of(new FluidUpdatesProbe.Eligibility(-1, 0, true, true));

    @Test
    void oneTickHasTwoEndTickChecksWithoutAnyConnectedPlayer() {
        var window = new FluidUpdatesProbe.Window(1, 100, 900L, eligible);
        assertTrue(window.observe(101, 901L, eligible));
        JsonObject chunk = window.coverage().getAsJsonArray("chunks").get(0).getAsJsonObject();
        assertEquals(2, chunk.get("observedTicks").getAsInt());
        assertTrue(chunk.get("complete").getAsBoolean());
        assertEquals(2, window.coverage().get("expectedObservedTicks").getAsInt());
    }

    @Test
    void longerWindowStopsAtExactlyTheRequestedTick() {
        var window = new FluidUpdatesProbe.Window(3, 100, 900L, eligible);
        assertFalse(window.observe(101, 901L, eligible));
        assertFalse(window.observe(102, 902L, eligible));
        assertTrue(window.observe(103, 903L, eligible));
        assertThrows(IllegalArgumentException.class, () -> window.observe(104, 904L, eligible));
    }

    @Test
    void missedDuplicateAndChangedGameClocksFailRatherThanRoundingTheInterval() {
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new FluidUpdatesProbe.Window(3, 100, 900L, eligible)
                                .observe(102, 902L, eligible));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new FluidUpdatesProbe.Window(3, 100, 900L, eligible)
                                .observe(100, 900L, eligible));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        new FluidUpdatesProbe.Window(3, 100, 900L, eligible)
                                .observe(101, 900L, eligible));
    }

    @Test
    void tickingInterruptionRemainsUnresolvedEvenAfterRecovery() {
        var window = new FluidUpdatesProbe.Window(2, 100, 900L, eligible);
        assertFalse(
                window.observe(
                        101, 901L, List.of(new FluidUpdatesProbe.Eligibility(-1, 0, true, false))));
        assertTrue(window.observe(102, 902L, eligible));
        JsonObject chunk = window.coverage().getAsJsonArray("chunks").get(0).getAsJsonObject();
        assertTrue(chunk.get("fullThroughout").getAsBoolean());
        assertFalse(chunk.get("blockTickingThroughout").getAsBoolean());
        assertFalse(chunk.get("complete").getAsBoolean());
        assertEquals(101, chunk.getAsJsonArray("interruptedTicks").get(0).getAsInt());
    }

    @Test
    void shutdownBeforeFinalTickLeavesCoverageIncompleteAndFootprintChangesFail() {
        var window = new FluidUpdatesProbe.Window(10, 100, 900L, eligible);
        assertFalse(window.observe(101, 901L, eligible));
        assertFalse(
                window.coverage()
                        .getAsJsonArray("chunks")
                        .get(0)
                        .getAsJsonObject()
                        .get("complete")
                        .getAsBoolean());
        assertThrows(IllegalArgumentException.class, () -> window.observe(102, 902L, List.of()));
    }

    @Test
    void fluidStatesPreserveUnchangedSourcesFallingWaterWaterloggingAndWetToDry() {
        var source =
                WorldDiagnostics.timedFluidState(
                        "minecraft:water", "minecraft:water", false, true, 8, false);
        assertEquals(
                source,
                WorldDiagnostics.timedFluidState(
                        "minecraft:water", "minecraft:water", false, true, 8, false));
        var falling =
                WorldDiagnostics.timedFluidState(
                        "minecraft:water", "minecraft:flowing_water", false, false, 8, true);
        var logged =
                WorldDiagnostics.timedFluidState(
                        "minecraft:oak_slab", "minecraft:water", false, true, 8, false);
        var dry =
                WorldDiagnostics.timedFluidState(
                        "minecraft:oak_slab", "minecraft:empty", true, false, 0, null);
        assertTrue(falling.falling());
        assertFalse(falling.source());
        assertTrue(logged.waterlogged());
        assertFalse(dry.waterlogged());
        assertNull(dry.fluidId());
        assertNull(dry.falling());
        assertEquals("minecraft:oak_slab", dry.blockId());
        assertNotEquals(logged, dry);
    }

    @Test
    void preflightRejectsChangedBudgetsFractionalAndInvalidIntervals() {
        JsonObject request = request();
        FluidUpdatesProbe.validatePlan(request);
        for (String ticks : List.of("0", "-1", "1.5", "1201", "2147483648")) {
            JsonObject bad = request.deepCopy();
            bad.add("fluidTicks", JsonParser.parseString(ticks));
            assertThrows(RuntimeException.class, () -> FluidUpdatesProbe.validatePlan(bad));
        }
        JsonObject changed = request.deepCopy();
        changed.getAsJsonObject("fluidUpdates").addProperty("estimatedRetainedBytes", 1);
        assertThrows(IllegalArgumentException.class, () -> FluidUpdatesProbe.validatePlan(changed));
    }

    @Test
    void bothCompressedEndpointsAreImmutableCompleteAndKeepDryBlockIds() throws Exception {
        JsonObject metadata = request().getAsJsonObject("fluidUpdates").deepCopy();
        metadata.addProperty("kind", "fluid-update-columns-v1");
        metadata.addProperty("tick", 100);
        metadata.addProperty("gameTime", 900L);
        var dry =
                WorldDiagnostics.timedFluidState(
                        "minecraft:stone", "minecraft:empty", true, false, 0, null);
        var falling =
                WorldDiagnostics.timedFluidState(
                        "minecraft:water", "minecraft:flowing_water", false, false, 8, true);
        int[] runs = {-2, -1, 0, -1, 1, 1, 1, 2, 0};
        var column = new WorldDiagnostics.TimedFluidColumn(0, 0, -2, 1, true, runs);
        runs[0] = 999;
        var snapshot =
                new WorldDiagnostics.TimedFluidSnapshot(
                        metadata, List.of(dry, falling), List.of(column));
        metadata.addProperty("tick", 999);
        JsonObject initial = FluidUpdatesProbe.writeSnapshot(temporary, "initial", snapshot),
                last = FluidUpdatesProbe.writeSnapshot(temporary, "final", snapshot);
        assertNotEquals(initial.get("path"), last.get("path"));
        Path path = temporary.resolve(initial.get("path").getAsString());
        assertEquals(FoundationFiles.sha256(path), initial.get("sha256").getAsString());
        byte[] bytes;
        try (var input = new GZIPInputStream(Files.newInputStream(path))) {
            bytes = input.readAllBytes();
        }
        assertEquals(bytes.length, initial.get("decodedBytes").getAsInt());
        JsonObject decoded =
                JsonParser.parseString(new String(bytes, StandardCharsets.UTF_8)).getAsJsonObject();
        assertEquals(100, decoded.get("tick").getAsInt());
        var intervals =
                decoded.getAsJsonArray("columns")
                        .get(0)
                        .getAsJsonObject()
                        .getAsJsonArray("intervals");
        assertEquals(-2, intervals.get(0).getAsJsonObject().get("minY").getAsInt());
        assertEquals(
                "minecraft:stone", intervals.get(0).getAsJsonObject().get("blockId").getAsString());
        assertTrue(intervals.get(0).getAsJsonObject().get("falling").isJsonNull());
        assertTrue(intervals.get(1).getAsJsonObject().get("falling").getAsBoolean());
        assertThrows(
                IllegalArgumentException.class,
                () -> FluidUpdatesProbe.writeSnapshot(temporary, "initial", snapshot));
    }

    private static JsonObject request() {
        JsonObject bounds = new JsonObject();
        bounds.addProperty("minX", 0);
        bounds.addProperty("minZ", 0);
        bounds.addProperty("maxXExclusive", 1);
        bounds.addProperty("maxZExclusive", 1);
        JsonObject plan = new JsonObject();
        plan.add("blockBounds", bounds.deepCopy());
        plan.addProperty("minY", -2);
        plan.addProperty("maxYExclusive", 2);
        plan.addProperty("haloChunks", 0);
        plan.addProperty("columnCount", 1);
        plan.addProperty("voxelCount", 4);
        plan.addProperty("snapshotCount", 2);
        plan.addProperty("estimatedRetainedBytes", 2 * (4 * 192 + 1024));
        plan.addProperty("tickingTicketRadius", 1);
        plan.addProperty("additionalFullLoadHaloChunks", 1);
        plan.addProperty("estimatedFullLoadChunks", 9);
        JsonObject limits = new JsonObject();
        limits.addProperty("maxTicks", FluidUpdatesProbe.MAX_TICKS);
        limits.addProperty("maxColumns", FluidUpdatesProbe.MAX_COLUMNS);
        limits.addProperty("maxVoxels", FluidUpdatesProbe.MAX_VOXELS);
        limits.addProperty("maxCompressedBytes", FluidUpdatesProbe.MAX_COMPRESSED_BYTES);
        limits.addProperty("maxDecodedBytes", FluidUpdatesProbe.MAX_DECODED_BYTES);
        limits.addProperty("maxEstimatedRetainedBytes", FluidUpdatesProbe.MAX_RESIDENT_BYTES);
        plan.add("limits", limits);
        JsonObject request = new JsonObject();
        request.add("blockBounds", bounds);
        request.addProperty("haloChunks", 0);
        request.addProperty("fluidTicks", 1);
        request.add("fluidUpdates", plan);
        return request;
    }
}
