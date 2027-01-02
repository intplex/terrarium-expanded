package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

import org.junit.jupiter.api.Test;

import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

class DedicatedServerExecutionTest {
    @Test
    void expiredServerOperationCannotExecuteLaterFromTheQueue() {
        var executed = new AtomicBoolean();
        var queued = new AtomicReference<Runnable>();
        var operation =
                CompletableFuture.supplyAsync(
                        () -> {
                            executed.set(true);
                            return 1;
                        },
                        queued::set);

        var failure =
                assertThrows(
                        IllegalStateException.class,
                        () -> DedicatedServerExecution.awaitOperation(operation, 1));
        assertTrue(failure.getMessage().contains("wall deadline"));
        assertTrue(operation.isCancelled());
        queued.get().run();
        assertFalse(executed.get());
    }

    @Test
    void interruptedCoordinatorCancelsQueuedWorkAndPreservesItsInterrupt() {
        var executed = new AtomicBoolean();
        var queued = new AtomicReference<Runnable>();
        var operation =
                CompletableFuture.supplyAsync(
                        () -> {
                            executed.set(true);
                            return 1;
                        },
                        queued::set);
        try {
            Thread.currentThread().interrupt();
            assertThrows(
                    IllegalStateException.class,
                    () -> DedicatedServerExecution.awaitOperation(operation, Long.MAX_VALUE));
            assertTrue(Thread.currentThread().isInterrupted());
            assertTrue(operation.isCancelled());
            queued.get().run();
            assertFalse(executed.get());
        } finally {
            Thread.interrupted();
        }
    }

    @Test
    void completedServerOperationsRetainTheirResultsAndOriginalFailures() {
        assertEquals(
                7,
                DedicatedServerExecution.awaitOperation(CompletableFuture.completedFuture(7), 1));
        var failure = new IllegalArgumentException("Invalid world observation");
        assertSame(
                failure,
                assertThrows(
                        IllegalArgumentException.class,
                        () ->
                                DedicatedServerExecution.awaitOperation(
                                        CompletableFuture.failedFuture(failure), 1)));
    }

    @Test
    void frozenServerTicksStillExpireAtWallDeadline() {
        var nanos = new AtomicLong();
        var failure =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                DedicatedServerExecution.waitUntil(
                                        () -> false,
                                        () -> true,
                                        () -> 50,
                                        nanos::get,
                                        Long.MAX_VALUE,
                                        20,
                                        () -> nanos.addAndGet(250_000_000L)));
        assertTrue(failure.getMessage().contains("wall deadline"));
        assertEquals(1_000_000_000L, nanos.get());
    }

    @Test
    void acceleratedTicksExpireIndependentlyOfTheWallClock() {
        var tick = new AtomicInteger(100);
        var failure =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                DedicatedServerExecution.waitUntil(
                                        () -> false,
                                        () -> true,
                                        tick::get,
                                        () -> 0,
                                        Long.MAX_VALUE,
                                        10,
                                        () -> tick.addAndGet(5)));
        assertTrue(failure.getMessage().contains("tick deadline"));
        assertEquals(110, tick.get());
    }

    @Test
    void shutdownIsReportedInsteadOfWaitingForTheDeadline() {
        var running = new AtomicBoolean(true);
        var failure =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                DedicatedServerExecution.waitUntil(
                                        () -> false,
                                        running::get,
                                        () -> 1,
                                        () -> 0,
                                        Long.MAX_VALUE,
                                        100,
                                        () -> running.set(false)));
        assertTrue(failure.getMessage().contains("Server stopped"));
    }

    @Test
    void overallLifetimeBoundsEveryLaterOperation() {
        var nanos = new AtomicLong(200);
        var failure =
                assertThrows(
                        IllegalStateException.class,
                        () ->
                                DedicatedServerExecution.waitUntil(
                                        () -> false,
                                        () -> true,
                                        () -> 1,
                                        nanos::get,
                                        205,
                                        6000,
                                        nanos::incrementAndGet));
        assertTrue(failure.getMessage().contains("wall deadline"));
        assertEquals(205, nanos.get());
    }

    @Test
    void completionReturnsWithoutWaitingOrAdvancingWorldTicks() throws Exception {
        DedicatedServerExecution.waitUntil(
                () -> true,
                () -> true,
                () -> 1,
                () -> 0,
                10,
                100,
                () -> fail("Completed work should not wait"));
    }
}
