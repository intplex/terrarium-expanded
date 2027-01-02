package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Phaser;
import java.util.concurrent.TimeUnit;

class StartupRegistrationTest {
    @Test
    void callerCannotAdvanceUntilNewTestThreadRegisters() throws Exception {
        Phaser phaser = new Phaser(1);
        CountDownLatch release = new CountDownLatch(1);
        Thread test =
                new Thread(() -> {
                    phaser.register();
                    try {
                        release.await();
                    } catch (InterruptedException failure) {
                        Thread.currentThread().interrupt();
                    }
                });
        test.start();
        try {
            StartupRegistration.awaitTestParty(phaser, test, Duration.ofSeconds(5));
            assertEquals(2, phaser.getRegisteredParties());
            assertEquals(0, phaser.getPhase());
        } finally {
            release.countDown();
            test.join(5000);
        }
        assertFalse(test.isAlive());
    }

    @Test
    void missingRegistrationFailsWithinBoundInsteadOfDeadlockingClient() throws Exception {
        Phaser phaser = new Phaser(1);
        CountDownLatch alive = new CountDownLatch(1), release = new CountDownLatch(1);
        Thread test =
                new Thread(() -> {
                    alive.countDown();
                    try {
                        release.await();
                    } catch (InterruptedException failure) {
                        Thread.currentThread().interrupt();
                    }
                });
        test.start();
        assertTrue(alive.await(5, TimeUnit.SECONDS));
        try {
            IllegalStateException failure =
                    assertThrows(
                            IllegalStateException.class,
                            () ->
                                    StartupRegistration.awaitTestParty(
                                            phaser, test, Duration.ofMillis(20)));
            assertTrue(failure.getMessage().contains("timed out"));
            assertEquals(1, phaser.getRegisteredParties());
        } finally {
            release.countDown();
            test.join(5000);
        }
    }

    @Test
    void alreadyDeadThreadProducesSpecificDiagnostic() {
        IllegalStateException failure =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                StartupRegistration.awaitTestParty(
                                        new Phaser(1),
                                        new Thread(() -> {}),
                                        Duration.ofSeconds(5)));
        assertTrue(failure.getMessage().contains("test thread died"));
    }
}
