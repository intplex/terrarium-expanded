package com.github.intplex.visualtest;

import net.fabricmc.loader.api.entrypoint.PreLaunchEntrypoint;

/** Client diagnostic inventory starts before production services decode resources. */
public final class DiagnosticSourceBootstrap implements PreLaunchEntrypoint {
    @Override
    public void onPreLaunch() {
        DiagnosticSourceInventory.startGeneration();
    }
}
