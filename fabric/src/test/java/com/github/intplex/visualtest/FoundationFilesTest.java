package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

class FoundationFilesTest {
    @TempDir Path temporary;

    @Test
    void selectsOnlyTheNewWorldInThisRunsRuntime() throws IOException {
        Layout layout = layout();
        Path evidence =
                Files.writeString(layout.run().resolve("previous-evidence.txt"), "retain evidence");
        Path playerSave = layout.project().resolve("fabric/run/saves/player-world/level.dat");
        Files.createDirectories(playerSave.getParent());
        Files.writeString(playerSave, "retain player save");

        Path world = FoundationFiles.freshWorld(layout.project(), layout.run(), layout.runtime());

        assertEquals(layout.runtime().resolve("earth-world"), world);
        assertFalse(
                Files.exists(world),
                "Validation must not create a world before the official builder runs");
        assertEquals("retain evidence", Files.readString(evidence));
        assertEquals("retain player save", Files.readString(playerSave));
    }

    @Test
    void createsDatapackDirectoryOnlyInsideTheAbsentOwnedWorld() throws IOException {
        Layout layout = layout();
        Path world = layout.runtime().resolve("earth-world");

        Path packs = FoundationFiles.prepareFreshWorldDatapacks(layout.run(), world);

        assertEquals(world.resolve("datapacks"), packs);
        assertTrue(Files.isDirectory(packs));
        try (var entries = Files.list(world)) {
            assertEquals(List.of(packs), entries.toList());
        }
        assertThrows(
                IOException.class,
                () -> FoundationFiles.prepareFreshWorldDatapacks(layout.run(), world),
                "Even a new empty destination must never be reused");
    }

    @Test
    void datapackPreparationPreservesExistingWorldsAndPlayerSaves() throws IOException {
        Layout layout = layout();
        Path world = Files.createDirectory(layout.runtime().resolve("earth-world"));
        Path saved = Files.writeString(world.resolve("level.dat"), "retained evidence world");
        Path player =
                Files.createDirectories(layout.project().resolve("fabric/run/saves/player-world"));
        Path playerSave = Files.writeString(player.resolve("level.dat"), "player save");

        assertThrows(
                IOException.class,
                () -> FoundationFiles.prepareFreshWorldDatapacks(layout.run(), world));
        assertThrows(
                IOException.class,
                () -> FoundationFiles.prepareFreshWorldDatapacks(layout.run(), player));

        assertEquals("retained evidence world", Files.readString(saved));
        assertEquals("player save", Files.readString(playerSave));
        assertFalse(Files.exists(world.resolve("datapacks")));
        assertFalse(Files.exists(player.resolve("datapacks")));
    }

    @Test
    void datapackPreparationRejectsOutsideDestinationsAndRunsWithoutCreatingThem()
            throws IOException {
        Layout layout = layout();
        Path outside = temporary.resolve("outside-world");
        Path outsideRun =
                Files.createDirectories(temporary.resolve("outside/run/runtime")).getParent();

        assertThrows(
                IOException.class,
                () -> FoundationFiles.prepareFreshWorldDatapacks(layout.run(), outside));
        assertThrows(
                IOException.class,
                () ->
                        FoundationFiles.prepareFreshWorldDatapacks(
                                outsideRun, outsideRun.resolve("runtime/earth-world")));

        assertFalse(Files.exists(outside));
        assertFalse(Files.exists(layout.runtime().resolve("earth-world")));
        assertFalse(Files.exists(outsideRun.resolve("runtime/earth-world")));
    }

    @Test
    void datapackPreparationRejectsARedirectedRuntimeWithoutTouchingItsTarget() throws IOException {
        Layout layout = layout();
        Files.delete(layout.runtime());
        Path external = Files.createDirectories(temporary.resolve("player-runtime"));
        Path sentinel = Files.writeString(external.resolve("keep.txt"), "external player files");
        createSymbolicLinkOrSkip(layout.runtime(), external);

        assertThrows(
                IOException.class,
                () ->
                        FoundationFiles.prepareFreshWorldDatapacks(
                                layout.run(), layout.runtime().resolve("earth-world")));

        assertEquals("external player files", Files.readString(sentinel));
        assertFalse(Files.exists(external.resolve("earth-world")));
    }

    @Test
    void rejectsEvenAnEmptyExistingDestination() throws IOException {
        Layout layout = layout();
        Path world = Files.createDirectory(layout.runtime().resolve("earth-world"));

        assertThrows(
                IOException.class,
                () -> FoundationFiles.freshWorld(layout.project(), layout.run(), layout.runtime()));

        assertTrue(Files.isDirectory(world));
        try (var entries = Files.list(world)) {
            assertEquals(0, entries.count());
        }
    }

    @Test
    void rejectsAnExistingMeaningfulWorldAndPreservesItsContents() throws IOException {
        Layout layout = layout();
        Path world = Files.createDirectory(layout.runtime().resolve("earth-world"));
        Path sentinel = Files.writeString(world.resolve("level.dat"), "existing meaningful save");

        assertThrows(
                IOException.class,
                () -> FoundationFiles.freshWorld(layout.project(), layout.run(), layout.runtime()));

        assertEquals("existing meaningful save", Files.readString(sentinel));
    }

    @Test
    void rejectsARunOutsideTheProjectsOwnedRunsRoot() throws IOException {
        Layout layout = layout();
        Path outsideRun = temporary.resolve("outside/run");
        Path outsideRuntime = Files.createDirectories(outsideRun.resolve("runtime"));
        Path sentinel = Files.writeString(outsideRuntime.resolve("keep.txt"), "outside save");

        assertThrows(
                IOException.class,
                () -> FoundationFiles.freshWorld(layout.project(), outsideRun, outsideRuntime));

        assertEquals("outside save", Files.readString(sentinel));
        assertFalse(Files.exists(outsideRuntime.resolve("earth-world")));
    }

