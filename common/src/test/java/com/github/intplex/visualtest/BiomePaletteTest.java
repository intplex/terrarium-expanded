package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;

import java.nio.file.Files;
import java.nio.file.Path;

class BiomePaletteTest {
    @Test
    void retainsVersionedDiagnosticColorsAcrossJavaAndPython() throws Exception {
        Path project =
                Path.of(System.getProperty("terrarium.serverPackDir")).getParent().getParent();
        JsonObject fixture =
                JsonParser.parseString(
                                Files.readString(
                                        project.resolve(
                                                "scripts/visualtest/tests/fixtures/biome-palette-v1.json")))
                        .getAsJsonObject();
        assertEquals(BiomePalette.VERSION, fixture.get("version").getAsString());
        for (var color : fixture.getAsJsonObject("colors").entrySet()) {
            assertEquals(
                    color.getValue().getAsString(),
                    BiomePalette.color(color.getKey()),
                    color.getKey());
        }
    }
}
