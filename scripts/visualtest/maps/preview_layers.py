"""Registration boundary for optional offline preview layers.

Layer selection uses registered renderers and never downloads
inputs or launches a Minecraft producer. Relief uses ground and mapped-water
planes; biomes use stored surface-source IDs.
"""

from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from visualtest.maps.biome_renderer import SurfaceBiomeRenderer
from visualtest.maps.map_presentation import render_options
from visualtest.maps.quality import QualityRenderer
from visualtest.maps.relief_renderer import ReliefRenderer
from visualtest.maps.render_cache import shared_inputs
from visualtest.maps.water_renderer import WaterRenderer
from visualtest.previews.bundle import VerifiedTile
from visualtest.runtime.timing import Timings

LAYER_NAMES = (
    "topography",
    "height",
    "hillshade",
    "slope",
    "water",
    "water-height",
    "coastline",
    "bathymetry",
    "biomes",
    "quality",
)


@dataclass(frozen=True)
class LayerResult:
    image: Path
    legend: dict
    coverage: dict


class LayerRenderer(Protocol):
    def render(
        self,
        tile: VerifiedTile,
        output: Path,
        *,
        map_details="all",
        uncertainty_overlay=True,
    ) -> LayerResult: ...

    def render_tiles(
        self,
        tiles: list[VerifiedTile],
        output: Path,
        block_bounds: dict | None = None,
        *,
        map_details="all",
        uncertainty_overlay=True,
    ) -> LayerResult: ...


_RENDERERS: dict[str, LayerRenderer] = {
    **{
        name: ReliefRenderer(name)
        for name in ("topography", "height", "hillshade", "slope")
    },
    **{
        name: WaterRenderer(name)
        for name in ("water", "water-height", "coastline", "bathymetry")
    },
    "biomes": SurfaceBiomeRenderer(),
    "quality": QualityRenderer(),
}


def register_layer(name: str, renderer: LayerRenderer) -> None:
    if name not in LAYER_NAMES or name in _RENDERERS:
        raise ValueError(f"Unknown or already registered preview layer: {name}")
    _RENDERERS[name] = renderer


def select_layers(value: str | None) -> tuple[str, ...]:
    if value is None:
        return ("topography",)
    if value == "none":
        return ()
    names = tuple(value.split(","))
    if names == ("all",):
        names = tuple(name for name in LAYER_NAMES if name in _RENDERERS)
        if not names:
            raise ValueError(
                "No preview renderers are installed; use --layers none for numeric planes."
            )
    elif (
        "all" in names
        or len(set(names)) != len(names)
        or any(name not in LAYER_NAMES for name in names)
    ):
        raise ValueError(
            "--layers requires distinct comma-separated preview layer names, or all alone"
        )
    unavailable = [name for name in names if name not in _RENDERERS]
    if unavailable:
        raise ValueError(
            f"Preview layers are not installed: {', '.join(unavailable)}. Use --layers none for numeric planes."
        )
    return names


def render_layers(
    tile: VerifiedTile,
    output: Path,
    names: tuple[str, ...],
    *,
    map_details="all",
    uncertainty_overlay=True,
    timing: Timings | None = None,
) -> dict[str, LayerResult]:
    render_options(map_details, uncertainty_overlay)
    results = {}
    with shared_inputs():
        for name in names:
            with timing.phase("map." + name) if timing else nullcontext():
                results[name] = _RENDERERS[name].render(
                    tile,
                    output,
                    map_details=map_details,
                    uncertainty_overlay=uncertainty_overlay,
                )
    return results


def render_regional_layers(
    tiles: list[VerifiedTile],
    output: Path,
    names: tuple[str, ...],
    block_bounds: dict,
    *,
    map_details="all",
    uncertainty_overlay=True,
    timing: Timings | None = None,
) -> dict[str, LayerResult]:
    """Rebuild regional maps from verified samples, including seam neighbours.

    The full bounds keep pending outer tiles visible as missing coverage. With
    no verified tile there is no observed terrain to render; the caller retains
    the plan and coverage report until the first receipt is published.
    """
    render_options(map_details, uncertainty_overlay)
    if not tiles:
        return {}
    results = {}
    with shared_inputs():
        for name in names:
            with timing.phase("map." + name) if timing else nullcontext():
                results[name] = _RENDERERS[name].render_tiles(
                    tiles,
                    output,
                    block_bounds,
                    map_details=map_details,
                    uncertainty_overlay=uncertainty_overlay,
                )
    return results
