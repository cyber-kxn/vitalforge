"""Core data model for the macro solver prototype.

Everything the solver touches is expressed here. Two ideas worth calling out,
because they shape the whole nutrition pillar:

1. Calories are NOT an independent target. Protein/carb/fat carry 4/4/9 kcal
   per gram, so once macro grams are fixed, calories are *determined*. The UI
   may let a user dial "calories + a split", but that only ever resolves into
   three macro-gram targets. `targets_from_calories` does exactly that
   conversion, and the solver only ever sees grams of P/C/F.

2. Nutrition data in the wild is per-100g (USDA, Open Food Facts). We store it
   that way and convert to per-gram at the matrix boundary, so the food schema
   stays close to the source format and adapters have less to do later.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# kcal per gram of each macronutrient (Atwater general factors)
KCAL = np.array([4.0, 4.0, 9.0])  # protein, carb, fat


@dataclass(frozen=True)
class Food:
    """A food as nutrition sources describe it: macros per 100 g.

    `typical_serving` is a realism hint, not a hard limit. The solver uses it to
    measure portions in "number of normal servings" rather than raw grams, so a
    400 g pile of broccoli and a 10 g splash of oil are penalised fairly rather
    than the solver always shying away from high-volume foods.
    """

    name: str
    protein: float            # g per 100 g
    carb: float               # g per 100 g
    fat: float                # g per 100 g
    typical_serving: float = 100.0   # g, a "normal" portion of this food

    def __post_init__(self) -> None:
        # typical_serving is a divisor in the solver's ridge term — zero or
        # negative would blow it up to an infinite weight and silently pin the
        # food out of every plan. Negative macros are simply nonsense.
        if self.typical_serving <= 0:
            raise ValueError(
                f"{self.name}: typical_serving must be > 0, got {self.typical_serving}"
            )
        if min(self.protein, self.carb, self.fat) < 0:
            raise ValueError(
                f"{self.name}: macros must be >= 0, got "
                f"P{self.protein}/C{self.carb}/F{self.fat}"
            )

    def per_gram(self) -> np.ndarray:
        """[protein, carb, fat] grams contributed per 1 g of this food."""
        return np.array([self.protein, self.carb, self.fat]) / 100.0

    @property
    def kcal_per_100g(self) -> float:
        return float(KCAL @ np.array([self.protein, self.carb, self.fat]))


@dataclass(frozen=True)
class MacroTargets:
    """The only thing the solver actually aims at: grams of each macro."""

    protein: float   # grams
    carb: float      # grams
    fat: float       # grams

    @property
    def grams(self) -> np.ndarray:
        return np.array([self.protein, self.carb, self.fat])

    @property
    def kcal(self) -> float:
        """Derived, never set independently — see module docstring point 1."""
        return float(KCAL @ self.grams)


def targets_from_calories(
    kcal: float,
    protein_pct: float,
    carb_pct: float,
    fat_pct: float,
) -> MacroTargets:
    """Resolve a 'calories + macro split' UI into concrete macro-gram targets.

    Percentages are of total energy and should sum to ~100. A 0% is allowed (a
    keto carb=0, say — the solver handles a zero target), but negatives are not:
    they'd produce a negative macro-gram target the solver can never reach. This
    is the single source of truth that keeps the calorie slider and the split
    sliders from silently contradicting each other.
    """
    if kcal <= 0:
        raise ValueError(f"kcal must be > 0, got {kcal}")
    if min(protein_pct, carb_pct, fat_pct) < 0:
        raise ValueError(
            f"macro percentages must be >= 0, got "
            f"{protein_pct}/{carb_pct}/{fat_pct}"
        )
    total = protein_pct + carb_pct + fat_pct
    if not np.isclose(total, 100.0, atol=1.0):
        raise ValueError(
            f"macro split must sum to ~100%, got {total:.1f}% "
            f"({protein_pct}/{carb_pct}/{fat_pct})"
        )
    return MacroTargets(
        protein=kcal * (protein_pct / 100.0) / KCAL[0],
        carb=kcal * (carb_pct / 100.0) / KCAL[1],
        fat=kcal * (fat_pct / 100.0) / KCAL[2],
    )
