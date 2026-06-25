"""The recommender: the app picks the foods, the same solver scales the grams.

Build-your-own and the recommender are the SAME engine with the inputs swapped —
here the app chooses the food list instead of the user. This module is *only* the
selection layer; it hands its chosen foods to `build_your_own`, which calls the
exact `solve_lsq` build-your-own uses.

v1 scope (chosen on purpose): **role-templated selection.** A meal template lists
roles (protein / carb / fat / veg). For each role the recommender picks a concrete
food from the *enabled* pantry (the spec's on/off toggles), rotating across meals
for variety, then the solver finds the grams. This ships — bounded structure, no
fragile open-ended search — while still "building meals from the DB to hit your
numbers". True from-scratch generation is a later upgrade to the selection step;
the solver underneath doesn't change.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..foods.pantry import Pantry
from ..foods.schema import FoodItem
from ..macros import MacroTargets
from ..macros.solver import _error_denom  # shared zero-safe error denominator
from .buildyourown import MealPlan, build_your_own

# Roles a meal can be built from.
PROTEIN, CARB, FAT, VEG = "protein", "carb", "fat", "veg"
DEFAULT_TEMPLATE: tuple[str, ...] = (PROTEIN, CARB, FAT, VEG)

# Minimum grams per role, so a food the recommender deliberately put on the plate
# actually shows up as a real portion instead of being solved down to ~0 (the veg
# slot was collapsing to a few grams because nothing *required* it to hit macros).
# These become lower bounds handed to the solver, which then scales above them.
DEFAULT_ROLE_MINIMUMS: dict[str, float] = {PROTEIN: 40.0, CARB: 40.0, FAT: 5.0, VEG: 80.0}

# How density is judged per role (g of that macro per 100 g of food).
_ROLE_DENSITY = {
    PROTEIN: lambda f: f.protein,
    CARB: lambda f: f.carb,
    FAT: lambda f: f.fat,
    VEG: lambda f: -f.kcal,        # veg: prefer the lowest-energy options
}

_MEAL_LABELS = {
    1: ["All-day"],
    2: ["Lunch", "Dinner"],
    3: ["Breakfast", "Lunch", "Dinner"],
    4: ["Breakfast", "Lunch", "Dinner", "Snack"],
    5: ["Breakfast", "Snack", "Lunch", "Snack 2", "Dinner"],
}


def role_of(item: FoodItem) -> str:
    """Classify a food by what it mainly contributes.

    Veg first, but only a genuinely low-energy *carb-leaning* whole food counts
    (broccoli, greens) — that extra carb-dominant test keeps low-calorie
    beverages like unsweetened almond milk out of the veg slot. Everything else
    is classified by which macro carries the most calories.
    """
    kp, kc, kf = 4 * item.protein, 4 * item.carb, 9 * item.fat
    if item.kcal <= 60 and item.protein < 5 and item.fat < 5 and kc >= kp and kc >= kf:
        return VEG
    top = max(kp, kc, kf)
    if top == kp:
        return PROTEIN
    if top == kf:
        return FAT
    return CARB


def _labels(n: int) -> list[str]:
    return _MEAL_LABELS.get(n, [f"Meal {i + 1}" for i in range(n)])


def _split_targets(
    targets: MacroTargets, n: int, weights: list[float] | None
) -> list[MacroTargets]:
    if weights is None:
        weights = [1.0] * n
    if len(weights) != n:
        raise ValueError(f"weights must have {n} entries, got {len(weights)}")
    total = float(sum(weights))
    if total <= 0:
        raise ValueError("meal weights must sum to > 0")
    g = targets.grams
    return [MacroTargets(*(g * (w / total))) for w in weights]


class _RoleSelector:
    """Picks one food per role, rotating through each role's candidates so
    different meals get different foods."""

    def __init__(self, foods: list[FoodItem]) -> None:
        by_role: dict[str, list[FoodItem]] = {PROTEIN: [], CARB: [], FAT: [], VEG: []}
        for f in foods:
            by_role[role_of(f)].append(f)
        # densest / most-fitting candidate first, then by name for determinism.
        self._by_role = {
            role: sorted(items, key=lambda f: (-_ROLE_DENSITY[role](f), f.name))
            for role, items in by_role.items()
        }
        self._cursor = {role: 0 for role in by_role}

    def pick(self, template: tuple[str, ...]) -> list[FoodItem]:
        chosen: list[FoodItem] = []
        for role in template:
            pool = self._by_role.get(role, [])
            if not pool:
                continue  # nothing enabled for this role — meal just omits it
            item = pool[self._cursor[role] % len(pool)]
            self._cursor[role] += 1
            chosen.append(item)
        return chosen


@dataclass
class Meal:
    label: str
    plan: MealPlan


@dataclass
class DayRecommendation:
    targets: MacroTargets                 # daily target
    meals: list[Meal]

    @property
    def achieved(self) -> np.ndarray:
        total = np.zeros(3)
        for m in self.meals:
            total += m.plan.achieved
        return total

    @property
    def achieved_kcal(self) -> float:
        from ..macros import KCAL

        return float(KCAL @ self.achieved)

    @property
    def feasible(self) -> bool:
        return all(m.plan.feasible for m in self.meals)

    @property
    def max_pct_error(self) -> float:
        """Worst macro error of the whole day vs the daily target."""
        tgt = self.targets.grams
        denom = _error_denom(tgt)
        return float(np.max(np.abs(self.achieved - tgt) / denom) * 100.0)

    def report(self) -> str:
        lines = []
        for m in self.meals:
            foods = ", ".join(
                f"{pf.item.name.split(',')[0]} {pf.grams:.0f}g" for pf in m.plan.used()
            )
            lines.append(f"  {m.label:<10} {foods}")
        ach, tgt = self.achieved, self.targets.grams
        lines.append("  -- day total (achieved / target) --")
        for i, name in enumerate(("protein", "carb", "fat")):
            lines.append(f"  {name:<8} {ach[i]:6.1f} / {tgt[i]:6.1f} g")
        lines.append(f"  {'kcal':<8} {self.achieved_kcal:6.0f} / {self.targets.kcal:6.0f}")
        lines.append(f"  worst macro error: {self.max_pct_error:.2f}%")
        return "\n".join(lines)


def recommend_day(
    pantry: Pantry,
    targets: MacroTargets,
    meals: int = 3,
    *,
    weights: list[float] | None = None,
    template: tuple[str, ...] = DEFAULT_TEMPLATE,
    role_minimums: dict[str, float] | None = None,
    max_grams: float = 1000.0,
) -> DayRecommendation:
    """Build a `meals`-meal day from the enabled pantry foods to hit `targets`.

    Only enabled foods are used (toggles). Daily targets are split across meals
    (even by default, or by `weights` — e.g. [1, 1, 2] for a bigger dinner), and
    each meal is solved by the same engine build-your-own uses. `role_minimums`
    floors each role's portion so chosen foods appear as real servings.
    """
    if meals < 1:
        raise ValueError("meals must be >= 1")
    enabled = pantry.enabled()
    if not enabled:
        raise ValueError("no foods enabled in the pantry")

    mins = DEFAULT_ROLE_MINIMUMS if role_minimums is None else role_minimums
    selector = _RoleSelector(enabled)
    meal_targets = _split_targets(targets, meals, weights)
    labels = _labels(meals)

    out: list[Meal] = []
    for label, mt in zip(labels, meal_targets):
        foods = selector.pick(template)
        lower = [mins.get(role_of(f), 0.0) for f in foods]
        plan = build_your_own(foods, mt, lower=lower, max_grams=max_grams)
        out.append(Meal(label=label, plan=plan))
    return DayRecommendation(targets=targets, meals=out)
