package com.github.intplex.visualtest;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.nio.file.Path;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;

/** Owns only the helper process it creates, with an explicit readiness handshake. */
final class PreviewTestLeaseProcess implements AutoCloseable {
    private final Process process;

    private PreviewTestLeaseProcess(Process process) {
        this.process = process;
    }

    static PreviewTestLeaseProcess start(String mode, Path path) throws Exception {
        String executable =
                Path.of(
                                System.getProperty("java.home"),
                                "bin",
                                System.getProperty("os.name").startsWith("Windows")
                                        ? "java.exe"
                                        : "java")
                        .toString();
        String classpath =
                Path.of(
                                PreviewLockProcess.class
                                        .getProtectionDomain()
                                        .getCodeSource()
                                        .getLocation()
                                        .toURI())
                        + File.pathSeparator
                        + Path.of(
                                PreviewRuntimeLease.class
                                        .getProtectionDomain()
                                        .getCodeSource()
                                        .getLocation()
                                        .toURI());
        Process process =
                new ProcessBuilder(
                                executable,
                                "-cp",
                                classpath,
                                PreviewLockProcess.class.getName(),
                                mode,
                                path.toString())
                        .redirectError(ProcessBuilder.Redirect.INHERIT)
                        .start();
        try {
            BufferedReader reader =
                    new BufferedReader(new InputStreamReader(process.getInputStream()));
            String ready =
                    CompletableFuture.supplyAsync(
                                    () -> {
                                        try {
                                            return reader.readLine();
                                        } catch (java.io.IOException failure) {
                                            throw new java.io.UncheckedIOException(failure);
                                        }
                                    })
                            .get(20, TimeUnit.SECONDS);
            if (!"held".equals(ready)) {
                throw new IllegalStateException(
                        "Lease fixture failed to acquire its lock: " + ready);
            }
            return new PreviewTestLeaseProcess(process);
        } catch (Throwable failure) {
            process.destroyForcibly();
            process.waitFor(10, TimeUnit.SECONDS);
            throw failure;
        }
    }

    void crash() throws Exception {
        process.destroyForcibly();
        if (!process.waitFor(10, TimeUnit.SECONDS)) {
            throw new IllegalStateException("Lease fixture did not exit after termination");
        }
    }

    @Override
    public void close() throws Exception {
        if (!process.isAlive()) {
            return;
        }
        process.getOutputStream().write('\n');
        process.getOutputStream().flush();
        if (!process.waitFor(10, TimeUnit.SECONDS)) {
            crash();
            throw new IllegalStateException("Lease fixture did not release normally");
        }
        if (process.exitValue() != 0) {
            throw new IllegalStateException("Lease fixture exited unsuccessfully");
        }
    }
}
