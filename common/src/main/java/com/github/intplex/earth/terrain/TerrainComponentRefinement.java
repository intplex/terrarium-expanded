package com.github.intplex.earth.terrain;

import java.util.Arrays;

/** Bounded high source islands read from one immutable post-legacy terrain plane. */
final class TerrainComponentRefinement {
    static final int MAX_COMPONENT_CELLS = 8;
    static final int MAX_COMPONENT_SPAN = 5;
    static final int MEDIAN_RADIUS = 2;
    // A farthest member still needs its own complete median neighborhood.
    static final int OBSERVATION_RADIUS = MAX_COMPONENT_SPAN - 1 + MEDIAN_RADIUS;
    private static final int MEDIAN_WIDTH = MEDIAN_RADIUS * 2 + 1;
    private static final int MIN_PEAK_RISE = 4;
    private static final int MIN_WET_PEAK_RISE = 2;
    private static final int WET_SUPPORT_CELLS = 16;
    private static final int MIN_MEMBER_RISE = 2;
    private static final int PERIMETER_TOLERANCE = 2;
    private static final int[] SUPPORT_X = {1, -1, 0, 0};
    private static final int[] SUPPORT_Z = {0, 0, 1, -1};

    private TerrainComponentRefinement() {}

    /** Return the current height unless a complete small island supports a shared cap. */
    static int capHeight(
            boolean[] inBounds,
            int[] terrainY,
            boolean[] ocean,
            int stride,
            int centerX,
            int centerZ,
            int currentY,
            int minY,
            int maxYExclusive) {
        return capHeight(
                inBounds,
                terrainY,
                ocean,
                null,
                null,
                stride,
                centerX,
                centerZ,
                currentY,
                minY,
                maxYExclusive);
    }

    /** Positive known-water support permits a smaller isolated source peak. */
    static int capHeight(
            boolean[] inBounds,
            int[] terrainY,
            boolean[] ocean,
            boolean[] waterKnown,
            boolean[] rawWater,
            int stride,
            int centerX,
            int centerZ,
            int currentY,
            int minY,
            int maxYExclusive) {
        boolean validSourceLayout =
                validLayout(inBounds, terrainY, ocean, stride, centerX, centerZ);
        boolean validHeightRange = minY < maxYExclusive && inRange(currentY, minY, maxYExclusive);
        if (!validSourceLayout || !validHeightRange) {
            return currentY;
        }
        int center = centerX * stride + centerZ;
        boolean observedInlandCenter = inBounds[center] && !ocean[center];
        boolean currentHeightMatchesSource = currentY == terrainY[center];
        if (!observedInlandCenter || !currentHeightMatchesSource) {
            return currentY;
        }
        // A single low observation on a slope does not imply an elevated median.
        // Reject these windows before allocating and sorting the 25 heights.
        if (!hasLowerMedian(
                inBounds, terrainY, stride, centerX, centerZ, currentY, minY, maxYExclusive)) {
            return currentY;
        }
        Integer ambient =
                medianHeight(inBounds, terrainY, stride, centerX, centerZ, minY, maxYExclusive);
        boolean elevatedAboveAmbient = ambient != null && (long) currentY > (long) ambient + 1;
        if (!elevatedAboveAmbient) {
            return currentY;
        }
        Component component =
                collect(
                        inBounds,
                        terrainY,
                        ocean,
                        stride,
                        centerX,
                        centerZ,
                        ambient,
                        minY,
                        maxYExclusive);
        if (component == null) {
            return currentY;
        }
        boolean tallPeakPresent = (long) component.maxHeight() - component.capY() >= MIN_PEAK_RISE;
        boolean minimumWetPeakRise =
                (long) component.maxHeight() - component.capY() >= MIN_WET_PEAK_RISE;
        boolean lowerWetPeakPresent =
                minimumWetPeakRise
                        && hasModifiedKnownWetMember(component, terrainY, waterKnown, rawWater);
        boolean membersSeparatedFromPerimeter =
                (long) component.minHeight() - component.capY() >= MIN_MEMBER_RISE;
        if (!tallPeakPresent && !lowerWetPeakPresent) {
            return currentY;
        }
        boolean stablePerimeter = hasStablePerimeter(component, terrainY);
        if (!stablePerimeter) {
            return currentY;
        }
        AmbientSupport ambientSupport =
                inspectMemberMedians(component, inBounds, terrainY, stride, minY, maxYExclusive);
        boolean completeSharedAmbient = ambientSupport != AmbientSupport.NONE;
        boolean strictComponent = membersSeparatedFromPerimeter && completeSharedAmbient;
        boolean membersAbovePerimeter = (long) component.minHeight() - component.capY() >= 1;
        boolean exactAmbientShoulderComponent =
                membersAbovePerimeter && ambientSupport == AmbientSupport.EXACTLY_BELOW_CAP;
        boolean certifiedMembership = strictComponent || exactAmbientShoulderComponent;
        boolean queryAboveProtectedShoulder = (long) currentY - component.capY() >= MIN_MEMBER_RISE;
        if (!certifiedMembership || !queryAboveProtectedShoulder) {
            return currentY;
        }
        if (!tallPeakPresent) {
            boolean canonicalAmbient =
                    ambientSupport == AmbientSupport.EXACTLY_BELOW_CAP
                            || ambientSupport == AmbientSupport.EXACTLY_AT_CAP;
            if (!canonicalAmbient) {
                return currentY;
            }
            int waterHead =
                    ambientSupport == AmbientSupport.EXACTLY_BELOW_CAP
                            ? component.capY() - 1
                            : component.capY();
            boolean connectedWetSupport =
                    hasConnectedWetSupport(
                            component,
                            inBounds,
                            terrainY,
                            ocean,
                            waterKnown,
                            rawWater,
                            stride,
                            waterHead);
            if (!connectedWetSupport) {
                return currentY;
            }
        }
        return component.capY();
    }

