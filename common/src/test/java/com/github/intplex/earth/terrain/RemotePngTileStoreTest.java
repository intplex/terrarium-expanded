package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.AbstractExecutorService;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

class RemotePngTileStoreTest {
    @TempDir Path tempDir;

    @Test
    void immediateCompletionSucceedsAndEvictedTilesReloadFromDisk() {
        AtomicInteger downloads = new AtomicInteger();
        RemotePngTileStore<TestTile> store =
                store(
                        new ImmediateExecutor(),
                        key -> {
                            downloads.incrementAndGet();
                            return new byte[] {1};
                        },
                        (bytes, key) -> new TestTile(),
                        0);
        TileKey firstKey = new TileKey(1, 1);

        TestTile first = store.getOrLoad(firstKey);
        assertSame(first, store.getOrLoad(firstKey));
        store.getOrLoad(new TileKey(1, 2));
        assertNotSame(first, store.getOrLoad(firstKey));
        assertEquals(
                2, downloads.get(), "evicted tile should reload from disk, not a retained future");
    }

    @Test
    void failedFetchCanBeRetriedImmediately() {
        AtomicInteger downloads = new AtomicInteger();
        IOException failure = new IOException("temporary outage");
        RemotePngTileStore<TestTile> store =
                store(
                        new ImmediateExecutor(),
                        key -> {
                            if (downloads.incrementAndGet() == 1) {
                                throw failure;
                            }
                            return new byte[] {1};
                        },
                        (bytes, key) -> new TestTile(),
                        0);
        TileKey key = new TileKey(1, 1);

        assertSame(
                failure,
                assertThrows(IllegalStateException.class, () -> store.getOrLoad(key)).getCause());
        store.getOrLoad(key);
        assertEquals(2, downloads.get());
    }

    @Test
    void failedDecodeCanBeRetriedImmediately() {
        AtomicInteger decodes = new AtomicInteger();
        IllegalArgumentException failure = new IllegalArgumentException("invalid PNG");
        RemotePngTileStore<TestTile> store =
                store(
                        new ImmediateExecutor(),
                        key -> new byte[] {1},
                        (bytes, key) -> {
                            if (decodes.incrementAndGet() == 1) {
                                throw failure;
                            }
                            return new TestTile();
                        },
                        0);
        TileKey key = new TileKey(1, 1);

        assertSame(
                failure,
                assertThrows(TileUnavailableException.class, () -> store.getOrLoad(key))
                        .getCause());
        store.getOrLoad(key);
        assertEquals(2, decodes.get());
    }

    @Test
    void rejectedSubmissionDoesNotLeaveAnUnfinishedFuture() {
        ImmediateExecutor executor = new ImmediateExecutor();
        executor.rejectNext = true;
        RemotePngTileStore<TestTile> store =
                store(executor, key -> new byte[] {1}, (bytes, key) -> new TestTile(), 0);
        TileKey key = new TileKey(1, 1);

        assertThrows(RejectedExecutionException.class, () -> store.getOrLoad(key));
        store.getOrLoad(key);
    }

    @Test
    void failedPrefetchDoesNotFailRequiredTileOrPoisonLaterDemand() {
        TileKey center = new TileKey(1, 1);
        TileKey neighbor = new TileKey(0, 0);
        AtomicInteger neighborDownloads = new AtomicInteger();
        RemotePngTileStore<TestTile> store =
                store(
                        new ImmediateExecutor(),
                        key -> {
                            if (key.equals(neighbor) && neighborDownloads.incrementAndGet() == 1) {
                                throw new IOException("temporary prefetch outage");
                            }
                            return new byte[] {1};
                        },
                        (bytes, key) -> new TestTile(),
                        1);

        store.requireTile(center);
        store.getOrLoad(neighbor);
        assertEquals(2, neighborDownloads.get());
    }

    @Test
    void asyncRequestsShareLoadAndCancellationDoesNotAffectOtherCallers() {
        QueuedExecutor executor = new QueuedExecutor();
        AtomicInteger downloads = new AtomicInteger();
        RemotePngTileStore<TestTile> store =
                store(
                        executor,
                        key -> {
                            downloads.incrementAndGet();
                            return new byte[] {1};
                        },
                        (bytes, key) -> new TestTile(),
                        0);
        TileKey key = new TileKey(1, 1);

        CompletableFuture<TestTile> cancelled = store.requireTileAsync(key);
        CompletableFuture<TestTile> surviving = store.requireTileAsync(key);
        assertFalse(surviving.isDone());
        assertEquals(0, downloads.get());
        assertEquals(1, executor.queued.size());
        assertTrue(cancelled.cancel(true));

        executor.runAll();
        TestTile loaded = surviving.join();
        assertSame(loaded, store.requireTileAsync(key).join());
        assertSame(loaded, store.requireTile(key));
        assertEquals(1, downloads.get());
    }

    @Test
    void completingCallerFutureDoesNotCompleteSharedLoad() {
        QueuedExecutor executor = new QueuedExecutor();
        RemotePngTileStore<TestTile> store =
                store(executor, key -> new byte[] {1}, (bytes, key) -> new TestTile(), 0);
        TileKey key = new TileKey(1, 1);
        CompletableFuture<TestTile> first = store.requireTileAsync(key);
        CompletableFuture<TestTile> second = store.requireTileAsync(key);
        TestTile supplied = new TestTile();

        assertTrue(first.complete(supplied));
        assertFalse(second.isDone());
        executor.runAll();
        assertNotSame(supplied, second.join());
    }

