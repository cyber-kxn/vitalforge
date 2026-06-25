"""Build-your-own: you give the foods, the solver finds the grams.

This is the thin layer that connects the canonical food schema to the macro
engine. The recommender (step 3) will pick the food list automatically and call
the exact same `solve_lsq` underneath — that's the whole "one engine, inputs
swapped" idea, kept honest by routing both through here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from ..foods.schema import FoodItem
from ..macros import MacroTargets, Solution, solve_lsq


@dataclass(frozen=True)
class PlannedFood:
    """One food in a plan with its solved gram amount."""

    item: FoodItem
    grams: float

    @property
    def macros(self) -> np.ndarray:
        """[protein, carb, fat] grams this portion delivers."""
        return np.array([self.item.protein, self.item.carb, self.item.fat]) * self.grams / 100.0

    @property
    def kcal(self) -> float:
        return self.item.kcal * self.grams / 100.0


@dataclass
class MealPlan:
    targets: MacroTargets
    foods: list[PlannedFood]
    solution: Solution

    @property
    def feasible(self) -> bool:
        return self.solution.feasible

    @property
    def achieved(self) -> np.ndarray:
        return self.solution.achieved

    @property
    def achieved_kcal(self) -> float:
        return self.solution.achieved_kcal

    @property
    def max_pct_error(self) -> float:
        return self.solution.max_pct_error

    def used(self, min_grams: float = 0.5) -> list[PlannedFood]:
        """Planned foods the solver actually used, biggest portion first."""
        return sorted(
            (pf for pf in self.foods if pf.grams >= min_grams),
            key=lambda pf: -pf.grams,
        )

    def report(self) -> str:
        lines = [
            f"  plan ({self.solution.status}):",
        ]
        for pf in self.used():
            label = pf.item.name if len(pf.item.name) <= 34 else pf.item.name[:31] + "..."
            lines.append(f"    {label:<34} {pf.grams:6.0f} g")
        ach, tgt = self.achieved, self.targets.grams
        lines.append("  macros (achieved / target):")
        for m, name in enumerate(("protein", "carb", "fat")):
            lines.append(f"    {name:<8} {ach[m]:6.1f} / {tgt[m]:6.1f} g")
        lines.append(f"    kcal     {self.achieved_kcal:6.0f} / {self.targets.kcal:6.0f}")
        return "\n".join(lines)


def build_your_own(
    foods: Sequence[FoodItem],
    targets: MacroTargets,
    *,
    lower: Sequence[float] | None = None,
    upper: Sequence[float] | None = None,
    max_grams: float = 1000.0,
) -> MealPlan:
    """Solve grams for a caller-chosen set of foods to hit `targets`."""
    items = list(foods)
    solver_foods = [it.to_solver_food() for it in items]
    sol = solve_lsq(solver_foods, targets, lower=lower, upper=upper, max_grams=max_grams)
    planned = [PlannedFood(item, float(g)) for item, g in zip(items, sol.grams)]
    return MealPlan(targets=targets, foods=planned, solution=sol)
