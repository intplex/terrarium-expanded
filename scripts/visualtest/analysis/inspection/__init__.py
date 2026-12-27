"""Offline numeric inspection interfaces and lazy verified sample access."""

from visualtest.analysis.inspection.comparison import PRIMITIVES as PRIMITIVES
from visualtest.analysis.inspection.comparison import VALIDITY as VALIDITY
from visualtest.analysis.inspection.comparison import (
    _comparison_plane as _comparison_plane,
)
from visualtest.analysis.inspection.comparison import (
    _decode_comparison as _decode_comparison,
)
from visualtest.analysis.inspection.loader import load_source as load_source
from visualtest.analysis.inspection.metadata import _grid as _grid
from visualtest.analysis.inspection.metadata import _public_metadata as _public_metadata
from visualtest.analysis.inspection.metadata import intersects as intersects
from visualtest.analysis.inspection.regional import _regional as _regional
from visualtest.analysis.inspection.source import MAX_CACHED_TILES as MAX_CACHED_TILES
from visualtest.analysis.inspection.source import (
    MAX_COMPARISON_CACHE_BYTES as MAX_COMPARISON_CACHE_BYTES,
)
from visualtest.analysis.inspection.source import (
    MAX_SELECTED_CELLS as MAX_SELECTED_CELLS,
)
from visualtest.analysis.inspection.source import InspectionSource as InspectionSource
