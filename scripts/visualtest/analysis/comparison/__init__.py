"""Offline before-and-after comparison interfaces for verified previews."""

from visualtest.analysis.comparison.bundles import CATEGORICAL as CATEGORICAL
from visualtest.analysis.comparison.bundles import NUMERIC as NUMERIC
from visualtest.analysis.comparison.bundles import SUPPORT as SUPPORT
from visualtest.analysis.comparison.bundles import ComparisonBundle as ComparisonBundle
from visualtest.analysis.comparison.bundles import compatibility as compatibility
from visualtest.analysis.comparison.bundles import (
    read_comparison_bundle as read_comparison_bundle,
)
from visualtest.analysis.comparison.engine import compare_bundles as compare_bundles
from visualtest.analysis.comparison.execution import _parent as _parent
from visualtest.analysis.comparison.execution import execute_compare as execute_compare
from visualtest.analysis.comparison.execution import (
    review_locations as review_locations,
)
from visualtest.analysis.comparison.regions import changed_regions as changed_regions
from visualtest.analysis.comparison.rows import _point as _point
from visualtest.analysis.comparison.rows import _support as _support
from visualtest.analysis.comparison.rows import _tile_rows as _tile_rows
from visualtest.analysis.comparison.rows import _water as _water
from visualtest.analysis.comparison.rows import iter_rows as iter_rows
from visualtest.analysis.comparison.statistics import _Accumulator as _Accumulator
