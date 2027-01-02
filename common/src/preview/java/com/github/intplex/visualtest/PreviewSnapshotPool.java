package com.github.intplex.visualtest;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/** A batch reuses its bounded snapshot threads and their production sampling caches. */
final class PreviewSnapshotPool implements AutoCloseable {
    private final int workers;
    private final ExecutorService executor;

    PreviewSnapshotPool(int workers) {
        if (workers < 1 || workers > 32) {
            throw new IllegalArgumentException("Preview workers must be in 1..32");
        }
        this.workers = workers;
        AtomicInteger sequence = new AtomicInteger();
        executor =
                workers == 1
                        ? null
                        : Executors.newFixedThreadPool(
                                workers,
                                task ->
                                        new Thread(
                                                task,
                                                "preview-snapshot-" + sequence.incrementAndGet()));
    }

    int workers() {
        return workers;
    }

    ExecutorService executor() {
        return executor;
    }

    @Override
    public void close() {
        if (executor == null) {
            return;
        }
        executor.shutdownNow();
        boolean interrupted = Thread.interrupted();
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(30);
        try {
            while (!executor.isTerminated()) {
                long remaining = deadline - System.nanoTime();
                if (remaining <= 0) {
                    throw new IllegalStateException(
                            "Preview sampling workers did not stop after cancellation");
                }
                try {
                    executor.awaitTermination(remaining, TimeUnit.NANOSECONDS);
                } catch (InterruptedException cancelled) {
                    interrupted = true;
                }
            }
        } finally {
            if (interrupted) {
                Thread.currentThread().interrupt();
            }
        }
    }
}
