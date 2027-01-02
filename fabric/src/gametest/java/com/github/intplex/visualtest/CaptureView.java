package com.github.intplex.visualtest;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import net.fabricmc.fabric.api.client.gametest.v1.context.ClientGameTestContext;
import net.fabricmc.fabric.api.client.gametest.v1.screenshot.TestScreenshotOptions;
import net.minecraft.client.DeltaTracker;
import net.minecraft.client.Minecraft;
import net.minecraft.world.level.ClipContext;
import net.minecraft.world.phys.HitResult;
import net.minecraft.world.phys.Vec3;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.Map;

import javax.imageio.ImageIO;

/** Rendered-camera evidence and conservative checks for uninformative frames. */
final class CaptureView {
    private CaptureView() {}

    record Frame(
            Path image, JsonObject renderedCamera, JsonObject usefulness, JsonArray attempts) {}

    static Frame capture(
            ClientGameTestContext context,
            String id,
            Path directory,
            int width,
            int height,
            float yaw,
            float pitch)
            throws IOException {
        JsonArray attempts = new JsonArray();
        for (int attempt = 1; attempt <= 2; attempt++) {
            JsonObject prepared = context.computeOnClient(client -> prepare(client, yaw, pitch));
            Path image =
                    context.takeScreenshot(
                            TestScreenshotOptions.of(id)
                                    .disableCounterPrefix()
                                    .withTickDelta(1)
                                    .withSize(width, height)
                                    .withDestinationDir(directory));
            JsonObject view = context.computeOnClient(client -> observe(client, yaw, pitch));
            view.add("preparedCamera", prepared);
            view.addProperty("observationPhase", "after-screenshot-helper-return");
            BufferedImage decoded = ImageIO.read(image.toFile());
            if (decoded == null || decoded.getWidth() != width || decoded.getHeight() != height) {
                throw new IOException("Capture is not a decoded " + width + "x" + height + " PNG");
            }
            JsonObject usefulness = assess(decoded, view);
            JsonObject entry = new JsonObject();
            entry.addProperty("attempt", attempt);
            entry.addProperty("sha256", FoundationFiles.sha256(image));
            entry.add("renderedCamera", view);
            entry.add("usefulness", usefulness);
            attempts.add(entry);
            if (!"unusable".equals(usefulness.get("status").getAsString())
                    || !usefulness.get("retryable").getAsBoolean()
                    || attempt == 2) {
                entry.addProperty("path", image.getFileName().toString());
                entry.addProperty("selected", true);
                return new Frame(image, view, usefulness, attempts);
            }
            Path rejected =
                    directory.resolve("attempts").resolve(id + "-attempt-" + attempt + ".png");
            Files.createDirectories(rejected.getParent());
            Files.move(image, rejected);
            entry.addProperty("path", "attempts/" + rejected.getFileName());
            entry.addProperty("selected", false);
            context.waitTicks(2);
        }
        throw new IllegalStateException("Unreachable capture attempt state");
    }

    static JsonObject prepare(Minecraft client, float requestedYaw, float requestedPitch) {
        if (client.player == null || client.level == null) {
            throw new IllegalStateException("No connected player for a terrain capture");
        }
        // The official helper renders again at the explicit tick delta below.
        // This preparation is separate from the post-render observation; its
        // camera/raycast cannot prove the target was visible in the image.
        client.gameRenderer.updateCamera(DeltaTracker.ONE);
        return observe(client, requestedYaw, requestedPitch);
    }

