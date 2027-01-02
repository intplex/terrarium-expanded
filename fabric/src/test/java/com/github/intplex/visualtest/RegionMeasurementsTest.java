package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.google.gson.JsonArray;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;

class RegionMeasurementsTest {
    @Test
    void numericLimitsAreInclusiveAndMissingDataNeverBecomesZero() {
        JsonObject d =
                JsonParser.parseString(
                                "{\"measurements\":{\"totalColumns\":4,\"waterColumns\":2,\"minGroundY\":0,\"maxGroundY\":5,\"unknownGroundColumns\":0,\"surfaceBiomeIds\":[\"minecraft:forest\"],\"structureCounts\":{}}}")
                        .getAsJsonObject();
        JsonArray e =
                JsonParser.parseString(
                                "[{\"kind\":\"surface-water-fraction\",\"min\":0.5,\"max\":0.5},{\"kind\":\"ground-height-range\",\"minY\":0,\"maxY\":5,\"maxUnknownFraction\":0},{\"kind\":\"structure-count\",\"structureId\":\"minecraft:monument\",\"min\":0,\"max\":0},{\"kind\":\"neighbor-ground-step\",\"maxStep\":10}]")
                        .getAsJsonArray();
        JsonArray a = new JsonArray();
        RegionMeasurements.evaluate(e, d, a);
        assertEquals("passed", a.get(0).getAsJsonObject().get("status").getAsString());
        assertEquals("passed", a.get(1).getAsJsonObject().get("status").getAsString());
        assertEquals("passed", a.get(2).getAsJsonObject().get("status").getAsString());
        assertEquals("failed", a.get(3).getAsJsonObject().get("status").getAsString());
        d.getAsJsonObject("measurements").add("minGroundY", JsonNull.INSTANCE);
        a = new JsonArray();
        RegionMeasurements.evaluate(e, d, a);
        assertEquals("failed", a.get(1).getAsJsonObject().get("status").getAsString());
    }

    @Test
    void unknownExpectationFieldsFailDuringSchemaValidation() throws Exception {
        java.nio.file.Path root =
                java.nio.file.Path.of(System.getProperty("user.dir")).toAbsolutePath();
        if (!java.nio.file.Files.exists(root.resolve("gradle.properties"))) {
            root = root.getParent();
        }
        JsonObject schema =
                JsonParser.parseString(
                                java.nio.file.Files.readString(
                                        root.resolve(
                                                "fabric/src/gametest/resources/scenario.schema.json")))
                        .getAsJsonObject()
                        .getAsJsonObject("properties")
                        .getAsJsonObject("expectations")
                        .getAsJsonObject("items");
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () ->
                        ScenarioDefinition.validate(
                                JsonParser.parseString(
                                        "{\"kind\":\"surface-water-fraction\",\"min\":0,\"max\":1,\"mix\":0}"),
                                schema,
                                "$",
                                "scenario-schema"));
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () ->
                        ScenarioDefinition.validate(
                                JsonParser.parseString(
                                        "{\"kind\":\"structure-count\",\"structureId\":\"addon:monument\",\"min\":0,\"max\":1}"),
                                schema,
                                "$",
                                "scenario-schema"));
        assertThrows(
                ScenarioDefinition.ConfigurationException.class,
                () ->
                        ScenarioDefinition.validate(
                                JsonParser.parseString(
                                        "{\"kind\":\"structure-count\",\"structureId\":\"minecraft:monument\",\"min\":4294967296,\"max\":4294967296}"),
                                schema,
                                "$",
                                "scenario-schema"));
    }
}
