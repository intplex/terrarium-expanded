package com.github.intplex.visualtest;

import net.minecraft.server.MinecraftServer;

import java.time.Duration;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;
import java.util.function.Function;
import java.util.function.IntSupplier;
import java.util.function.LongSupplier;

/** The coordinator waits outside Minecraft's thread; world reads and mutations use its executor. */
final class DedicatedServerExecution implements ServerExecution {
    private final MinecraftServer server;
    private final AtomicInteger tick;
    private final long endNanos;

    DedicatedServerExecution(MinecraftServer server, AtomicInteger tick, Duration lifetime) {
        this.server = server;
        this.tick = tick;
        this.endNanos = System.nanoTime() + lifetime.toNanos();
    }

    @Override
    public <T> T compute(Function<MinecraftServer, T> operation) {
        requireCoordinator();
        long remaining = endNanos - System.nanoTime();
        if (remaining <= 0) {
            throw new IllegalStateException("Dedicated visual-test wall deadline expired");
        }
        return awaitOperation(server.submit(() -> operation.apply(server)), remaining);
    }

    /** Abandoned queued work must not run after the coordinator starts failure cleanup. */
    static <T> T awaitOperation(CompletableFuture<T> operation, long remainingNanos) {
        try {
            return operation.get(remainingNanos, TimeUnit.NANOSECONDS);
        } catch (InterruptedException interrupted) {
            operation.cancel(false);
            Thread.currentThread().interrupt();
            throw new IllegalStateException(
                    "Interrupted waiting for Minecraft's server thread", interrupted);
        } catch (TimeoutException expired) {
            // Never interrupt Minecraft's shared server thread. Cancellation prevents
            // an unstarted CompletableFuture supplier from running when its queue drains.
            operation.cancel(false);
            throw new IllegalStateException("Dedicated visual-test wall deadline expired", expired);
        } catch (ExecutionException failure) {
            Throwable cause = failure.getCause();
            if (cause instanceof Error error) {
                throw error;
            }
            if (cause instanceof RuntimeException runtime) {
                throw runtime;
            }
            throw new IllegalStateException("Server-thread operation failed", cause);
        }
    }

    @Override
    public void run(Consumer<MinecraftServer> operation) {
        compute(actual -> {
            operation.accept(actual);
            return null;
        });
    }

    @Override
    public void await(BooleanSupplier ready, int timeoutTicks) throws Exception {
        requireCoordinator();
        waitUntil(
                ready,
                server::isRunning,
                tick::get,
                System::nanoTime,
                endNanos,
                timeoutTicks,
                () -> Thread.sleep(10));
    }

    @FunctionalInterface
    interface Pause {
        void run() throws InterruptedException;
    }

    /**
     * Injectable clock/poll seam exercises stalled ticks and stopped servers without launching
     * Minecraft.
     */
    static void waitUntil(
            BooleanSupplier ready,
            BooleanSupplier running,
            IntSupplier tick,
            LongSupplier clock,
            long lifetimeEnd,
            int timeoutTicks,
            Pause pause)
            throws InterruptedException {
        if (timeoutTicks <= 0) {
            throw new IllegalArgumentException("Wait timeout must be positive");
        }
        int startTick = tick.getAsInt();
        long wallEnd = Math.min(lifetimeEnd, clock.getAsLong() + timeoutTicks * 50_000_000L);
        while (!ready.getAsBoolean()) {
            if (!running.getAsBoolean()) {
                throw new IllegalStateException("Server stopped during visual-test observation");
            }
            if (tick.getAsInt() - startTick >= timeoutTicks) {
                throw new IllegalStateException("Dedicated visual-test tick deadline expired");
            }
            if (clock.getAsLong() >= wallEnd) {
                throw new IllegalStateException("Dedicated visual-test wall deadline expired");
            }
            pause.run();
        }
    }

    private void requireCoordinator() {
        if (server.isSameThread()) {
            throw new IllegalStateException(
                    "A dedicated visual-test coordinator must never wait on the server thread");
        }
    }
}
