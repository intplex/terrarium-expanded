package com.github.intplex.test;

import net.fabricmc.api.ModInitializer;

public final class OutageTestMod implements ModInitializer {
    @Override
    public void onInitialize() {
        if (!WorldOutageRegression.installIfRequested()) {
            OutageIntegrationChecks.run();
        }
    }
}
