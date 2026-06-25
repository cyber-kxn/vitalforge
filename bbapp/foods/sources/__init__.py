"""Per-source adapters. Each turns one data set's native records into the
canonical `FoodItem`. The app depends on `FoodSource`, never on a specific one.
"""

from .base import FoodSource
from .off import OffAdapter
from .usda import UsdaAdapter

__all__ = ["FoodSource", "OffAdapter", "UsdaAdapter"]
