"""The canonical food schema — the single shape every food in the app takes.

This is the spec's "one internal food schema". USDA gives per-100g rows with
numeric nutrient ids; Open Food Facts gives per-serving JSON with different
field names. Neither leaks past its adapter: both are normalised into `FoodItem`
here, and the planner/solver/log only ever touch `FoodItem`.

Everything is **per 100 g**, the lingua franca of nutrition data, so foods from
different sources are directly comparable and the solver math stays uniform.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..macros import KCAL, Food


@dataclass(frozen=True)
class FoodItem:
    """One food, normalised. `id` is globally unique as "<source>:<source_id>"."""

    id: str                      # e.g. "usda:171077"
    name: str
    protein: float               # g per 100 g
    carb: float                  # g per 100 g
    fat: float                   # g per 100 g
    kcal: float                  # per 100 g (source-reported, else Atwater-derived)
    source: str                  # "usda", "off", ...
    source_id: str               # native id within the source
    category: str | None = None
    typical_serving_g: float = 100.0
    # Curated staples are auto-recommendable; bulk-imported crowd-sourced products
    # are searchable/loggable but too noisy to auto-pick into generated meals.
    recommendable: bool = True

    def __post_init__(self) -> None:
        if min(self.protein, self.carb, self.fat) < 0:
            raise ValueError(f"{self.name}: negative macro in {self.id}")
        if self.typical_serving_g <= 0:
            raise ValueError(f"{self.name}: typical_serving_g must be > 0")

    @property
    def atwater_kcal(self) -> float:
        """kcal/100g implied purely by the macros (4/4/9). Often differs a little
        from the source's reported `kcal` (fibre/alcohol adjustments); the solver
        only ever uses macros, so this is the figure that's internally consistent."""
        import numpy as np

        return float(KCAL @ np.array([self.protein, self.carb, self.fat]))

    def to_solver_food(self) -> Food:
        """Bridge into the macro engine's input type. The solver doesn't need
        ids/source/kcal — just macros per 100 g and a serving-size realism hint."""
        return Food(
            name=self.name,
            protein=self.protein,
            carb=self.carb,
            fat=self.fat,
            typical_serving=self.typical_serving_g,
        )
