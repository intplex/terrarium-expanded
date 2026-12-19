package com.github.intplex.visualtest;

import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class DedicatedServerExecutionTest {
    @Test void frozenServerTicksStillExpireAtWallDeadline() {
        var nanos = new AtomicLong();
        var failure = assertThrows(IllegalStateException.class, () -> DedicatedServerExecution.waitUntil(
            () -> false, () -> true, () -> 50, nanos::get, Long.MAX_VALUE, 20,
            () -> nanos.addAndGet(250_000_000L)));
        assertTrue(failure.getMessage().contains("wall deadline"));
        assertEquals(1_000_000_000L, nanos.get());
    }

    @Test void acceleratedTicksExpireIndependentlyOfTheWallClock() {
        var tick = new AtomicInteger(100);
        var failure = assertThrows(IllegalStateException.class, () -> DedicatedServerExecution.waitUntil(
            () -> false, () -> true, tick::get, () -> 0, Long.MAX_VALUE, 10,
            () -> tick.addAndGet(5)));
        assertTrue(failure.getMessage().contains("tick deadline"));
        assertEquals(110, tick.get());
    }

    @Test void shutdownIsReportedInsteadOfWaitingForTheDeadline() {
        var running = new AtomicBoolean(true);
        var failure = assertThrows(IllegalStateException.class, () -> DedicatedServerExecution.waitUntil(
            () -> false, running::get, () -> 1, () -> 0, Long.MAX_VALUE, 100,
            () -> running.set(false)));
        assertTrue(failure.getMessage().contains("Server stopped"));
    }

    @Test void overallLifetimeBoundsEveryLaterOperation() {
        var nanos = new AtomicLong(200);
        var failure = assertThrows(IllegalStateException.class, () -> DedicatedServerExecution.waitUntil(
            () -> false, () -> true, () -> 1, nanos::get, 205, 6000, nanos::incrementAndGet));
        assertTrue(failure.getMessage().contains("wall deadline"));
        assertEquals(205, nanos.get());
    }

    @Test void completionReturnsWithoutWaitingOrAdvancingWorldTicks() throws Exception {
        DedicatedServerExecution.waitUntil(() -> true, () -> true, () -> 1, () -> 0, 10, 100,
            () -> fail("Completed work should not wait"));
    }
}