    private static boolean hasModifiedKnownWetMember(
            Component component, int[] terrainY, boolean[] known, boolean[] water) {
        boolean waterPlanesPresent = known != null && water != null;
        if (!waterPlanesPresent) {
            return false;
        }
        boolean waterPlaneSizesMatch =
                known.length == terrainY.length && water.length == terrainY.length;
        if (!waterPlaneSizesMatch) {
            return false;
        }
        for (int i = 0; i < component.memberCount(); i++) {
            int member = component.members()[i];
            boolean modifiedMember = (long) terrainY[member] - component.capY() >= MIN_MEMBER_RISE;
            boolean knownWetMember = known[member] && water[member];
            if (modifiedMember && knownWetMember) {
                return true;
            }
        }
        return false;
    }

    private static boolean hasConnectedWetSupport(
            Component component,
            boolean[] inBounds,
            int[] terrainY,
            boolean[] ocean,
            boolean[] known,
            boolean[] water,
            int stride,
            int head) {
        int minMemberX = Integer.MAX_VALUE, minMemberZ = Integer.MAX_VALUE;
        int maxMemberX = Integer.MIN_VALUE, maxMemberZ = Integer.MIN_VALUE;
        for (int i = 0; i < component.memberCount(); i++) {
            int member = component.members()[i];
            minMemberX = Math.min(minMemberX, member / stride);
            maxMemberX = Math.max(maxMemberX, member / stride);
            minMemberZ = Math.min(minMemberZ, member % stride);
            maxMemberZ = Math.max(maxMemberZ, member % stride);
        }
        // This intersection is visible from every member's existing source
        // window. It is canonical even when different chunks query the island.
        int minX = maxMemberX - OBSERVATION_RADIUS;
        int maxX = minMemberX + OBSERVATION_RADIUS;
        int minZ = maxMemberZ - OBSERVATION_RADIUS;
        int maxZ = minMemberZ + OBSERVATION_RADIUS;
        int rows = terrainY.length / stride;
        boolean completeFirstCorner = withinGrid(minX, minZ, rows, stride);
        boolean completeLastCorner = withinGrid(maxX, maxZ, rows, stride);
        if (!completeFirstCorner || !completeLastCorner) {
            return false;
        }
        int[] queue = new int[WET_SUPPORT_CELLS];
        for (int i = 0; i < component.memberCount(); i++) {
            int member = component.members()[i];
            int x = member / stride, z = member % stride;
            for (int direction = 0; direction < SUPPORT_X.length; direction++) {
                int seed = (x + SUPPORT_X[direction]) * stride + z + SUPPORT_Z[direction];
                if (!isKnownWetAtHead(seed, inBounds, terrainY, ocean, known, water, head)) {
                    continue;
                }
                queue[0] = seed;
                int count = 1;
                for (int cursor = 0; cursor < count; cursor++) {
                    int currentX = queue[cursor] / stride, currentZ = queue[cursor] % stride;
                    for (int nextDirection = 0; nextDirection < SUPPORT_X.length; nextDirection++) {
                        int nextX = currentX + SUPPORT_X[nextDirection];
                        int nextZ = currentZ + SUPPORT_Z[nextDirection];
                        boolean withinSharedX = nextX >= minX && nextX <= maxX;
                        boolean withinSharedZ = nextZ >= minZ && nextZ <= maxZ;
                        if (!withinSharedX || !withinSharedZ) {
                            continue;
                        }
                        int next = nextX * stride + nextZ;
                        boolean observedWetSupport =
                                isKnownWetAtHead(
                                        next, inBounds, terrainY, ocean, known, water, head);
                        if (observedWetSupport && !contains(queue, count, next)) {
                            queue[count++] = next;
                            if (count == WET_SUPPORT_CELLS) {
                                return true;
                            }
                        }
                    }
                }
            }
        }
        return false;
    }

