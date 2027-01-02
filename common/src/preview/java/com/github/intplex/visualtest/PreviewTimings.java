package com.github.intplex.visualtest;

import com.google.gson.JsonObject;

import java.lang.management.ManagementFactory;
import java.util.LinkedHashMap;
import java.util.Map;

/** Coordinator phase clocks; JVM CPU includes worker, compiler and garbage collector threads. */
final class PreviewTimings {
    private final String scope;
    private final long started = System.nanoTime();
    private final long cpuStarted = cpuTime();
    private final Map<String, Totals> phases = new LinkedHashMap<>();
    private Phase active;

    PreviewTimings(String scope) {
        this.scope = scope;
    }

    Phase measure(String name) {
        return new Phase(name);
    }

    void next(String name) {
        end();
        active = measure(name);
    }

    void end() {
        if (active != null) {
            active.close();
            active = null;
        }
    }

    void merge(PreviewTimings other) {
        other.phases.forEach((name, values) ->
                phases.computeIfAbsent(name, ignored -> new Totals()).add(values));
    }

    JsonObject snapshot() {
        JsonObject result = new JsonObject();
        result.addProperty("scope", scope);
        result.addProperty("elapsedSeconds", seconds(System.nanoTime() - started));
        long cpuNow = cpuTime();
        if (cpuStarted >= 0 && cpuNow >= 0) {
            result.addProperty("processCpuSeconds", seconds(Math.max(0, cpuNow - cpuStarted)));
        }
        JsonObject values = new JsonObject();
        phases.forEach((name, totals) -> {
            JsonObject phase = new JsonObject();
            phase.addProperty("elapsedSeconds", seconds(totals.elapsed));
            if (totals.cpuAvailable) {
                phase.addProperty("processCpuSeconds", seconds(totals.cpu));
            }
            phase.addProperty("count", totals.count);
            values.add(name, phase);
        });
        result.add("phases", values);
        result.addProperty(
                "policy",
                "Elapsed phases are coordinator wall intervals. Process CPU is measured across all JVM threads, including sampling, I/O, JIT and GC. Nested batch/task scopes and parallel waits overlap and must not be added. Exact terminal publication is recorded afterward in the operational timings sidecar; sidecar I/O is excluded.");
        return result;
    }

    final class Phase implements AutoCloseable {
        private final String name;
        private final long began = System.nanoTime();
        private final long cpuBegan = cpuTime();
        private boolean closed;

        private Phase(String name) {
            this.name = name;
        }

        @Override
        public void close() {
            if (closed) {
                return;
            }
            closed = true;
            Totals totals = phases.computeIfAbsent(name, ignored -> new Totals());
            totals.elapsed += System.nanoTime() - began;
            long cpuNow = cpuTime();
            if (cpuBegan < 0 || cpuNow < 0) {
                totals.cpuAvailable = false;
            } else {
                totals.cpu += Math.max(0, cpuNow - cpuBegan);
            }
            totals.count++;
        }
    }

    private static long cpuTime() {
        var bean = ManagementFactory.getOperatingSystemMXBean();
        return bean instanceof com.sun.management.OperatingSystemMXBean operatingSystem
                ? operatingSystem.getProcessCpuTime()
                : -1;
    }

    private static double seconds(long nanos) {
        return nanos / 1_000_000_000.0;
    }

    private static final class Totals {
        long elapsed, cpu, count;
        boolean cpuAvailable = true;

        void add(Totals other) {
            elapsed += other.elapsed;
            cpu += other.cpu;
            count += other.count;
            cpuAvailable &= other.cpuAvailable;
        }
    }
}
