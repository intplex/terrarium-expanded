package com.github.intplex.earth.terrain;

import java.util.concurrent.ThreadLocalRandom;

/** Delays between attempts, with equal jitter to avoid synchronized clients. */
final class TileRetryPolicy {
    static final int MAX_ATTEMPTS = 6; // One request and five retries.
    private static final long INITIAL_DELAY_MILLIS = 1_000;
    private static final long MAX_DELAY_MILLIS = 30_000;

    private TileRetryPolicy() {}

    static long delayMillis(int failedAttempt, double jitter) {
        long ceiling =
                Math.min(
                        MAX_DELAY_MILLIS,
                        INITIAL_DELAY_MILLIS << Math.min(5, Math.max(0, failedAttempt - 1)));
        return ceiling / 2 + (long) (ceiling / 2 * jitter);
    }

    static void awaitRetry(int failedAttempt) throws InterruptedException {
        Thread.sleep(delayMillis(failedAttempt, ThreadLocalRandom.current().nextDouble()));
    }
}
