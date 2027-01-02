package com.github.intplex.visualtest;

import java.awt.Color;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** Versioned, namespaced-ID palette shared by preview and generated observations. */
public final class BiomePalette {
    public static final String VERSION = "vanilla-biome-id-sha256-hsv-v1";

    private BiomePalette() {}

    public static String color(String id) {
        try {
            byte[] hash =
                    MessageDigest.getInstance("SHA-256")
                            .digest(id.getBytes(StandardCharsets.UTF_8));
            int rgb =
                    Color.HSBtoRGB(
                            ((hash[0] & 255) * 256 + (hash[1] & 255)) / 65536f,
                            .45f + (hash[2] & 255) / 255f * .25f,
                            .7f + (hash[3] & 255) / 255f * .2f);
            return String.format("#%06x", rgb & 0xffffff);
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }
}
