package com.github.intplex.visualtest;

import net.minecraft.SharedConstants;
import net.minecraft.server.Bootstrap;

/** Terrain snapshots need version metadata; biome lookups also need Minecraft's registries. */
final class PreviewBootstrap {
    private PreviewBootstrap() {}

    static void initialize(boolean sampleBiomes) {
        SharedConstants.tryDetectVersion();
        if (sampleBiomes) {
            Bootstrap.bootStrap();
        }
    }
}
