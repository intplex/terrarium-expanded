"""Array color arithmetic matching the retained scalar palettes exactly."""

import numpy as np


def numbers(values):
    """Represent optional numeric samples as float64 with NaN for missing values."""
    return np.asarray(values, dtype=np.float64)


def color_ramp(values, stops, key):
    """Interpolate RGB with the scalar operation order and half-up rounding."""
    if not stops:
        raise ValueError("Relief color ramp requires at least one stop")
    values = numbers(values)
    colors = [
        np.asarray(
            tuple(bytes.fromhex(stop["color"].removeprefix("#"))), dtype=np.float64
        )
        for stop in stops
    ]
    result = np.zeros((*values.shape, 3), dtype=np.uint8)
    result[values <= stops[0][key]] = colors[0]
    for index, (left, right) in enumerate(zip(stops, stops[1:])):
        selected = (values > left[key]) & (values <= right[key])
        fraction = (values[selected] - left[key]) / (right[key] - left[key])
        # np.interp changes the scalar divide/multiply order near rounding ties.
        rgb = colors[index] + (colors[index + 1] - colors[index]) * fraction[..., None]
        result[selected] = np.floor(rgb + 0.5).astype(np.uint8)
    result[values > stops[-1][key]] = colors[-1]
    return result


def grayscale(values, minimum, maximum):
    """Map the exclusive build range to the legacy half-up grayscale palette."""
    if type(minimum) is not int or type(maximum) is not int or minimum >= maximum:
        raise ValueError("Relief build range requires integer minY < maxYExclusive")
    values = numbers(values)
    span = maximum - minimum - 1
    fractions = (values - minimum) / span if span else np.zeros_like(values)
    gray = np.floor(np.clip(np.nan_to_num(fractions), 0, 1) * 255 + 0.5).astype(
        np.uint8
    )
    return np.repeat(gray[..., None], 3, axis=-1)


def rgba_bytes(rgb, valid):
    """Keep unobserved pixels fully zero, including their hidden RGB channels."""
    rgba = np.zeros((*valid.shape, 4), dtype=np.uint8)
    rgba[..., :3] = np.where(valid[..., None], rgb, 0)
    rgba[..., 3] = np.where(valid, 255, 0)
    return bytearray(rgba.tobytes())
