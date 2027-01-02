package com.github.intplex.visualtest;

import java.time.Duration;
import java.util.concurrent.Phaser;
import java.util.concurrent.locks.LockSupport;

/** Registration handshake only, before a test or server exists; never used for game tick waits. */
public final class StartupRegistration {
    private StartupRegistration() {}

    public static void awaitTestParty(Phaser phaser, Thread testThread, Duration timeout) {
        long deadline = System.nanoTime() + timeout.toNanos();
        while (phaser.getRegisteredParties() < 2) {
            if (testThread == null || !testThread.isAlive() || phaser.isTerminated()) {
                throw new IllegalStateException(
                        "Pinned Fabric client GameTest startup registration failed: test thread died before registering; phase="
                                + phaser);
            }
            if (System.nanoTime() >= deadline) {
                throw new IllegalStateException(
                        "Pinned Fabric client GameTest startup registration timed out before test/server work; phase="
                                + phaser);
            }
            if (Thread.currentThread().isInterrupted()) {
                throw new IllegalStateException(
                        "Pinned Fabric client GameTest startup registration interrupted");
            }
            LockSupport.parkNanos(1_000_000);
        }
    }
}
