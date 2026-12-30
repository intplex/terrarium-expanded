package com.github.intplex.visualtest;

/** Pure relief arithmetic shared by test tools, outside production mod sources. */
public final class ReliefMath {
    public static final String VERSION = "northwest-315-altitude-45-v1";

    private ReliefMath() { }

    /**
     * Lambertian illumination for east/south block-height derivatives. The
     * upward normal is (-dx, 1, -dz), the northwest light is (-.5, sqrt(.5), -.5),
     * and the vertical scale is one. Callers decide whether neighbours exist.
     */
    public static double hillshade(double dx, double dz) {
        return Math.max(0, (dx * .5 + Math.sqrt(.5) + dz * .5) / Math.sqrt(dx * dx + 1 + dz * dz));
    }

    /** Preserve the diagnostic PNG's historical 32..255 display range. */
    public static int diagnosticGray(double dx, double dz) {
        return 32 + (int) Math.round(223 * hillshade(dx, dz));
    }
}