    private static boolean isKnownWetAtHead(
            int index,
            boolean[] inBounds,
            int[] terrainY,
            boolean[] ocean,
            boolean[] known,
            boolean[] water,
            int head) {
        boolean positivelyObserved = inBounds[index] && known[index] && water[index];
        boolean inlandAtAmbient = !ocean[index] && terrainY[index] == head;
        return positivelyObserved && inlandAtAmbient;
    }

    private static Component collect(
            boolean[] inBounds,
            int[] terrainY,
            boolean[] ocean,
            int stride,
            int centerX,
            int centerZ,
            int ambient,
            int minY,
            int maxYExclusive) {
        int[] members = new int[MAX_COMPONENT_CELLS];
        int[] perimeter = new int[MAX_COMPONENT_CELLS * 8];
        members[0] = centerX * stride + centerZ;
        int memberCount = 1;
        int perimeterCount = 0;
        int minX = centerX, maxX = centerX;
        int minZ = centerZ, maxZ = centerZ;
        int minHeight = terrainY[members[0]], maxHeight = minHeight;
        int capY = Integer.MIN_VALUE;
        int rows = terrainY.length / stride;
        for (int cursor = 0; cursor < memberCount; cursor++) {
            int x = members[cursor] / stride;
            int z = members[cursor] % stride;
            for (int dx = -1; dx <= 1; dx++) {
                for (int dz = -1; dz <= 1; dz++) {
                    if (dx == 0 && dz == 0) {
                        continue;
                    }
                    int nx = x + dx, nz = z + dz;
                    if (!withinGrid(nx, nz, rows, stride)) {
                        return null;
                    }
                    int next = nx * stride + nz;
                    boolean observedInlandCell = inBounds[next] && !ocean[next];
                    boolean heightInRange = inRange(terrainY[next], minY, maxYExclusive);
                    if (!observedInlandCell || !heightInRange) {
                        return null;
                    }
                    boolean elevatedMember = (long) terrainY[next] > (long) ambient + 1;
                    if (elevatedMember) {
                        if (contains(members, memberCount, next)) {
                            continue;
                        }
                        if (memberCount == MAX_COMPONENT_CELLS) {
                            return null;
                        }
                        minX = Math.min(minX, nx);
                        maxX = Math.max(maxX, nx);
                        minZ = Math.min(minZ, nz);
                        maxZ = Math.max(maxZ, nz);
                        boolean boundedWidth = maxX - minX + 1 <= MAX_COMPONENT_SPAN;
                        boolean boundedDepth = maxZ - minZ + 1 <= MAX_COMPONENT_SPAN;
                        if (!boundedWidth || !boundedDepth) {
                            return null;
                        }
                        members[memberCount++] = next;
                        minHeight = Math.min(minHeight, terrainY[next]);
                        maxHeight = Math.max(maxHeight, terrainY[next]);
                    } else if (!contains(perimeter, perimeterCount, next)) {
                        perimeter[perimeterCount++] = next;
                        capY = Math.max(capY, terrainY[next]);
                    }
                }
            }
        }
        if (perimeterCount == 0) {
            return null;
        }
        return new Component(
                members, memberCount, perimeter, perimeterCount, minHeight, maxHeight, capY);
    }

    private static boolean hasStablePerimeter(Component component, int[] terrainY) {
        int supported = 0;
        for (int i = 0; i < component.perimeterCount(); i++) {
            int height = terrainY[component.perimeter()[i]];
            boolean nearObservedCap = (long) component.capY() - height <= PERIMETER_TOLERANCE;
            if (nearObservedCap) {
                supported++;
            }
        }
        return supported * 4 >= component.perimeterCount() * 3;
    }

