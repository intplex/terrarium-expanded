package com.github.intplex.earth.terrain;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SurfaceWaterClassifierTest {
    @Test
    void classifierDecodesCanonicalSeasonalityWaterColors() {
        assertEquals(12, SurfaceWaterClassifier.seasonalityMonths(0xFF0000AA));
        assertEquals(1, SurfaceWaterClassifier.seasonalityMonths(0xFF99D9EA));
    }

    @Test
    void classifierRejectsDryAndNoDataColorsEvenWhenOpaque() {
        assertEquals(0, SurfaceWaterClassifier.seasonalityMonths(0xFFFFFFFF));
        assertEquals(0, SurfaceWaterClassifier.seasonalityMonths(0xFFCCCCCC));
    }

    @Test
    void classifierDoesNotTreatAlphaAloneAsWater() {
        assertEquals(0, SurfaceWaterClassifier.seasonalityMonths(0x000000AA));
        assertEquals(0, SurfaceWaterClassifier.seasonalityMonths(0xFFFFFFFF));
    }

    @Test
    void classifierApproximatesRealWmtsSeasonalityShade() {
        assertEquals(11, SurfaceWaterClassifier.seasonalityMonths(0xFF0C12AF));
        assertTrue(SurfaceWaterClassifier.isWater(0xFF0C12AF, 10));
        assertFalse(SurfaceWaterClassifier.isWater(0xFF0C12AF, 12));
    }

    @Test
    void knownPixelsRequireARecognizedWaterOrExplicitDryColor() {
        assertTrue(SurfaceWaterClassifier.isKnownPixel(0xFF0000AA));
        assertTrue(SurfaceWaterClassifier.isKnownPixel(0xFF99D9EA));
        assertTrue(SurfaceWaterClassifier.isKnownPixel(0xFF0C12AF));
        assertTrue(SurfaceWaterClassifier.isKnownPixel(0xFFFFFFFF));
        assertFalse(SurfaceWaterClassifier.isKnownPixel(0xFFCCCCCC));
        assertFalse(SurfaceWaterClassifier.isKnownPixel(0xFF000000));
        assertFalse(SurfaceWaterClassifier.isKnownPixel(0xFFFF0000));
    }

    @Test
    void knownDryToleranceUsesTheExistingInclusiveColorDistance() {
        assertTrue(SurfaceWaterClassifier.isKnownPixel(0xFFDFFFFF));
        assertFalse(SurfaceWaterClassifier.isKnownPixel(0xFFDEFFFF));
        assertEquals(0, SurfaceWaterClassifier.seasonalityMonths(0xFFDFFFFF));
    }

    @Test
    void nonzeroOpacityRecognizedPixelsStayKnownAndRetainLegacyWaterClassification() {
        assertTrue(SurfaceWaterClassifier.isWater(0x800000AA, 10));
        assertTrue(SurfaceWaterClassifier.isKnownPixel(0x800000AA));
        assertTrue(SurfaceWaterClassifier.isKnownPixel(0xFE0000AA));
        assertFalse(SurfaceWaterClassifier.isKnownPixel(0x00FFFFFF));
        assertFalse(SurfaceWaterClassifier.isKnownPixel(0x000000AA));
        assertFalse(SurfaceWaterClassifier.isKnownPixel(0x80CCCCCC));
        assertFalse(SurfaceWaterClassifier.isKnownPixel(0x80FF0000));
        assertTrue(SurfaceWaterClassifier.isKnownPixel(0xFEFFFFFF));
        assertEquals(0, SurfaceWaterClassifier.seasonalityMonths(0x000000AA));
    }

}
