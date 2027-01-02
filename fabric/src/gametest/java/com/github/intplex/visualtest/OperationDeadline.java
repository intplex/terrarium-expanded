package com.github.intplex.visualtest;

import java.util.function.LongSupplier;

/** One total operation budget, shared across batches and renderer phases. */
final class OperationDeadline {
    private final int startedTick;
    private final int timeoutTicks;
    private final long startedNanos;
    private final long timeoutNanos;
    private final LongSupplier clock;

    OperationDeadline(int startedTick, int timeoutTicks) {
        this(startedTick, timeoutTicks, System::nanoTime);
    }

    OperationDeadline(int startedTick, int timeoutTicks, LongSupplier clock) {
        if (timeoutTicks <= 0) {
            throw new IllegalArgumentException("Operation timeout must be positive");
        }
        this.startedTick = startedTick;
        this.timeoutTicks = timeoutTicks;
        this.timeoutNanos = Math.multiplyExact((long) timeoutTicks, 50_000_000L);
        this.clock = clock;
        this.startedNanos = clock.getAsLong();
    }

    int remaining(int currentTick) {
        checkWall();
        long remaining = timeoutTicks - ((long) currentTick - startedTick);
        if (remaining <= 0) {
            throw new IllegalStateException("Visual operation tick deadline expired");
        }
        return Math.toIntExact(remaining);
    }

    void checkWall() {
        if (clock.getAsLong() - startedNanos >= timeoutNanos) {
            throw new IllegalStateException("Visual operation wall deadline expired");
        }
    }
}
