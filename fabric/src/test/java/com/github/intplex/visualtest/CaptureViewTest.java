package com.github.intplex.visualtest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;

import org.junit.jupiter.api.Test;

import java.awt.image.BufferedImage;

class CaptureViewTest {
    @Test
    void rotationUsesMinecraftPositiveDownPitchAndWrapsYaw() {
        assertTrue(CaptureView.anglesMatch(180, 90, -180, 90));
        assertTrue(CaptureView.anglesMatch(0, 20, 360, 20));
        assertFalse(CaptureView.anglesMatch(180, 90, 180, -90));
        assertFalse(CaptureView.anglesMatch(0, 20, 0, Double.NaN));
    }

    @Test
    void downwardSkyFrameIsUnusableEvenWithCorrectPlayerPose() {
        BufferedImage sky = uniform(176, 208, 249);
        JsonObject assessment = CaptureView.assess(sky, view(true, true, 90));
        assertEquals("unusable", assessment.get("status").getAsString());
        assertTrue(assessment.get("explanation").getAsString().contains("sky-colored"));
    }

    @Test
    void flatSurfaceIsFlaggedForReviewRatherThanCalledTerrainFailure() {
        JsonObject assessment = CaptureView.assess(uniform(50, 55, 65), view(true, true, 90));
        assertEquals("needs-review", assessment.get("status").getAsString());
    }

    @Test
    void imageDetailCannotCompensateForWrongRenderedCamera() {
        JsonObject assessment = CaptureView.assess(textured(), view(false, true, 60));
        assertEquals("unusable", assessment.get("status").getAsString());
        assertTrue(assessment.get("explanation").getAsString().contains("rendered camera"));
    }

    @Test
    void usefulViewNeedsGeometricTargetAsWellAsImageDetail() {
        assertEquals(
                "needs-review",
                CaptureView.assess(textured(), view(true, false, 20)).get("status").getAsString());
        JsonObject assessment = CaptureView.assess(textured(), view(true, true, 20));
        assertEquals("usable", assessment.get("status").getAsString());
        assertTrue(assessment.get("explanation").getAsString().contains("Inspect the image"));
    }

    @Test
    void texturedBlockAroundCameraStillRequiresReview() {
        JsonObject inside = view(true, true, 20);
        inside.addProperty("eyeInsideCollision", true);
        JsonObject assessment = CaptureView.assess(textured(), inside);
        assertEquals("needs-review", assessment.get("status").getAsString());
        assertTrue(assessment.get("explanation").getAsString().contains("inside solid"));
    }

    @Test
    void centerRayHitBeyondRenderDistanceCannotCertifyAVisibleTarget() {
        JsonObject distant = view(true, true, 90);
        distant.addProperty("targetDistance", 81.73);
        distant.addProperty("nominalRenderDistanceBlocks", 64);
        distant.addProperty("targetWithinNominalRenderDistance", false);
        JsonObject assessment = CaptureView.assess(textured(), distant);
        assertEquals("unusable", assessment.get("status").getAsString());
        assertFalse(assessment.get("retryable").getAsBoolean());
        assertTrue(assessment.get("explanation").getAsString().contains("81.73"));
        assertTrue(
                assessment
                        .get("explanation")
                        .getAsString()
                        .contains("64-block render/fog distance"));
        assertTrue(
                assessment
                        .get("explanation")
                        .getAsString()
                        .contains("requested pose was not changed"));
    }

    @Test
    void visibilityBoundIsFinitePositiveAndUsesTheEffectiveChunkDistance() {
        assertTrue(CaptureView.targetWithinNominalRenderDistance(48, 4));
        assertTrue(CaptureView.targetWithinNominalRenderDistance(64, 4));
        assertFalse(CaptureView.targetWithinNominalRenderDistance(64.01, 4));
        assertFalse(CaptureView.targetWithinNominalRenderDistance(-1, 4));
        assertFalse(CaptureView.targetWithinNominalRenderDistance(Double.NaN, 4));
        assertFalse(CaptureView.targetWithinNominalRenderDistance(1, 0));
    }

    @Test
    void actualExtractedCameraMismatchCannotBeHiddenByAValidPlayerPose() {
        JsonObject stale = view(true, true, 90);
        stale.addProperty("extractedCameraMatches", false);
        JsonObject assessment = CaptureView.assess(textured(), stale);
        assertEquals("unusable", assessment.get("status").getAsString());
        assertTrue(
                assessment
                        .get("explanation")
                        .getAsString()
                        .contains("extracted world-camera state"));
    }

    private static JsonObject view(boolean matches, boolean hit, int pitch) {
        JsonObject view = new JsonObject();
        view.addProperty("poseMatches", matches);
        view.addProperty("centerRayHit", hit);
        view.addProperty("pitch", pitch);
        return view;
    }

    private static BufferedImage uniform(int red, int green, int blue) {
        BufferedImage image = new BufferedImage(160, 90, BufferedImage.TYPE_INT_RGB);
        int rgb = red << 16 | green << 8 | blue;
        for (int y = 0; y < image.getHeight(); y++) {
            for (int x = 0; x < image.getWidth(); x++) {
                image.setRGB(x, y, rgb);
            }
        }
        return image;
    }

    private static BufferedImage textured() {
        BufferedImage image = new BufferedImage(160, 90, BufferedImage.TYPE_INT_RGB);
        for (int y = 0; y < image.getHeight(); y++) {
            for (int x = 0; x < image.getWidth(); x++) {
                image.setRGB(x, y, (x + y) % 2 == 0 ? 0x303040 : 0x809080);
            }
        }
        return image;
    }
}
