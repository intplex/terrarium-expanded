package com.github.intplex.earth.terrain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.github.intplex.earth.EarthGenConfig;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.AbstractExecutorService;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import javax.imageio.ImageIO;

class TerrainServicesAsyncSamplingTest {
    private static final String SOURCE = "https://example.com/ecoregions";

    @TempDir Path tempDir;

    @BeforeEach
    void resetRuntime() {
        TerrainServices.resetForTesting();
    }

    @AfterEach
    void restoreRuntime() {
        TerrainServices.resetForTesting();
    }

    @Test
    void unavailableRuntimeFailsWithoutInitializingIt() {
        long generation = TerrainServices.runtimeGeneration();
        assertTileFailure(
                TerrainServices.sampleEcoregionColorAsync(0, 0, 8, SOURCE).toCompletableFuture());
        assertEquals(generation, TerrainServices.runtimeGeneration());
    }

    @Test
    void samplesCapturedZoomAndNormalizesSourceWithoutChangingActiveProfile() throws IOException {
        BufferedImage image = new BufferedImage(1024, 1024, BufferedImage.TYPE_INT_RGB);
        image.setRGB(256, 0, 0x112233);
        image.setRGB(16, 0, 0x445566);
        byte[] png = png(image);
        AtomicInteger downloads = new AtomicInteger();
        AtomicReference<TileKey> requestedKey = new AtomicReference<>();
        QueuedExecutor executor =
                install(
                        12,
                        key -> {
                            downloads.incrementAndGet();
                            requestedKey.set(key);
                            return png;
                        });
        long generation = TerrainServices.runtimeGeneration();

        CompletableFuture<Integer> sample =
                TerrainServices.sampleEcoregionColorAsync(256, 0, 8, " " + SOURCE + "/// ")
                        .toCompletableFuture();
        assertFalse(sample.isDone());
        assertEquals(0, downloads.get());
        executor.runAll();

        assertEquals(0x112233, sample.join());
        assertEquals(new TileKey(32, 32), requestedKey.get());
        assertEquals(1, downloads.get());
        assertEquals(12, EarthGenConfig.activeZoom());
        assertEquals(generation, TerrainServices.runtimeGeneration());
    }

    @Test
    void mismatchedSourceFailsWithoutFetchingOrChangingRuntime() {
        AtomicInteger downloads = new AtomicInteger();
        QueuedExecutor executor =
                install(
                        10,
                        key -> {
                            downloads.incrementAndGet();
                            return new byte[] {1};
                        });
        long generation = TerrainServices.runtimeGeneration();

        assertTileFailure(
                TerrainServices.sampleEcoregionColorAsync(
                                0, 0, 8, "https://example.com/other-source")
                        .toCompletableFuture());
        executor.runAll();
        assertEquals(0, downloads.get());
        assertEquals(10, EarthGenConfig.activeZoom());
        assertEquals(generation, TerrainServices.runtimeGeneration());
    }

    @Test
    void shutdownFailsQueuedSamplesAndDoesNotRunTheirDownloads() {
        AtomicInteger downloads = new AtomicInteger();
        QueuedExecutor executor =
                install(
                        8,
                        key -> {
                            downloads.incrementAndGet();
                            return new byte[] {1};
                        });
        CompletableFuture<Integer> sample =
                TerrainServices.sampleEcoregionColorAsync(0, 0, 8, SOURCE).toCompletableFuture();

        TerrainServices.shutdown();
        assertTileFailure(sample);
        assertFalse(executor.isShutdown(), "service closure must preserve the borrowed executor");
        executor.runAll();
        assertEquals(0, downloads.get());
        assertTileFailure(
                TerrainServices.sampleEcoregionColorAsync(0, 0, 8, SOURCE).toCompletableFuture());
    }

    @Test
    void executorRejectionBecomesTypedDataFailure() {
        QueuedExecutor executor = install(8, key -> new byte[] {1});
        executor.shutdownNow();
        assertTileFailure(
                TerrainServices.sampleEcoregionColorAsync(0, 0, 8, SOURCE).toCompletableFuture());
    }

    @Test
    void fetchFailureRemainsTypedAndCanBeRetried() throws IOException {
        byte[] png = png(new BufferedImage(1024, 1024, BufferedImage.TYPE_INT_RGB));
        AtomicInteger downloads = new AtomicInteger();
        QueuedExecutor executor =
                install(
                        8,
                        key -> {
                            if (downloads.incrementAndGet() == 1) {
                                throw new IOException("synthetic outage");
                            }
                            return png;
                        });
        CompletableFuture<Integer> failed =
                TerrainServices.sampleEcoregionColorAsync(0, 0, 8, SOURCE).toCompletableFuture();
        executor.runAll();
        assertTileFailure(failed);

        CompletableFuture<Integer> retried =
                TerrainServices.sampleEcoregionColorAsync(0, 0, 8, SOURCE).toCompletableFuture();
        executor.runAll();
        assertEquals(0, retried.join());
        assertEquals(2, downloads.get());
    }

    @Test
    void outOfBoundsAndExtremeCoordinatesFailWithoutFetching() {
        AtomicInteger downloads = new AtomicInteger();
        QueuedExecutor executor =
                install(
                        8,
                        key -> {
                            downloads.incrementAndGet();
                            return new byte[] {1};
                        });
        for (int coordinate : new int[] {-32769, 32768, Integer.MIN_VALUE, Integer.MAX_VALUE}) {
            CompletionException failure =
                    assertThrows(
                            CompletionException.class,
                            () ->
                                    TerrainServices.sampleEcoregionColorAsync(
                                                    coordinate, 0, 8, SOURCE)
                                            .toCompletableFuture()
                                            .join());
            assertInstanceOf(IllegalArgumentException.class, failure.getCause());
        }
        executor.runAll();
        assertEquals(0, downloads.get());
    }

    private QueuedExecutor install(int zoom, EcoregionTileService.TileDownloader downloader) {
        TerrainServices.syncEarthProfile(
                new EarthGenerationProfile(
                        zoom,
                        180,
                        20,
                        EarthGenerationProfile.DEFAULT_TERRAIN_BASE_URL,
                        SOURCE,
                        EarthGenerationProfile.DEFAULT_SURFACE_WATER_BASE_URL,
                        EarthGenerationProfile.TERRAIN_FIXES_NONE,
                        EarthWorldgenToggles.defaults(),
                        false));
        QueuedExecutor executor = new QueuedExecutor();
        EcoregionTileService service =
                new EcoregionTileService(
                        new EcoregionTileService.Config(
                                tempDir.resolve("tiles"),
                                executor,
                                downloader,
                                8L * 1024L * 1024L,
                                0,
                                0,
                                false));
        TerrainServices.overrideServicesForTesting(null, null, service, null);
        return executor;
    }

    private static byte[] png(BufferedImage image) throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        ImageIO.write(image, "png", output);
        return output.toByteArray();
    }

    private static void assertTileFailure(CompletableFuture<?> future) {
        assertInstanceOf(
                TileUnavailableException.class,
                assertThrows(CompletionException.class, future::join).getCause());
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
}