    @Test
    void rejectsANestedRunUnderAnEarlierRun() throws IOException {
        Layout layout = layout();
        Path nestedRun = layout.run().resolve("nested-run");
        Path nestedRuntime = Files.createDirectories(nestedRun.resolve("runtime"));

        assertThrows(
                IOException.class,
                () -> FoundationFiles.freshWorld(layout.project(), nestedRun, nestedRuntime));

        assertFalse(Files.exists(nestedRuntime.resolve("earth-world")));
    }

    @Test
    void rejectsAMismatchedMinecraftGameDirectory() throws IOException {
        Layout layout = layout();
        Path developerRuntime = Files.createDirectories(layout.project().resolve("fabric/run"));
        Path sentinel =
                Files.writeString(developerRuntime.resolve("keep.txt"), "developer runtime");

        assertThrows(
                IOException.class,
                () -> FoundationFiles.freshWorld(layout.project(), layout.run(), developerRuntime));

        assertEquals("developer runtime", Files.readString(sentinel));
        assertFalse(Files.exists(layout.runtime().resolve("earth-world")));
    }

    @Test
    void rejectsASymlinkWorldDestinationWithoutTouchingItsTarget() throws IOException {
        Layout layout = layout();
        Path target = Files.createDirectories(temporary.resolve("player-world"));
        Path sentinel = Files.writeString(target.resolve("level.dat"), "linked player save");
        createSymbolicLinkOrSkip(layout.runtime().resolve("earth-world"), target);

        assertThrows(
                IOException.class,
                () -> FoundationFiles.freshWorld(layout.project(), layout.run(), layout.runtime()));

        assertThrows(
                IOException.class,
                () ->
                        FoundationFiles.prepareFreshWorldDatapacks(
                                layout.run(), layout.runtime().resolve("earth-world")));

        assertEquals("linked player save", Files.readString(sentinel));
    }

    @Test
    void rejectsARunRedirectedThroughASymlink() throws IOException {
        Layout layout = layout();
        Path externalRun =
                Files.createDirectories(temporary.resolve("external-run/runtime")).getParent();
        Path redirectedRun = layout.run().getParent().resolve("redirected-run");
        Path sentinel = Files.writeString(externalRun.resolve("keep.txt"), "external evidence");
        createSymbolicLinkOrSkip(redirectedRun, externalRun);

        assertThrows(
                IOException.class,
                () ->
                        FoundationFiles.freshWorld(
                                layout.project(), redirectedRun, redirectedRun.resolve("runtime")));

        assertThrows(
                IOException.class,
                () ->
                        FoundationFiles.prepareFreshWorldDatapacks(
                                redirectedRun, redirectedRun.resolve("runtime/earth-world")));

        assertEquals("external evidence", Files.readString(sentinel));
        assertFalse(Files.exists(externalRun.resolve("runtime/earth-world")));
    }

    @Test
    void finalizesFailedEvidenceAndPreservesExtremeSeedsAsStrings() throws IOException {
        Layout layout = layout();
        for (String seed : List.of(Long.toString(Long.MIN_VALUE), Long.toString(Long.MAX_VALUE))) {
            Path destination = layout.run().resolve("foundation-" + seed + ".json");
            Path partial = destination.resolveSibling(destination.getFileName() + ".partial");
            JsonObject record = new JsonObject();
            record.addProperty("run_id", "run");
            record.addProperty("requested_seed", seed);
            record.addProperty("saved_seed", seed);
            record.addProperty("status", "running");
            FoundationFiles.writeRecord(destination, record);

            assertEquals("running", readRecord(destination).get("status").getAsString());
            assertFalse(Files.exists(partial));

            record.addProperty("status", "failed");
            record.addProperty("failure", "Terrain generation did not complete");
            FoundationFiles.writeRecord(destination, record);

            JsonObject finalized = readRecord(destination);
            assertEquals("failed", finalized.get("status").getAsString());
            assertEquals(
                    "Terrain generation did not complete", finalized.get("failure").getAsString());
            assertEquals("run", finalized.get("run_id").getAsString());
            for (String name : List.of("requested_seed", "saved_seed")) {
                assertTrue(
                        finalized.getAsJsonPrimitive(name).isString(),
                        name + " must never be a JSON number");
                assertEquals(seed, finalized.get(name).getAsString());
            }
            assertFalse(Files.exists(partial), "A completed record must not leave a partial file");
        }
    }

    @Test
    void hashesTheRetainedBytesForEvidenceVerification() throws IOException {
        Path artifact = Files.writeString(temporary.resolve("artifact.txt"), "abc");

        assertEquals(
                "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
                FoundationFiles.sha256(artifact));
    }

    private Layout layout() throws IOException {
        Path project = Files.createDirectories(temporary.resolve("project")).toRealPath();
        Path run = project.resolve("build/visual-tests/run");
        Path runtime = Files.createDirectories(run.resolve("runtime"));
        return new Layout(project, run, runtime);
    }

    private static JsonObject readRecord(Path path) throws IOException {
        return JsonParser.parseString(Files.readString(path)).getAsJsonObject();
    }

    private static void createSymbolicLinkOrSkip(Path link, Path target) {
        try {
            Files.createSymbolicLink(link, target);
        } catch (IOException | UnsupportedOperationException | SecurityException unavailable) {
            assumeTrue(
                    false,
                    "Symbolic links require platform support and Windows privileges: "
                            + unavailable);
        }
    }

    private record Layout(Path project, Path run, Path runtime) {}
}
