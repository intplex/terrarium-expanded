package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.nio.charset.StandardCharsets;
import java.util.List;

class RuntimeInventoryTest {
    @Test
    void serverInventoryPinsTheFabric1211SquaremapReleaseAndItsNestedModules() throws Exception {
        var modules = RuntimeInventory.squaremapModules();
        assertEquals("1.3.2", modules.get("squaremap"));
        assertEquals(27, modules.size());
        assertEquals("5.14.1", modules.get("adventure-platform-fabric"));
        // The trailing underscore is part of the module ID in the published 1.3.2 archive.
        assertEquals(
                "2.0.0-beta.9",
                modules.get("org_incendo_cloud-minecraft-modded-common-fabric-repack_"));
    }

    @Test
    void backendIdentityCannotBeAdmittedThroughTheModuleAllowlist() {
        assertTrue(
                RuntimeInventory.isAllowed(
                        "server", "terrarium_expanded_visual_server_test", false, false));
        assertFalse(
                RuntimeInventory.isAllowed("server", "terrarium_expanded_visual_test", true, true));
        assertFalse(
                RuntimeInventory.isAllowed(
                        "client", "terrarium_expanded_visual_server_test", true, true));
        assertTrue(
                RuntimeInventory.isAllowed(
                        "client", "terrarium_expanded_visual_test", false, false));
        assertFalse(
                RuntimeInventory.isAllowed("server", "fabric-client-gametest-api-v1", true, false));
        assertTrue(
                RuntimeInventory.isAllowed("client", "fabric-client-gametest-api-v1", true, false));
    }

    @Test
    void observationToolsNeedAnExplicitModuleIdentity() {
        for (String backend : List.of("client", "server")) {
            assertFalse(RuntimeInventory.isAllowed(backend, "unexpected-addon", false, false));
            assertTrue(
                    RuntimeInventory.isAllowed(backend, "pinned-observation-module", true, false));
            assertTrue(RuntimeInventory.isAllowed(backend, "loom-common-container", false, true));
        }
        assertThrows(
                IllegalStateException.class,
                () -> RuntimeInventory.isAllowed("auto", "minecraft", false, false));
    }

    @Test
    void sharedCollectorAndInventoryClassfilesDoNotReferenceClientClasses() throws Exception {
        for (Class<?> type :
                List.of(
                        SquaremapCollector.class,
                        ServerExecution.class,
                        RuntimeInventory.class,
                        RegionGeneration.class,
                        OperationDeadline.class)) {
            try (var input = type.getResourceAsStream(type.getSimpleName() + ".class")) {
                assertNotNull(input);
                String classfile = new String(input.readAllBytes(), StandardCharsets.ISO_8859_1);
                assertFalse(classfile.contains("net/minecraft/client/"), type.getName());
                assertFalse(classfile.contains("api/client/gametest/"), type.getName());
                assertFalse(classfile.contains("EarthVisualGameTest"), type.getName());
            }
        }
    }
}
