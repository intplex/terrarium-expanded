package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import org.junit.jupiter.api.Test;

class PreviewExecutionOptionsTest {
    @Test
    void legacyRequestsKeepBoundedDefaults() {
        var options = PreviewExecutionOptions.read(new JsonObject());
        assertEquals(1, options.workers());
        assertEquals(256L * 1024 * 1024, options.sourceCacheBytes());
        assertFalse(options.keepSourceCache());
    }

    @Test
    void unifiedWorkersOverrideLegacyIoAndRetainLargeCacheBudgets() {
        var options =
                PreviewExecutionOptions.read(
                        JsonParser.parseString(
                                        "{\"workers\":32,\"ioWorkers\":17,\"sourceCacheMb\":2147483647,\"keepSourceCache\":true}")
                                .getAsJsonObject());
        assertEquals(32, options.workers());
        assertFalse(options.toJson().has("ioWorkers"));
        assertEquals(2147483647L * 1024 * 1024, options.sourceCacheBytes());
        assertTrue(options.keepSourceCache());
    }

    @Test
    void oldIoCountIsOnlyAFallbackWhenWorkersAreAbsent() {
        assertEquals(
                7,
                PreviewExecutionOptions.read(
                                JsonParser.parseString("{\"ioWorkers\":7}").getAsJsonObject())
                        .workers());
        assertEquals(
                3,
                PreviewExecutionOptions.read(
                                JsonParser.parseString("{\"workers\":3,\"ioWorkers\":99}")
                                        .getAsJsonObject())
                        .workers());
    }

    @Test
    void invalidNumbersAndCoercedBooleansAreRejected() {
        for (String key : new String[] {"workers", "ioWorkers", "sourceCacheMb"}) {
            for (String value :
                    new String[] {"0", "-1", "1.0", "1e0", "1.5", "true", "\"4\"", "2147483648"}) {
                JsonObject request =
                        JsonParser.parseString("{\"" + key + "\":" + value + "}").getAsJsonObject();
                assertThrows(
                        IllegalArgumentException.class,
                        () -> PreviewExecutionOptions.read(request),
                        key + "=" + value);
            }
        }
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewExecutionOptions.read(
                                JsonParser.parseString("{\"workers\":33}").getAsJsonObject()));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewExecutionOptions.read(
                                JsonParser.parseString("{\"ioWorkers\":33}").getAsJsonObject()));
        assertThrows(
                IllegalArgumentException.class,
                () ->
                        PreviewExecutionOptions.read(
                                JsonParser.parseString("{\"keepSourceCache\":\"false\"}")
                                        .getAsJsonObject()));
    }
}
