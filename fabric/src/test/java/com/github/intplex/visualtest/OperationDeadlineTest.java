package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import org.junit.jupiter.api.Test;

import java.util.concurrent.atomic.AtomicLong;

class OperationDeadlineTest {
    @Test
    void everyPhaseSharesTheOriginalTickBudget() {
        OperationDeadline deadline = new OperationDeadline(400, 100, () -> 0L);
        assertEquals(100, deadline.remaining(400));
        assertEquals(40, deadline.remaining(460));
        assertEquals(1, deadline.remaining(499));
        assertThrows(IllegalStateException.class, () -> deadline.remaining(500));
    }

    @Test
    void aStalledServerCannotExtendTheWallDeadline() {
        AtomicLong clock = new AtomicLong(9_000L);
        OperationDeadline deadline = new OperationDeadline(400, 20, clock::get);
        clock.addAndGet(999_999_999L);
        assertEquals(20, deadline.remaining(400));
        clock.incrementAndGet();
        assertThrows(IllegalStateException.class, () -> deadline.remaining(400));
        assertThrows(IllegalStateException.class, deadline::checkWall);
    }

    @Test
    void invalidBudgetCannotStartAnUnboundedOperation() {
        assertThrows(IllegalArgumentException.class, () -> new OperationDeadline(0, 0));
        assertThrows(IllegalArgumentException.class, () -> new OperationDeadline(0, -1));
    }
}
