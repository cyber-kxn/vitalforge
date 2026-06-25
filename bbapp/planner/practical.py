"""Practical portion rounding.

The solver works in continuous grams, but a plan that says "egg 143 g" (2.86 eggs)
or "rice 161.4 g" isn't how anyone actually eats. This rounds a solved plan to
amounts you'd really weigh out:

  * a clean gram increment (default 5 g — typical kitchen-scale precision), or
  * whole units (eggs, scoops) for foods you give a unit size.

It's a presentation step applied *after* solving — it deliberately trades a little
macro accuracy for portions a human will actually follow, and reports the cost so
nothing is hidden.
"""

from __future__ import annotations

import numpy as np

from .buildyourown import PlannedFood


def round_to_increment(grams: float, increment: float = 5.0) -> float:
    if increment <= 0:
        return grams
    return round(grams / increment) * increment


def round_portions(
    planned: list[PlannedFood],
    increment: float = 5.0,
    unit_grams: dict[str, float] | None = None,
) -> list[PlannedFood]:
    """Return a copy of `planned` with each portion rounded to a practical amount.

    unit_grams maps a FoodItem.id to the grams of one whole unit (e.g. an egg at
    50 g, a scoop of whey at 31 g); those foods snap to whole-unit multiples, the
    rest to `increment`.
    """
    unit_grams = unit_grams or {}
    out: list[PlannedFood] = []
    for pf in planned:
        unit = unit_grams.get(pf.item.id)
        if unit and unit > 0:
            grams = round(pf.grams / unit) * unit
        else:
            grams = round_to_increment(pf.grams, increment)
        out.append(PlannedFood(pf.item, float(grams)))
    return out


def portions_macros(planned: list[PlannedFood]) -> np.ndarray:
    """[protein, carb, fat] grams delivered by a list of portions."""
    total = np.zeros(3)
    for pf in planned:
        total += pf.macros
    return total
