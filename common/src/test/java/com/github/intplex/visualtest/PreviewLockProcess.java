package com.github.intplex.visualtest;

import java.nio.channels.FileChannel;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;

/** Minimal subprocess fixture: no registry/bootstrap or geographic data is loaded. */
public final class PreviewLockProcess {
    public static void main(String[] arguments) throws Exception {
        if (arguments[0].equals("probe")) {
            try (var channel =
                            FileChannel.open(
                                    Path.of(arguments[1]),
                                    StandardOpenOption.READ,
                                    StandardOpenOption.WRITE);
                    var lease = channel.tryLock()) {
                System.out.println(lease == null ? "busy" : "free");
            }
        } else if (arguments[0].equals("runtime")) {
            try (var lease = PreviewRuntimeLease.acquire(Path.of(arguments[1]))) {
                System.out.println("held");
                System.out.flush();
                System.in.read();
            }
        } else {
            try (var channel =
                            FileChannel.open(
                                    Path.of(arguments[1]),
                                    StandardOpenOption.CREATE,
                                    StandardOpenOption.READ,
                                    StandardOpenOption.WRITE);
                    var lease = channel.lock(0, 1, false)) {
                System.out.println("held");
                System.out.flush();
                System.in.read();
            }
        }
    }
}
