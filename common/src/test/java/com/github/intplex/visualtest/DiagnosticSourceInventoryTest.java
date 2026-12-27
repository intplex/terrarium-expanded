package com.github.intplex.visualtest;

import com.github.intplex.earth.terrain.SourceInputInventory;
import com.github.intplex.earth.terrain.SourceInputObservation;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import static org.junit.jupiter.api.Assertions.*;

class DiagnosticSourceInventoryTest {
    @TempDir Path temporary;

    @Test void failedArchiveAndFinalizationReleaseTheExclusiveObserver() throws Exception {
        String[] keys = {"terrarium.visualTest.scenario", "terrarium.visualTest.mapOnly", "terrarium.visualTest.verificationRequest"};
        String[] before = java.util.Arrays.stream(keys).map(System::getProperty).toArray(String[]::new);
        try {
            System.setProperty(keys[0], "diagnostic-fixture");
            System.setProperty(keys[1], "false"); System.clearProperty(keys[2]);
            DiagnosticSourceInventory.startGeneration(); assertTrue(SourceInputObservation.enabled());
            Path notDirectory = temporary.resolve("file"); Files.writeString(notDirectory, "archive failure");
            assertThrows(java.io.IOException.class, () -> DiagnosticSourceInventory.finishGeneration(notDirectory));
            assertFalse(SourceInputObservation.enabled());
            DiagnosticSourceInventory.startGeneration(); assertTrue(SourceInputObservation.enabled());
            DiagnosticSourceInventory.closeGeneration(); DiagnosticSourceInventory.closeGeneration();
            assertFalse(SourceInputObservation.enabled());
            try (SourceInputInventory replacement = SourceInputInventory.start("replacement-after-failure")) {
                assertTrue(SourceInputObservation.enabled());
            }
            assertFalse(SourceInputObservation.enabled());
        } finally {
            DiagnosticSourceInventory.closeGeneration();
            for (int index = 0; index < keys.length; index++) {
                if (before[index] == null) System.clearProperty(keys[index]);
                else System.setProperty(keys[index], before[index]);
            }
        }
    }
}
