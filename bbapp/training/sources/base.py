"""The exercise-source contract — the training pillar's version of FoodSource."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..schema import Exercise


class ExerciseSource(ABC):
    name: str

    @abstractmethod
    def load(self) -> list[Exercise]:
        """Return every exercise this source provides, normalised to Exercise."""
        raise NotImplementedError
