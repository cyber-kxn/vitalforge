"""The adapter contract every food source implements.

Keeping this an explicit interface is the whole point of the data layer: the
Pantry takes any list of `FoodSource`s and never knows or cares which one a food
came from. Adding Open Food Facts later = implement `load()`, nothing else.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..schema import FoodItem


class FoodSource(ABC):
    #: short stable key for this source, e.g. "usda". Becomes the FoodItem.id prefix.
    name: str

    @abstractmethod
    def load(self) -> list[FoodItem]:
        """Return every food this source provides, normalised to FoodItem."""
        raise NotImplementedError
