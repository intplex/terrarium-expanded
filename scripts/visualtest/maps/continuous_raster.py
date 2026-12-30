"""Area-averaged legacy rasters; continental block maps use the tiled reducer."""

from visualtest.maps.raster_pyramid import RasterLevel
from visualtest.previews.bundle.constants import MAX_REGIONAL_SAMPLES


def continuous_levels(
    pixels,
    width,
    height,
    *,
    max_edge=1,
    column_widths=None,
    row_heights=None,
    sampled=False,
):
    """Reduce original premultiplied color sums, keeping native pixels exact."""
    if (
        width < 1
        or height < 1
        or max_edge < 1
        or width * height > MAX_REGIONAL_SAMPLES
        or len(pixels) != width * height * 4
    ):
        raise ValueError("Continuous raster exceeds its bounded native grid")
    columns = list(column_widths) if column_widths is not None else [1] * width
    rows = list(row_heights) if row_heights is not None else [1] * height
    if (
        len(columns) != width
        or len(rows) != height
        or any(type(value) is not int or value < 1 for value in [*columns, *rows])
    ):
        raise ValueError("Continuous footprint axes differ from the native raster")
    yield RasterLevel(width, height, pixels)
    if width <= max_edge and height <= max_edge:
        return
    import numpy as np

    native = (
        np.frombuffer(pixels, dtype=np.uint8)
        .reshape(height, width, 4)
        .astype(np.uint64)
    )
    area = (
        np.asarray(rows, dtype=np.uint64)[:, None]
        * np.asarray(columns, dtype=np.uint64)[None, :]
    )
    sums = np.empty((height, width, 5), dtype=np.uint64)
    sums[..., :3] = native[..., :3] * native[..., 3, None] * area[..., None]
    sums[..., 3] = native[..., 3] * area
    sums[..., 4] = area
    del native, area
    while width > max_edge or height > max_edge:
        padded = np.pad(sums, ((0, height % 2), (0, width % 2), (0, 0)))
        height, width = (height + 1) // 2, (width + 1) // 2
        sums = padded.reshape(height, 2, width, 2, 5).sum(axis=(1, 3), dtype=np.uint64)
        opacity, area = sums[..., 3], sums[..., 4]
        denominator = np.maximum(opacity, 1)
        rgba = np.zeros((height, width, 4), dtype=np.uint8)
        rgba[..., :3] = (
            (sums[..., :3] + denominator[..., None] // 2) // denominator[..., None]
        ).astype(np.uint8)
        rgba[..., 3] = (
            np.where(opacity > 0, 255, 0)
            if sampled
            else ((opacity + area // 2) // area).astype(np.uint8)
        )
        yield RasterLevel(width, height, rgba.tobytes())