    private static AmbientSupport inspectMemberMedians(
            Component component,
            boolean[] inBounds,
            int[] terrainY,
            int stride,
            int minY,
            int maxYExclusive) {
        boolean everyMedianExactlyBelowCap = true;
        boolean everyMedianExactlyAtCap = true;
        for (int i = 0; i < component.memberCount(); i++) {
            int member = component.members()[i];
            Integer median =
                    medianHeight(
                            inBounds,
                            terrainY,
                            stride,
                            member / stride,
                            member % stride,
                            minY,
                            maxYExclusive);
            if (median == null) {
                return AmbientSupport.NONE;
            }
            boolean atLeastLowerAmbientBound = (long) median >= (long) component.capY() - 1;
            boolean atMostObservedCap = median <= component.capY();
            if (!atLeastLowerAmbientBound || !atMostObservedCap) {
                return AmbientSupport.NONE;
            }
            everyMedianExactlyBelowCap &= (long) median == (long) component.capY() - 1;
            everyMedianExactlyAtCap &= median == component.capY();
        }
        // Every boundary is at most cap.
        // Medians in [cap-1, cap] select the same whole component when all
        // members are at least cap+2. Exact cap-1 medians also certify cap+1
        // shoulders, which participate in the plan but retain their height.
        if (everyMedianExactlyBelowCap) {
            return AmbientSupport.EXACTLY_BELOW_CAP;
        }
        return everyMedianExactlyAtCap
                ? AmbientSupport.EXACTLY_AT_CAP
                : AmbientSupport.WITHIN_CAP_RANGE;
    }

    private static boolean hasLowerMedian(
            boolean[] inBounds,
            int[] terrainY,
            int stride,
            int x,
            int z,
            int currentY,
            int minY,
            int maxYExclusive) {
        if (!completeMedianWindow(x, z, terrainY.length / stride, stride)) {
            return false;
        }
        int tooHigh = 0;
        for (int dx = -MEDIAN_RADIUS; dx <= MEDIAN_RADIUS; dx++) {
            for (int dz = -MEDIAN_RADIUS; dz <= MEDIAN_RADIUS; dz++) {
                int index = (x + dx) * stride + z + dz;
                if (!inBounds[index] || !inRange(terrainY[index], minY, maxYExclusive)) {
                    return false;
                }
                // The center must rise at least two blocks above the median.
                // Once a majority is too high, no remaining value can allow it.
                if ((long) currentY - terrainY[index] < MIN_MEMBER_RISE) {
                    tooHigh++;
                    if (tooHigh > MEDIAN_WIDTH * MEDIAN_WIDTH / 2) {
                        return false;
                    }
                }
            }
        }
        return true;
    }

    private static Integer medianHeight(
            boolean[] inBounds,
            int[] terrainY,
            int stride,
            int x,
            int z,
            int minY,
            int maxYExclusive) {
        if (!completeMedianWindow(x, z, terrainY.length / stride, stride)) {
            return null;
        }
        int[] observations = new int[MEDIAN_WIDTH * MEDIAN_WIDTH];
        int count = 0;
        for (int dx = -MEDIAN_RADIUS; dx <= MEDIAN_RADIUS; dx++) {
            for (int dz = -MEDIAN_RADIUS; dz <= MEDIAN_RADIUS; dz++) {
                int index = (x + dx) * stride + z + dz;
                if (!inBounds[index] || !inRange(terrainY[index], minY, maxYExclusive)) {
                    return null;
                }
                observations[count++] = terrainY[index];
            }
        }
        Arrays.sort(observations);
        return observations[observations.length / 2];
    }

    private static boolean completeMedianWindow(int x, int z, int rows, int stride) {
        boolean completeX = x >= MEDIAN_RADIUS && x < rows - MEDIAN_RADIUS;
        boolean completeZ = z >= MEDIAN_RADIUS && z < stride - MEDIAN_RADIUS;
        return completeX && completeZ;
    }

    private static boolean validLayout(
            boolean[] inBounds, int[] terrainY, boolean[] ocean, int stride, int x, int z) {
        boolean missingSource = inBounds == null || terrainY == null || ocean == null;
        if (missingSource || stride <= 0) {
            return false;
        }
        boolean matchingSizes =
                inBounds.length == terrainY.length && ocean.length == terrainY.length;
        boolean completeRows = terrainY.length % stride == 0;
        return matchingSizes && completeRows && withinGrid(x, z, terrainY.length / stride, stride);
    }

    private static boolean withinGrid(int x, int z, int rows, int stride) {
        boolean validX = x >= 0 && x < rows;
        boolean validZ = z >= 0 && z < stride;
        return validX && validZ;
    }

    private static boolean inRange(int height, int minY, int maxYExclusive) {
        return height >= minY && height < maxYExclusive;
    }

    private static boolean contains(int[] cells, int count, int target) {
        for (int i = 0; i < count; i++) {
            if (cells[i] == target) {
                return true;
            }
        }
        return false;
    }

    private record Component(
            int[] members,
            int memberCount,
            int[] perimeter,
            int perimeterCount,
            int minHeight,
            int maxHeight,
            int capY) {}

    private enum AmbientSupport {
        NONE,
        WITHIN_CAP_RANGE,
        EXACTLY_AT_CAP,
        EXACTLY_BELOW_CAP
    }
}
