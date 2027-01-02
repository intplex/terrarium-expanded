package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

class RemotePngIoTimingTest {
    @TempDir Path temporary;

    @Test
    void measuresDownloadsDiskDecodingAndFailuresWithoutTimingMemoryHits() throws Exception {
        var recorder = new Recorder();
        var executor = Executors.newSingleThreadExecutor();
        SourceInputObservation.install(recorder);
        try {
            var store =
                    new RemotePngTileStore<>(
                            new RemotePngTileStore.StoreConfig<>(
                                    temporary,
                                    executor,
                                    key -> {
                                        if (key.y() == 3) {
                                            throw new IOException("synthetic outage");
                                        }
                                        return new byte[] {1, 2, 3};
                                    },
                                    (bytes, key) -> new Tile(),
                                    key -> true,
                                    1024,
                                    120,
                                    0));
            var key = new TileKey(1, 2);
            store.getOrLoad(key);
            assertEquals(1, recorder.count("download"));
            assertEquals(3, recorder.bytes("download"));
            assertEquals(1, recorder.count("cacheWrite"));
            assertEquals(1, recorder.count("decode"));
            assertEquals(1, recorder.count("sourceWait"));
            store.getOrLoad(key);
            assertEquals(1, recorder.count("sourceWait"), "memory hits do not enter timed I/O");
            store.clearMemoryCache();
            store.getOrLoad(key);
            assertEquals(1, recorder.count("diskRead"));
            assertEquals(3, recorder.bytes("diskRead"));
            assertEquals(2, recorder.count("decode"));
            assertEquals(1, recorder.count("download"));
            assertThrows(TileUnavailableException.class, () -> store.getOrLoad(new TileKey(1, 3)));
            assertEquals(2, recorder.count("download"));
            assertEquals(3, recorder.bytes("download"));
            assertEquals(
                    1,
                    recorder.operations.stream()
                            .filter(op -> op.name().equals("download") && !op.successful())
                            .count());
            assertEquals(1, recorder.count("cacheWrite"));
        } finally {
            executor.shutdownNow();
            assertTrue(executor.awaitTermination(5, TimeUnit.SECONDS));
            SourceInputObservation.remove(recorder);
        }
    }

    @Test
    void recordsEveryHttpAttemptAndRetryDelay() throws Exception {
        var recorder = new Recorder();
        AtomicInteger attempts = new AtomicInteger();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext(
                "/tile",
                exchange -> {
                    byte[] body = {1, 2};
                    exchange.sendResponseHeaders(
                            attempts.incrementAndGet() == 1 ? 500 : 200, body.length);
                    try (var output = exchange.getResponseBody()) {
                        output.write(body);
                    }
                });
        server.start();
        SourceInputObservation.install(recorder);
        try {
            URI uri = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/tile");
            var fetcher =
                    new RemotePngTileStore.HttpTileFetcher(
                            key -> uri,
                            new RemotePngTileStore.HttpFetchConfig(
                                    2, Duration.ofSeconds(2), Duration.ofSeconds(2)),
                            attempt -> {});
            assertEquals(2, fetcher.fetch(new TileKey(1, 2)).length);
            assertEquals(2, recorder.count("httpRequest"));
            assertEquals(
                    1,
                    recorder.operations.stream()
                            .filter(op -> op.name().equals("httpRequest") && !op.successful())
                            .count());
            assertEquals(4, recorder.bytes("httpRequest"), "includes the failed response payload");
            assertEquals(1, recorder.count("retryWait"));
        } finally {
            SourceInputObservation.remove(recorder);
            server.stop(0);
        }
    }

    private record Tile() implements WeightedCacheValue {
        @Override
        public int estimatedBytes() {
            return 8;
        }
    }

    private record Operation(String name, long bytes, boolean successful) {}

    private static final class Recorder implements SourceInputObservation.Observer {
        final ConcurrentLinkedQueue<Operation> operations = new ConcurrentLinkedQueue<>();

        @Override
        public void observe(
                SourceInputObservation.Descriptor source,
                String resource,
                String hash,
                long bytes,
                String outcome,
                String origin) {}

        @Override
        public void io(String name, long nanos, long bytes, boolean successful) {
            assertTrue(nanos >= 0);
            operations.add(new Operation(name, bytes, successful));
        }

        long count(String name) {
            return operations.stream().filter(op -> op.name().equals(name)).count();
        }

        long bytes(String name) {
            return operations.stream()
                    .filter(op -> op.name().equals(name))
                    .mapToLong(Operation::bytes)
                    .sum();
        }
    }
}
