package com.github.intplex.earth.terrain;

import java.util.function.IntBinaryOperator;

/** Filters the faint fringes of downsampled seasonality tiles before inland analysis. */
final class InlandWaterCoverage {
    static final int UNAVAILABLE = -1;
    private static final int FIRST_FINE_ZOOM = 11;
    private static final int STRONG = 128;
    private static final int TIED_PEAK = 96;
    private static final int MIN_CENTER = 64;
    private static final int MIN_CHANNEL_SUPPORT = 32;

    private InlandWaterCoverage() {}

    /**
     * The center has already passed the month threshold. Neighbors supply original seasonally
     * eligible opacity, never another filtered decision.
     */
    static boolean accepts(int zoom, int center, IntBinaryOperator opacity) {
        if (zoom >= FIRST_FINE_ZOOM || center >= STRONG) {
            return true;
        }
        if (center < MIN_CENTER) {
            return false;
        }
        return hasSupport(center, opacity);
    }

    private static boolean hasSupport(int center, IntBinaryOperator opacity) {
        int n = opacity.applyAsInt(0, -1);
        int s = opacity.applyAsInt(0, 1);
        int w = opacity.applyAsInt(-1, 0);
        int e = opacity.applyAsInt(1, 0);
        int nw = opacity.applyAsInt(-1, -1);
        int ne = opacity.applyAsInt(1, -1);
        int sw = opacity.applyAsInt(-1, 1);
        int se = opacity.applyAsInt(1, 1);
        if (n == UNAVAILABLE
                || s == UNAVAILABLE
                || w == UNAVAILABLE
                || e == UNAVAILABLE
                || nw == UNAVAILABLE
                || ne == UNAVAILABLE
                || sw == UNAVAILABLE
                || se == UNAVAILABLE) {
            return false;
        }

        // A thin channel has support along its axis and weaker banks across it.
        if (channel(center, n, s, w, e)
                || channel(center, w, e, n, s)
                || channel(center, nw, se, ne, sw)
                || channel(center, ne, sw, nw, se)) {
            return true;
        }

        // Keep local peaks. Allow stronger peaks to span several pixels with
        // equal opacity, so a flat pond remains connected.
        int cardinal = Math.max(Math.max(n, s), Math.max(w, e));
        int diagonal = Math.max(Math.max(nw, se), Math.max(ne, sw));
        int maxNeighbor = Math.max(cardinal, diagonal);
        return center > maxNeighbor || (center == maxNeighbor && center >= TIED_PEAK);
    }

    private static boolean channel(int center, int a, int b, int left, int right) {
        int support = Math.min(a, b);
        if (left < center && right < center) {
            return support >= MIN_CHANNEL_SUPPORT;
        }
        // A two-pixel-wide channel can tie on one side. Require both
        // longitudinal neighbors to be strong enough to qualify as centers.
        return support >= MIN_CENTER
                && Math.max(left, right) == center
                && Math.min(left, right) < center;
    }
}