    @Test
    void closeFailsQueuedRequestsEvenWhenExecutorDiscardsTasks() {
        QueuedExecutor executor = new QueuedExecutor();
        AtomicInteger downloads = new AtomicInteger();
        RemotePngTileStore<TestTile> store =
                store(
                        executor,
                        key -> {
                            downloads.incrementAndGet();
                            return new byte[] {1};
                        },
                        (bytes, key) -> new TestTile(),
                        0);
        CompletableFuture<TestTile> first = store.requireTileAsync(new TileKey(1, 1));
        CompletableFuture<TestTile> second = store.requireTileAsync(new TileKey(1, 2));

        store.close();
        executor.shutdownNow();
        assertInstanceOf(
                TileUnavailableException.class,
                assertThrows(CompletionException.class, first::join).getCause());
        assertInstanceOf(
                TileUnavailableException.class,
                assertThrows(CompletionException.class, second::join).getCause());
        assertEquals(0, downloads.get());
        assertInstanceOf(
                TileUnavailableException.class,
                assertThrows(
                                CompletionException.class,
                                () -> store.requireTileAsync(new TileKey(1, 3)).join())
                        .getCause());
    }

    @Test
    void closedStoreRejectsCachedTilesOnAllAccessPaths() {
        RemotePngTileStore<TestTile> store =
                store(
                        new ImmediateExecutor(),
                        key -> new byte[] {1},
                        (bytes, key) -> new TestTile(),
                        0);
        TileKey key = new TileKey(1, 1);
        store.requireTile(key);
        store.close();

        assertThrows(TileUnavailableException.class, () -> store.requireTile(key));
        assertThrows(TileUnavailableException.class, () -> store.getOrLoad(key));
        assertInstanceOf(
                TileUnavailableException.class,
                assertThrows(CompletionException.class, () -> store.requireTileAsync(key).join())
                        .getCause());
    }

    @Test
    void closingRasterServiceFailsLoadsWithoutShuttingDownSharedExecutor() {
        QueuedExecutor executor = new QueuedExecutor();
        EcoregionTileService service =
                new EcoregionTileService(
                        new EcoregionTileService.Config(
                                tempDir, executor, key -> new byte[] {1}, 1024L, 0, 0, false));
        CompletableFuture<EcoregionTile> pending =
                service.requireTileAsync(new TileKey(1, 1)).toCompletableFuture();

        service.close();
        assertFalse(executor.isShutdown());
        assertInstanceOf(
                TileUnavailableException.class,
                assertThrows(CompletionException.class, pending::join).getCause());
        executor.runAll();
    }

    private RemotePngTileStore<TestTile> store(
            ExecutorService executor,
            RemotePngTileStore.TileFetcher fetcher,
            RemotePngTileStore.TileDecoder<TestTile> decoder,
            int prefetchRadius) {
        return new RemotePngTileStore<>(
                new RemotePngTileStore.StoreConfig<>(
                        tempDir, executor, fetcher, decoder, key -> true, 1, 0, prefetchRadius));
    }

    private static final class TestTile implements WeightedCacheValue {
        @Override
        public int estimatedBytes() {
            return 1;
        }
    }

    private static final class QueuedExecutor extends AbstractExecutorService {
        private final ArrayDeque<Runnable> queued = new ArrayDeque<>();
        private boolean shutdown;

        void runAll() {
            while (!queued.isEmpty()) {
                queued.removeFirst().run();
            }
        }

        @Override
        public void execute(Runnable command) {
            if (shutdown) {
                throw new RejectedExecutionException("synthetic shutdown");
            }
            queued.addLast(command);
        }

        @Override
        public void shutdown() {
            shutdown = true;
        }

        @Override
        public List<Runnable> shutdownNow() {
            shutdown();
            List<Runnable> abandoned = new ArrayList<>(queued);
            queued.clear();
            return abandoned;
        }

        @Override
        public boolean isShutdown() {
            return shutdown;
        }

        @Override
        public boolean isTerminated() {
            return shutdown && queued.isEmpty();
        }

        @Override
        public boolean awaitTermination(long timeout, TimeUnit unit) {
            return isTerminated();
        }
    }

    // Forces completion before whenComplete is attached, reproducing the race
    // deterministically without depending on thread scheduling or disk speed.
    private static final class ImmediateExecutor extends AbstractExecutorService {
        private boolean shutdown;
        private boolean rejectNext;

        @Override
        public void execute(Runnable command) {
            if (shutdown || rejectNext) {
                rejectNext = false;
                throw new RejectedExecutionException("synthetic rejection");
            }
            command.run();
        }

        @Override
        public void shutdown() {
            shutdown = true;
        }

        @Override
        public List<Runnable> shutdownNow() {
            shutdown();
            return List.of();
        }

        @Override
        public boolean isShutdown() {
            return shutdown;
        }

        @Override
        public boolean isTerminated() {
            return shutdown;
        }

        @Override
        public boolean awaitTermination(long timeout, TimeUnit unit) {
            return shutdown;
        }
    }
}
