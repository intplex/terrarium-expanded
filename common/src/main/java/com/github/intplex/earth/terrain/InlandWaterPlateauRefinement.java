package com.github.intplex.earth.terrain;

import java.util.Arrays;
import java.util.Objects;

/** Bounded source-head topology corrections, independent of actual carved blocks. */
final class InlandWaterPlateauRefinement {
    static final int MAX_SUPPRESSION_CELLS = 8;
    static final int MAX_INFILL_CELLS = 4;
    static final int MAX_PLATEAU_SPAN = 5;
    static final int SUPPORT_RADIUS = 3;
    static final int PERCHED_OBSERVATION_RADIUS = 6;
    private static final int PERCHED_SUPPORT_CELLS = 16;
    private static final int MIN_LOWER_WET_CONTACTS = 2;
    private static final int[] DX = {1, -1, 0, 0};
    private static final int[] DZ = {0, 0, 1, -1};

    private InlandWaterPlateauRefinement() {}

    static InlandWaterRefinement.Result refine(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] acceptedY,
            boolean[] acceptedOcean,
            boolean[] rawWater,
            int stride,
            int centerX,
            int centerZ,
            InlandWaterRefinement.Column current,
            boolean suppression,
            boolean infill,
            int minY,
            int maxYExclusive) {
        return refine(
                inBounds,
                available,
                knownPixel,
                acceptedY,
                acceptedOcean,
                rawWater,
                null,
                stride,
                centerX,
                centerZ,
                current,
                suppression,
                infill,
                minY,
                maxYExclusive);
    }

    static InlandWaterRefinement.Result refine(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] acceptedY,
            boolean[] acceptedOcean,
            boolean[] rawWater,
            int[] initialSolidTopY,
            int stride,
            int centerX,
            int centerZ,
            InlandWaterRefinement.Column current,
            boolean suppression,
            boolean infill,
            int minY,
            int maxYExclusive) {
        Objects.requireNonNull(current, "current");
        InlandWaterRefinement.Result unchanged =
                new InlandWaterRefinement.Result(current, InlandWaterRefinement.Change.NONE);
        boolean refinementEnabled = suppression || infill;
        boolean riverColumn = current.kind() == WaterBodyKind.RIVER;
        if (!refinementEnabled || !riverColumn) {
            return unchanged;
        }
        boolean sourceLayoutValid =
                validLayout(
                        inBounds,
                        available,
                        knownPixel,
                        acceptedY,
                        acceptedOcean,
                        rawWater,
                        stride,
                        centerX,
                        centerZ);
        if (!sourceLayoutValid) {
            return unchanged;
        }
        boolean heightRangeValid = minY < maxYExclusive;
        boolean columnHeightsInRange =
                inRange(current.terrainY(), minY, maxYExclusive)
                        && inRange(current.solidTopY(), minY, maxYExclusive);
        boolean bedBelowSurface = current.solidTopY() < current.surfaceY();
        if (!heightRangeValid || !columnHeightsInRange || !bedBelowSurface) {
            return unchanged;
        }
        int center = centerX * stride + centerZ;
        int head = acceptedY[center];
        boolean observedCenter = inBounds[center] && available[center] && knownPixel[center];
        boolean inlandWaterAtCenter = !acceptedOcean[center] && rawWater[center];
        boolean originalHeadUnchanged = current.terrainY() == head && current.surfaceY() == head;
        if (!observedCenter || !inlandWaterAtCenter || !originalHeadUnchanged) {
            return unchanged;
        }

        boolean lowerHeadWithinWaterRange = (long) head - 1 > minY;
        boolean canLowerHead = suppression && lowerHeadWithinWaterRange;
        boolean shouldLowerPlateau =
                canLowerHead
                        && plan(
                                inBounds,
                                available,
                                knownPixel,
                                acceptedY,
                                acceptedOcean,
                                rawWater,
                                stride,
                                center,
                                head,
                                head - 1,
                                MAX_SUPPRESSION_CELLS,
                                false,
                                minY,
                                maxYExclusive);
        if (shouldLowerPlateau) {
            int lowerHead = head - 1;
            InlandWaterRefinement.Column refinedColumn =
                    InlandWaterRefinement.lowerWaterPreservingBed(current, lowerHead, minY);
            InlandWaterRefinement.Change change =
                    refinedColumn.water()
                            ? InlandWaterRefinement.Change.PERCHED_WATER_LOWERED
                            : InlandWaterRefinement.Change.PERCHED_WATER_SUPPRESSED;
            return new InlandWaterRefinement.Result(refinedColumn, change);
        }
        boolean initialBedPlaneAvailable =
                initialSolidTopY != null && initialSolidTopY.length == acceptedY.length;
        if (suppression && initialBedPlaneAvailable) {
            int lowerBodyHead =
                    perchedLowerBodyHead(
                            inBounds,
                            available,
                            knownPixel,
                            acceptedY,
                            acceptedOcean,
                            rawWater,
                            initialSolidTopY,
                            stride,
                            center,
                            current,
                            infill,
                            minY,
                            maxYExclusive);
            if (lowerBodyHead > minY) {
                return new InlandWaterRefinement.Result(
                        new InlandWaterRefinement.Column(
                                WaterBodyKind.NONE, current.terrainY(), minY, current.solidTopY()),
                        InlandWaterRefinement.Change.PERCHED_WATER_SUPPRESSED);
            }
        }
        boolean roomForHigherWater = (long) head + 1 < maxYExclusive;
        boolean canRaiseHead = infill && roomForHigherWater;
        boolean shouldRaisePlateau =
                canRaiseHead
                        && plan(
                                inBounds,
                                available,
                                knownPixel,
                                acceptedY,
                                acceptedOcean,
                                rawWater,
                                stride,
                                center,
                                head,
                                head + 1,
                                MAX_INFILL_CELLS,
                                true,
                                minY,
                                maxYExclusive);
        if (shouldRaisePlateau) {
            return new InlandWaterRefinement.Result(
                    new InlandWaterRefinement.Column(
                            WaterBodyKind.RIVER, current.terrainY(), head + 1, current.solidTopY()),
                    InlandWaterRefinement.Change.ENCLOSED_WATER_RAISED);
        }
        return unchanged;
    }

    /** Find the highest observed lower body that can remove only a perched band. */
    private static int perchedLowerBodyHead(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] y,
            boolean[] ocean,
            boolean[] water,
            int[] initialBeds,
            int stride,
            int center,
            InlandWaterRefinement.Column current,
            boolean infill,
            int minY,
            int maxYExclusive) {
        if (current.solidTopY() != initialBeds[center]) {
            return minY;
        }
        int rows = y.length / stride;
        int centerX = center / stride, centerZ = center % stride;
        int[] targets = null;
        int targetCount = 0;
        for (int dx = -MAX_PLATEAU_SPAN; dx <= MAX_PLATEAU_SPAN; dx++) {
            for (int dz = -MAX_PLATEAU_SPAN; dz <= MAX_PLATEAU_SPAN; dz++) {
                int x = centerX + dx, z = centerZ + dz;
                if (!isWithinGrid(x, z, rows, stride)) {
                    continue;
                }
                int next = x * stride + z;
                boolean positivelyObserved = inBounds[next] && available[next] && knownPixel[next];
                boolean inlandWater = !ocean[next] && water[next];
                boolean observedWet = positivelyObserved && inlandWater;
                int target = y[next];
                boolean lowerHeadInRange =
                        target > minY
                                && target < current.surfaceY()
                                && inRange(target, minY, maxYExclusive);
                boolean fitsWithoutChangingBed = target <= current.solidTopY();
                if (!observedWet || !lowerHeadInRange || !fitsWithoutChangingBed) {
                    continue;
                }
                if (targets == null) {
                    int width = MAX_PLATEAU_SPAN * 2 + 1;
                    targets = new int[width * width];
                }
                if (!contains(targets, targetCount, target)) {
                    targets[targetCount++] = target;
                }
            }
        }
        if (targets == null) {
            return minY;
        }
        Arrays.sort(targets, 0, targetCount);
        for (int i = targetCount - 1; i >= 0; i--) {
            int target = targets[i];
            boolean supported =
                    perchedComponentSupported(
                            inBounds,
                            available,
                            knownPixel,
                            y,
                            ocean,
                            water,
                            initialBeds,
                            stride,
                            center,
                            target,
                            infill,
                            minY,
                            maxYExclusive);
            if (supported) {
                return target;
            }
        }
        return minY;
    }

    private static boolean perchedComponentSupported(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] y,
            boolean[] ocean,
            boolean[] water,
            int[] initialBeds,
            int stride,
            int center,
            int target,
            boolean infill,
            int minY,
            int maxYExclusive) {
        int rows = y.length / stride;
        int[] members = new int[MAX_SUPPRESSION_CELLS];
        int[] lowerWetContacts = new int[MAX_SUPPRESSION_CELLS * 4];
        int[] exactContacts = new int[MAX_SUPPRESSION_CELLS * 4];
        members[0] = center;
        int memberCount = 1, lowerWetCount = 0, exactCount = 0;
        int minX = center / stride, maxX = minX;
        int minZ = center % stride, maxZ = minZ;
        for (int cursor = 0; cursor < memberCount; cursor++) {
            int member = members[cursor];
            boolean originalPerchedBed =
                    inRange(initialBeds[member], minY, maxYExclusive)
                            && initialBeds[member] >= target
                            && initialBeds[member] < y[member];
            if (!originalPerchedBed) {
                return false;
            }
            int x = member / stride, z = member % stride;
            for (int direction = 0; direction < DX.length; direction++) {
                int nx = x + DX[direction], nz = z + DZ[direction];
                if (!isWithinGrid(nx, nz, rows, stride)) {
                    return false;
                }
                int next = nx * stride + nz;
                boolean observedInlandColumn = inBounds[next] && available[next] && !ocean[next];
                boolean heightInRange = inRange(y[next], minY, maxYExclusive);
                if (!observedInlandColumn || !heightInRange) {
                    return false;
                }
                if (!water[next]) {
                    boolean unknownLowOutlet = !knownPixel[next] && y[next] < target;
                    if (unknownLowOutlet) {
                        return false;
                    }
                    boolean upperInfillFeeder =
                            infill
                                    && couldInfillUpperHead(
                                            inBounds,
                                            available,
                                            knownPixel,
                                            y,
                                            ocean,
                                            water,
                                            initialBeds,
                                            stride,
                                            next,
                                            target,
                                            minY,
                                            maxYExclusive);
                    if (upperInfillFeeder) {
                        return false;
                    }
                    // A known lower dry/seasonal outlet can drain the band but
                    // cannot feed it. Unknown pixels require a modeled bank.
                    continue;
                }
                if (!knownPixel[next]) {
                    return false;
                }
                if (y[next] > target) {
                    if (contains(members, memberCount, next)) {
                        continue;
                    }
                    if (memberCount == MAX_SUPPRESSION_CELLS) {
                        return false;
                    }
                    minX = Math.min(minX, nx);
                    maxX = Math.max(maxX, nx);
                    minZ = Math.min(minZ, nz);
                    maxZ = Math.max(maxZ, nz);
                    boolean boundedWidth = maxX - minX + 1 <= MAX_PLATEAU_SPAN;
                    boolean boundedDepth = maxZ - minZ + 1 <= MAX_PLATEAU_SPAN;
                    if (!boundedWidth || !boundedDepth) {
                        return false;
                    }
                    members[memberCount++] = next;
                } else {
                    if (!contains(lowerWetContacts, lowerWetCount, next)) {
                        lowerWetContacts[lowerWetCount++] = next;
                    }
                    if (y[next] == target && !contains(exactContacts, exactCount, next)) {
                        exactContacts[exactCount++] = next;
                    }
                }
            }
        }
        if (lowerWetCount < MIN_LOWER_WET_CONTACTS || exactCount == 0) {
            return false;
        }
        // This shared window is within radius six of every component member.
        int windowMinX = maxX - PERCHED_OBSERVATION_RADIUS;
        int windowMaxX = minX + PERCHED_OBSERVATION_RADIUS;
        int windowMinZ = maxZ - PERCHED_OBSERVATION_RADIUS;
        int windowMaxZ = minZ + PERCHED_OBSERVATION_RADIUS;
        boolean completeWindow =
                isWithinGrid(windowMinX, windowMinZ, rows, stride)
                        && isWithinGrid(windowMaxX, windowMaxZ, rows, stride);
        if (!completeWindow) {
            return false;
        }
        for (int i = 0; i < exactCount; i++) {
            boolean supported =
                    hasPerchedLowerBodySupport(
                            inBounds,
                            available,
                            knownPixel,
                            y,
                            ocean,
                            water,
                            stride,
                            exactContacts[i],
                            target,
                            windowMinX,
                            windowMinZ,
                            windowMaxX,
                            windowMaxZ);
            if (supported) {
                return true;
            }
        }
        return false;
    }

    /** The existing eight-neighbor infill must not leave an inferred upper feeder. */
    private static boolean couldInfillUpperHead(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] y,
            boolean[] ocean,
            boolean[] water,
            int[] initialBeds,
            int stride,
            int center,
            int lowerBodyHead,
            int minY,
            int maxYExclusive) {
        int rows = y.length / stride;
        int x = center / stride, z = center % stride;
        int commonHead = minY;
        boolean firstNeighbor = true;
        for (int dx = -1; dx <= 1; dx++) {
            for (int dz = -1; dz <= 1; dz++) {
                int nx = x + dx, nz = z + dz;
                if (!isWithinGrid(nx, nz, rows, stride)) {
                    return false;
                }
                int next = nx * stride + nz;
                boolean positivelyObserved = inBounds[next] && available[next] && knownPixel[next];
                boolean inlandHeightInRange = !ocean[next] && inRange(y[next], minY, maxYExclusive);
                if (!positivelyObserved || !inlandHeightInRange) {
                    return false;
                }
                if (dx == 0 && dz == 0) {
                    continue;
                }
                if (!water[next]) {
                    return false;
                }
                if (firstNeighbor) {
                    commonHead = y[next];
                    firstNeighbor = false;
                } else if (y[next] != commonHead) {
                    return false;
                }
            }
        }
        boolean higherWaterHead = commonHead > lowerBodyHead && commonHead > minY;
        boolean centerBelowHead = y[center] <= commonHead;
        boolean roomAboveOriginalBed =
                inRange(initialBeds[center], minY, maxYExclusive)
                        && initialBeds[center] < commonHead;
        return higherWaterHead && centerBelowHead && roomAboveOriginalBed;
    }

    private static boolean hasPerchedLowerBodySupport(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] y,
            boolean[] ocean,
            boolean[] water,
            int stride,
            int seed,
            int target,
            int minX,
            int minZ,
            int maxX,
            int maxZ) {
        int[] queue = new int[PERCHED_SUPPORT_CELLS];
        queue[0] = seed;
        int count = 1;
        for (int cursor = 0; cursor < count; cursor++) {
            int x = queue[cursor] / stride, z = queue[cursor] % stride;
            for (int direction = 0; direction < DX.length; direction++) {
                int nx = x + DX[direction], nz = z + DZ[direction];
                boolean withinWindow = nx >= minX && nx <= maxX && nz >= minZ && nz <= maxZ;
                if (!withinWindow) {
                    continue;
                }
                int next = nx * stride + nz;
                boolean positivelyObserved = inBounds[next] && available[next] && knownPixel[next];
                boolean inlandWaterAtTarget = !ocean[next] && water[next] && y[next] == target;
                boolean newSupportCell =
                        positivelyObserved && inlandWaterAtTarget && !contains(queue, count, next);
                if (newSupportCell) {
                    queue[count++] = next;
                    if (count == PERCHED_SUPPORT_CELLS) {
                        return true;
                    }
                }
            }
        }
        return false;
    }

    /** Every decision reads the same input plane; the whole plateau must fit its bounds. */
    private static boolean plan(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] y,
            boolean[] ocean,
            boolean[] water,
            int stride,
            int center,
            int head,
            int target,
            int maxCells,
            boolean raising,
            int minY,
            int maxYExclusive) {
        int rows = y.length / stride;
        int[] cells = new int[maxCells];
        int[] contacts = new int[maxCells * 4];
        cells[0] = center;
        int count = 1;
        int contactCount = 0;
        int minX = center / stride;
        int maxX = minX;
        int minZ = center % stride;
        int maxZ = minZ;
        for (int cursor = 0; cursor < count; cursor++) {
            int x = cells[cursor] / stride;
            int z = cells[cursor] % stride;
            for (int direction = 0; direction < DX.length; direction++) {
                int nx = x + DX[direction];
                int nz = z + DZ[direction];
                if (!isWithinGrid(nx, nz, rows, stride)) {
                    return false;
                }
                int next = nx * stride + nz;
                boolean availableInlandColumn = inBounds[next] && available[next] && !ocean[next];
                boolean heightInRange = inRange(y[next], minY, maxYExclusive);
                if (!availableInlandColumn || !heightInRange) {
                    return false;
                }
                if (!water[next]) {
                    // A modeled solid bank can contain water even when its GSW
                    // pixel is unknown. No unknown pixel is inferred to be wet.
                    if (y[next] < target) {
                        return false;
                    }
                    continue;
                }
                if (!knownPixel[next]) {
                    return false;
                }
                if (y[next] == head) {
                    if (!contains(cells, count, next)) {
                        if (count == maxCells) {
                            return false;
                        }
                        minX = Math.min(minX, nx);
                        maxX = Math.max(maxX, nx);
                        minZ = Math.min(minZ, nz);
                        maxZ = Math.max(maxZ, nz);
                        int plateauWidth = maxX - minX + 1;
                        int plateauDepth = maxZ - minZ + 1;
                        boolean withinAllowedSpan =
                                plateauWidth <= MAX_PLATEAU_SPAN
                                        && plateauDepth <= MAX_PLATEAU_SPAN;
                        if (!withinAllowedSpan) {
                            return false;
                        }
                        cells[count++] = next;
                    }
                } else if (y[next] == target) {
                    if (!contains(contacts, contactCount, next)) {
                        contacts[contactCount++] = next;
                    }
                } else {
                    // Preserve a continuing gradient, a higher feeder or any
                    // outlet at a different head, rather than flattening it.
                    return false;
                }
            }
        }
        int supportNeeded = raising ? 16 : Math.max(8, count * 2);
        for (int i = 0; i < contactCount; i++) {
            if (hasSupport(
                    inBounds,
                    available,
                    knownPixel,
                    y,
                    ocean,
                    water,
                    stride,
                    contacts[i],
                    target,
                    supportNeeded)) {
                return true;
            }
        }
        return false;
    }

    /** A positive connected support certificate; unobserved cells never add area. */
    private static boolean hasSupport(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] y,
            boolean[] ocean,
            boolean[] water,
            int stride,
            int seed,
            int target,
            int needed) {
        int rows = y.length / stride;
        int seedX = seed / stride;
        int seedZ = seed % stride;
        int[] queue = new int[needed];
        queue[0] = seed;
        int count = 1;
        for (int cursor = 0; cursor < count; cursor++) {
            int x = queue[cursor] / stride;
            int z = queue[cursor] % stride;
            for (int direction = 0; direction < DX.length; direction++) {
                int nx = x + DX[direction];
                int nz = z + DZ[direction];
                if (!isWithinGrid(nx, nz, rows, stride)) {
                    continue;
                }
                int distanceFromSeed = Math.abs(nx - seedX) + Math.abs(nz - seedZ);
                if (distanceFromSeed > SUPPORT_RADIUS) {
                    continue;
                }
                int next = nx * stride + nz;
                boolean observedCell = inBounds[next] && available[next] && knownPixel[next];
                if (!observedCell) {
                    continue;
                }
                boolean inlandWaterAtTarget = !ocean[next] && water[next] && y[next] == target;
                boolean unvisitedSupportCell = inlandWaterAtTarget && !contains(queue, count, next);
                if (unvisitedSupportCell) {
                    queue[count++] = next;
                    if (count == needed) {
                        return true;
                    }
                }
            }
        }
        return false;
    }

    private static boolean contains(int[] array, int size, int value) {
        for (int i = 0; i < size; i++) {
            if (array[i] == value) {
                return true;
            }
        }
        return false;
    }

    private static boolean validLayout(
            boolean[] inBounds,
            boolean[] available,
            boolean[] knownPixel,
            int[] y,
            boolean[] ocean,
            boolean[] water,
            int stride,
            int x,
            int z) {
        boolean terrainArraysPresent = inBounds != null && available != null && y != null;
        boolean waterArraysPresent = knownPixel != null && ocean != null && water != null;
        if (!terrainArraysPresent || !waterArraysPresent || stride <= 0) {
            return false;
        }
        boolean completeRows = y.length % stride == 0;
        if (!completeRows) {
            return false;
        }
        int size = y.length;
        boolean terrainArraySizesMatch = inBounds.length == size && available.length == size;
        boolean waterArraySizesMatch =
                knownPixel.length == size && ocean.length == size && water.length == size;
        boolean centerWithinGrid = isWithinGrid(x, z, size / stride, stride);
        return terrainArraySizesMatch && waterArraySizesMatch && centerWithinGrid;
    }

    private static boolean isWithinGrid(int x, int z, int rows, int stride) {
        boolean validX = x >= 0 && x < rows;
        boolean validZ = z >= 0 && z < stride;
        return validX && validZ;
    }

    private static boolean inRange(int y, int minY, int maxYExclusive) {
        return y >= minY && y < maxYExclusive;
    }
}
