package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;

import java.nio.file.Files;
import java.nio.file.Path;

class ReliefMathTest {
    @Test
    void northwestIlluminationMatchesTheOfflineRendererFixture() throws Exception {
        Path project =
                Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        JsonObject fixture =
                JsonParser.parseString(
                                Files.readString(
                                        project.resolve(
                                                "scripts/visualtest/tests/fixtures/relief-math-v1.json")))
                        .getAsJsonObject();
        assertEquals(ReliefMath.VERSION, fixture.get("version").getAsString());
        for (var entry : fixture.getAsJsonArray("samples")) {
            var sample = entry.getAsJsonObject();
            double dx = sample.get("dx").getAsDouble(), dz = sample.get("dz").getAsDouble();
            assertEquals(sample.get("shade").getAsDouble(), ReliefMath.hillshade(dx, dz), 1e-15);
            assertEquals(
                    sample.get("diagnosticGray").getAsInt(), ReliefMath.diagnosticGray(dx, dz));
        }
    }

    @Test
    void extractionPreservesHistoricalDiagnosticPixelArithmetic() {
        for (double dx : new double[] {-320, -1, -.125, 0, .125, 1, 320}) {
            for (double dz : new double[] {-320, -1, -.125, 0, .125, 1, 320}) {
                double shade =
                        Math.max(
                                0,
                                (dx * .5 + Math.sqrt(.5) + dz * .5)
                                        / Math.sqrt(dx * dx + 1 + dz * dz));
                assertEquals(32 + (int) Math.round(223 * shade), ReliefMath.diagnosticGray(dx, dz));
            }
        }
    }
}
