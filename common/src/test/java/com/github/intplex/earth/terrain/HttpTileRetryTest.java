package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.IntUnaryOperator;

class HttpTileRetryTest {
    private HttpServer server;
    private final AtomicInteger requests = new AtomicInteger();
    private final List<Integer> delays = new ArrayList<>();

    @AfterEach
    void close() {
        if (server != null) {
            server.stop(0);
        }
        Thread.interrupted();
    }

    @Test
    void transientFailureRetriesFiveTimesAndPreservesLastCause() throws Exception {
        var fetcher = fetcher(attempt -> 503, delays::add);
        IOException failure =
                assertThrows(IOException.class, () -> fetcher.fetch(new TileKey(1, 1)));
        assertEquals(6, requests.get());
        assertEquals(List.of(1, 2, 3, 4, 5), delays);
        assertTrue(failure.getMessage().contains("6 attempts"));
        assertTrue(failure.getCause().getMessage().contains("503"));
    }

    @Test
    void rateLimitThenRecoveryReturnsRealBytesWithoutExtraAttempts() throws Exception {
        var fetcher = fetcher(attempt -> attempt < 3 ? 429 : 200, delays::add);
        assertArrayEquals(new byte[] {42}, fetcher.fetch(new TileKey(1, 1)));
        assertEquals(3, requests.get());
        assertEquals(List.of(1, 2), delays);
    }

    @Test
    void permanentMissingTileIsNotRetried() throws Exception {
        var fetcher = fetcher(attempt -> 404, delays::add);
        var failure =
                assertThrows(
                        RemotePngTileStore.HttpStatusException.class,
                        () -> fetcher.fetch(new TileKey(1, 1)));
        assertEquals(404, failure.statusCode());
        assertEquals(1, requests.get());
        assertTrue(delays.isEmpty());
    }

    @Test
    void shutdownInterruptsBackoffWithoutAnotherRequest() throws Exception {
        var fetcher =
                fetcher(
                        attempt -> 503,
                        attempt -> {
                            throw new InterruptedException("shutdown");
                        });
        IOException failure =
                assertThrows(IOException.class, () -> fetcher.fetch(new TileKey(1, 1)));
        assertInstanceOf(InterruptedException.class, failure.getCause());
        assertTrue(Thread.currentThread().isInterrupted());
        assertEquals(1, requests.get());
    }

    @Test
    void connectionFailureAlsoUsesAllFiveDelays() throws Exception {
        var fetcher = fetcher(attempt -> 200, delays::add);
        server.stop(0);
        assertThrows(IOException.class, () -> fetcher.fetch(new TileKey(1, 1)));
        assertEquals(List.of(1, 2, 3, 4, 5), delays);
    }

    @Test
    void jitterHasExponentialWindowsAndACap() {
        for (int attempt = 1; attempt <= 5; attempt++) {
            long maximum = 1_000L << (attempt - 1);
            assertEquals(maximum / 2, TileRetryPolicy.delayMillis(attempt, 0));
            assertEquals(maximum, TileRetryPolicy.delayMillis(attempt, 1));
            assertTrue(
                    TileRetryPolicy.delayMillis(attempt, 0.8)
                            > TileRetryPolicy.delayMillis(attempt, 0.2));
        }
        assertEquals(30_000, TileRetryPolicy.delayMillis(Integer.MAX_VALUE, 1));
    }

    private RemotePngTileStore.HttpTileFetcher fetcher(
            IntUnaryOperator status, RemotePngTileStore.RetryWaiter waiter) throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext(
                "/",
                exchange -> {
                    try (exchange) {
                        exchange.sendResponseHeaders(
                                status.applyAsInt(requests.incrementAndGet()), 1);
                        exchange.getResponseBody().write(42);
                    }
                });
        server.start();
        URI uri = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/tile.png");
        return new RemotePngTileStore.HttpTileFetcher(
                key -> uri, RemotePngTileStore.HttpFetchConfig.defaults(), waiter);
    }
}