    static JsonObject observe(Minecraft client, float requestedYaw, float requestedPitch) {
        if (client.player == null || client.level == null) {
            throw new IllegalStateException("No connected player for a terrain capture");
        }
        var camera = client.gameRenderer.getMainCamera();
        JsonObject view = new JsonObject();
        view.addProperty("policy", "rendered-camera-target-range-v2");
        view.addProperty("yaw", camera.yRot());
        view.addProperty("pitch", camera.xRot());
        view.addProperty("x", camera.position().x);
        view.addProperty("y", camera.position().y);
        view.addProperty("z", camera.position().z);
        view.addProperty("samePlayer", camera.entity() == client.player);
        view.addProperty(
                "poseMatches",
                camera.entity() == client.player
                        && anglesMatch(requestedYaw, requestedPitch, camera.yRot(), camera.xRot()));
        var forward = camera.forwardVector();
        view.addProperty("forwardX", forward.x());
        view.addProperty("forwardY", forward.y());
        view.addProperty("forwardZ", forward.z());
        int renderChunks = client.options.getEffectiveRenderDistance();
        view.addProperty("effectiveRenderDistanceChunks", renderChunks);
        view.addProperty("nominalRenderDistanceBlocks", renderChunks * 16);
        view.addProperty("screenshotTickDelta", 1);
        var extracted = client.gameRenderer.getLevelRenderState().cameraRenderState;
        boolean extractedMatches =
                extracted != null
                        && extracted.initialized
                        && extracted.orientation != null
                        && extracted.pos != null
                        && extracted.pos.distanceToSqr(camera.position()) < .0025
                        && Math.abs(extracted.orientation.dot(camera.rotation())) > .99999;
        view.addProperty("extractedCameraMatches", extractedMatches);
        view.addProperty(
                "renderStatePolicy",
                "Camera state observed after the official screenshot helper returns; asynchronous readback may advance ticks. Image usefulness remains independently assessed.");
        var eyeBlock = camera.blockPosition();
        boolean obstructed =
                client
                        .level
                        .getBlockState(eyeBlock)
                        .getCollisionShape(client.level, eyeBlock)
                        .toAabbs()
                        .stream()
                        .anyMatch(box -> box.move(eyeBlock).contains(camera.position()));
        view.addProperty("eyeInsideCollision", obstructed);
        Vec3 end = camera.position().add(new Vec3(forward).scale(256));
        var hit =
                client.level.clip(
                        new ClipContext(
                                camera.position(),
                                end,
                                ClipContext.Block.VISUAL,
                                ClipContext.Fluid.ANY,
                                client.player));
        view.addProperty("centerRayDistanceLimit", 256);
        view.addProperty("centerRayHit", hit.getType() != HitResult.Type.MISS);
        if (hit.getType() != HitResult.Type.MISS) {
            view.addProperty("targetX", hit.getBlockPos().getX());
            view.addProperty("targetY", hit.getBlockPos().getY());
            view.addProperty("targetZ", hit.getBlockPos().getZ());
            double distance = camera.position().distanceTo(hit.getLocation());
            view.addProperty("targetDistance", distance);
            view.addProperty(
                    "targetWithinNominalRenderDistance",
                    targetWithinNominalRenderDistance(distance, renderChunks));
        }
        view.addProperty(
                "targetPolicy",
                "First client block/fluid ray intersection. A hit beyond nominal render/fog distance is not visible-target evidence; even an in-range hit does not prove the reported anomaly is visible.");
        return view;
    }

    static boolean targetWithinNominalRenderDistance(double distance, int chunks) {
        return Double.isFinite(distance)
                && distance >= 0
                && chunks > 0
                && distance <= chunks * 16.0;
    }

    static boolean anglesMatch(
            double requestedYaw, double requestedPitch, double yaw, double pitch) {
        return Double.isFinite(yaw)
                && Double.isFinite(pitch)
                && Math.abs(Math.IEEEremainder(yaw - requestedYaw, 360)) < .05
                && Math.abs(pitch - requestedPitch) < .05;
    }

