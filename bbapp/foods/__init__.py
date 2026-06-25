"""The data layer: one canonical food schema, a per-source adapter for each
data set, and the Pantry that loads/searches/toggles foods.

The rest of the app only ever sees `FoodItem` — never a raw USDA or Open Food
Facts record. Adding a new source is "write one adapter", nothing else changes.
"""

from .schema import FoodItem
from .pantry import Pantry

__all__ = ["FoodItem", "Pantry"]
