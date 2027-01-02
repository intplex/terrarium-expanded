package com.github.intplex.test;

import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.event.lifecycle.FMLCommonSetupEvent;

@Mod("terrarium_outage_test")
public final class OutageTestMod {
    public OutageTestMod(IEventBus bus) {
        bus.addListener((FMLCommonSetupEvent event) ->
                event.enqueueWork(() -> {
                    if (!WorldOutageRegression.installIfRequested()) {
                        OutageIntegrationChecks.run();
                    }
                }));
    }
}