    static JsonObject assess(BufferedImage image, JsonObject view) {
        Map<Integer, Integer> colors = new HashMap<>();
        int count = 0, edges = 0, pairs = 0, sky = 0;
        int step = Math.max(1, Math.max(image.getWidth(), image.getHeight()) / 400);
        int minX = image.getWidth() / 10, maxX = image.getWidth() * 9 / 10;
        int minY = image.getHeight() / 10, maxY = image.getHeight() * 9 / 10;
        for (int y = minY; y < maxY; y += step) {
            for (int x = minX; x < maxX; x += step) {
                int rgb = image.getRGB(x, y);
                int r = rgb >> 16 & 255, g = rgb >> 8 & 255, b = rgb & 255;
                colors.merge((r / 16 << 8) | (g / 16 << 4) | b / 16, 1, Integer::sum);
                count++;
                if (b >= 180 && g >= 140 && b >= r + 10 && g >= r) {
                    sky++;
                }
                if (x + step < maxX) {
                    int other = image.getRGB(x + step, y);
                    int difference =
                            Math.max(
                                    Math.abs(r - (other >> 16 & 255)),
                                    Math.max(
                                            Math.abs(g - (other >> 8 & 255)),
                                            Math.abs(b - (other & 255))));
                    if (difference >= 12) {
                        edges++;
                    }
                    pairs++;
                }
            }
        }
        double dominant =
                count == 0
                        ? 0
                        : colors.values().stream().mapToInt(i -> i).max().orElse(0)
                                / (double) count;
        double detail = pairs == 0 ? 0 : edges / (double) pairs;
        boolean matches = view.has("poseMatches") && view.get("poseMatches").getAsBoolean();
        boolean hit = view.has("centerRayHit") && view.get("centerRayHit").getAsBoolean();
        boolean obstructed =
                view.has("eyeInsideCollision") && view.get("eyeInsideCollision").getAsBoolean();
        boolean extractedMatches =
                !view.has("extractedCameraMatches")
                        || view.get("extractedCameraMatches").getAsBoolean();
        boolean targetInRange =
                !view.has("targetWithinNominalRenderDistance")
                        || view.get("targetWithinNominalRenderDistance").getAsBoolean();
        boolean skyFrame = count > 0 && sky / (double) count >= .95 && detail < .005;
        String status, reason;
        if (!matches || !extractedMatches) {
            status = "unusable";
            reason =
                    "The rendered camera or extracted world-camera state does not match the requested player view.";
        } else if (hit && !targetInRange) {
            status = "unusable";
            reason =
                    "The measured target is "
                            + view.get("targetDistance").getAsDouble()
                            + " blocks from the camera, beyond its nominal "
                            + view.get("nominalRenderDistanceBlocks").getAsInt()
                            + "-block render/fog distance. Select a closer camera pose; the requested pose was not changed.";
        } else if (skyFrame && view.get("pitch").getAsDouble() >= 45) {
            status = "unusable";
            reason = "A downward terrain request produced a nearly uniform sky-colored frame.";
        } else if (obstructed || !hit || dominant >= .95 && detail < .005) {
            status = "needs-review";
            reason =
                    obstructed
                            ? "The camera eye is inside solid collision geometry. Select a clear pose before using this as terrain evidence."
                            : !hit
                                    ? "The center ray did not reach a visible block or fluid within 256 blocks. Check whether the target is in frame."
                                    : "The image contains little visible detail. Check whether it explains the selected terrain target.";
        } else {
            status = "usable";
            reason =
                    "The rendered pose matches and the center ray reaches terrain or fluid. Inspect the image to confirm the intended symptom is visible.";
        }
        JsonObject assessment = new JsonObject();
        assessment.addProperty("policy", "capture-usefulness-v2");
        assessment.addProperty("status", status);
        assessment.addProperty(
                "retryable",
                "unusable".equals(status) && (!matches || !extractedMatches || targetInRange));
        assessment.addProperty("explanation", reason);
        assessment.addProperty("dominantColorFraction", dominant);
        assessment.addProperty("detailPairFraction", detail);
        assessment.addProperty("skyColorFraction", count == 0 ? 0 : sky / (double) count);
        assessment.addProperty("sampledPixels", count);
        assessment.addProperty(
                "semanticLimit",
                "A geometric and low-information screen, not automatic recognition of an issue or terrain correctness");
        return assessment;
    }
}
