"""The recommender: the app picks the foods, the same solver scales the grams.

Build-your-own and the recommender are the SAME engine with the inputs swapped —
here the app chooses the food list instead of the user. This module is *only* the
selection layer; it hands its chosen foods to `build_your_own`, which calls the
exact `solve_lsq` build-your-own uses.

Selection is **meal-aware** so plans read like real meals, not a macro spreadsheet:

  * each food carries a meal-suitability (`meals_for`) — broccoli/chicken/rice are
    lunch/dinner; oats/cereal/eggs/yogurt/nut-butter are breakfast; bars/nuts are
    snacks — derived heuristically from name + category;
  * each meal has its own role template — breakfast is protein+carb+fat with NO veg
    slot, lunch/dinner add veg, a snack is lighter — so you never get broccoli as a
    side to breakfast;
  * within a meal each role is filled from foods that suit that meal, preferring
    ones not already used that day (variety), and the solver finds the grams.

If a meal has no suitable food for a role, it falls back to any food of that role
so the macro target stays reachable. True from-scratch generation / explicit food
synergy is a later upgrade to this selection step; the solver never changes.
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

# Meal kinds (what a meal slot is, used to pick foods + a template).
BREAKFAST, LUNCH, DINNER, SNACK = "breakfast", "lunch", "dinner", "snack"

# Per-meal role templates. Breakfast deliberately has no veg slot.
_MEAL_TEMPLATES: dict[str, tuple[str, ...]] = {
    BREAKFAST: (PROTEIN, CARB, FAT),
    LUNCH: (PROTEIN, CARB, VEG, FAT),
    DINNER: (PROTEIN, CARB, VEG, FAT),
    SNACK: (PROTEIN, FAT),
}
# Fallback for a generic / all-day meal with no specific kind.
_DEFAULT_TEMPLATE: tuple[str, ...] = (PROTEIN, CARB, FAT, VEG)

# Minimum grams per role so a chosen food shows up as a real portion instead of
# being solved down to ~0 (handed to the solver as lower bounds).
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

# Keyword cues for meal-suitability (matched against name + category, lowercased).
_BREAKFAST_KW = (
    "oat", "cereal", "corn flake", "cornflake", "granola", "muesli", "porridge",
    "yogurt", "yoghurt", "egg", "milk", "banana", "berry", "berries", "bagel",
    "pancake", "waffle", "honey", "jam", "whey", "protein powder",
    "peanut butter", "almond butter", "nut butter",
)
_SAVORY_KW = (
    "chicken", "beef", "pork", "turkey", "lamb", "steak", "mince", "veal",
    "salmon", "tuna", "cod", "shrimp", "prawn", "fish", "seafood", "tilapia",
    "rice", "pasta", "noodle", "potato", "broccoli", "spinach", "kale", "carrot",
    "pepper", "tomato", "cauliflower", "asparagus", "zucchini", "courgette",
    "bean", "lentil", "chickpea", "tofu", "vegetable", "quinoa", "couscous",
)
# NB: no generic "fruit" — it mis-tags avocado/tomato (category "Fruits…") as a
# snack; rely on specific fruit names instead.
_SNACK_KW = (
    "bar", "nuts", "almond", "peanut", "cashew", "walnut", "pistachio", "jerky",
    "yogurt", "yoghurt", "banana", "apple", "berry", "berries", "cracker",
    "rice cake", "whey", "protein powder",
)

# Variety (don't repeat within a day) applies to the centerpiece roles only —
# you vary your protein and carb across meals, but reusing the same cooking fat
# (oil) or a vegetable at several meals is normal and keeps fat targets reachable.
_VARIETY_ROLES = {PROTEIN, CARB}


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


def meals_for(item: FoodItem) -> set[str]:
    """Which meals a food realistically suits (heuristic from the food name).

    A food can suit several. If nothing matches it's treated as a savory
    lunch/dinner food. This is what keeps broccoli out of breakfast and pulls
    cereal/oats/eggs/yogurt into it. We match the *name* only — source categories
    are too coarse (USDA lumps oats under "Cereal Grains and Pasta", which would
    wrongly make oats a savory pasta dish).
    """
    text = item.name.lower()
    suits: set[str] = set()
    if any(k in text for k in _BREAKFAST_KW):
        suits.add(BREAKFAST)
    if any(k in text for k in _SAVORY_KW):
        suits |= {LUNCH, DINNER}
    if any(k in text for k in _SNACK_KW):
        suits.add(SNACK)
    return suits or {LUNCH, DINNER}


def _meal_kind(label: str) -> str | None:
    low = label.lower()
    if "break" in low:
        return BREAKFAST
    if "lunch" in low:
        return LUNCH
    if "dinner" in low:
        return DINNER
    if "snack" in low:
        return SNACK
    return None  # generic meal -> no meal filter, default template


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


def _select_meal(
    enabled: list[FoodItem],
    kind: str | None,
    template: tuple[str, ...],
    used: set[str],
) -> list[FoodItem]:
    """Fill a meal's role slots, preferring foods that suit the meal and haven't
    been used yet today; fall back to any food of the role so macros stay reachable."""
    chosen: list[FoodItem] = []
    for role in template:
        of_role = [f for f in enabled if role_of(f) == role]
        if not of_role:
            continue  # nothing enabled for this role
        suited = [f for f in of_role if kind is None or kind in meals_for(f)]
        pool = suited or of_role                      # appropriateness, then feasibility
        if role in _VARIETY_ROLES:
            pool = [f for f in pool if f.id not in used] or pool  # vary, then allow reuse
        pick = sorted(pool, key=lambda f: (-_ROLE_DENSITY[role](f), f.name))[0]
        used.add(pick.id)
        chosen.append(pick)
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
    role_minimums: dict[str, float] | None = None,
    max_grams: float = 1000.0,
) -> DayRecommendation:
    """Build a `meals`-meal day from the enabled pantry foods to hit `targets`.

    Only enabled foods are used (toggles). Daily targets are split across meals
    (even by default, or by `weights` — e.g. [1, 1, 2] for a bigger dinner). Each
    meal draws meal-appropriate foods (see `meals_for`) into a meal-specific
    template, then the same engine build-your-own uses finds the grams.
    `role_minimums` floors each role's portion so chosen foods appear as real
    servings.
    """
    if meals < 1:
        raise ValueError("meals must be >= 1")
    enabled = pantry.enabled()
    if not enabled:
        raise ValueError("no foods enabled in the pantry")

    mins = DEFAULT_ROLE_MINIMUMS if role_minimums is None else role_minimums
    meal_targets = _split_targets(targets, meals, weights)
    labels = _labels(meals)
    used: set[str] = set()

    out: list[Meal] = []
    for label, mt in zip(labels, meal_targets):
        kind = _meal_kind(label)
        template = _MEAL_TEMPLATES.get(kind, _DEFAULT_TEMPLATE)
        foods = _select_meal(enabled, kind, template, used)
        if not foods:  # nothing matched at all — fall back to any roles, any meal
            foods = _select_meal(enabled, None, _DEFAULT_TEMPLATE, used)
        lower = [mins.get(role_of(f), 0.0) for f in foods]
        plan = build_your_own(foods, mt, lower=lower, max_grams=max_grams)
        out.append(Meal(label=label, plan=plan))
    return DayRecommendation(targets=targets, meals=out)
