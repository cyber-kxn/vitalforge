"""The recommender: the app picks the foods, the same solver scales the grams.

Build-your-own and the recommender are the SAME engine with the inputs swapped —
here the app chooses the food list instead of the user. This module is *only* the
selection layer; it hands its chosen foods to `build_your_own`, which calls the
exact `solve_lsq` build-your-own uses.

Selection is **meal-aware and synergy-aware** so plans read like real meals:

  * meal-appropriateness (`meals_for`) routes foods to breakfast / lunch / dinner /
    snack, and each meal has its own role template (breakfast has no veg slot);
  * flavor coherence (`flavor`) keeps a savory dinner free of sweet fruit and a
    sweet breakfast free of savory mains;
  * food-family affinity (`family` + `_PAIRS`) prefers combinations that actually
    go together — rice+beans, chicken+veg, oats+banana+nut-butter, cereal+milk —
    and discourages clashes and duplicates (no two fish in one meal);
  * the protein is chosen first as the meal's anchor, then the other roles are
    scored for how well they pair with what's already on the plate.

All of it is heuristic (name-based, source-agnostic) and degrades to "any food of
the role" so macros stay reachable. The solver never changes.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

import numpy as np

from ..foods.pantry import Pantry
from ..foods.schema import FoodItem
from ..macros import MacroTargets
from ..macros.solver import _error_denom  # shared zero-safe error denominator
from .buildyourown import MealPlan, build_your_own

# Roles a meal can be built from.
PROTEIN, CARB, FAT, VEG = "protein", "carb", "fat", "veg"

# Meal kinds (what a meal slot is, used to pick foods + a template + a flavor lean).
BREAKFAST, LUNCH, DINNER, SNACK = "breakfast", "lunch", "dinner", "snack"

# Per-meal role templates. Breakfast deliberately has no veg slot.
_MEAL_TEMPLATES: dict[str, tuple[str, ...]] = {
    BREAKFAST: (PROTEIN, CARB, FAT),
    LUNCH: (PROTEIN, CARB, VEG, FAT),
    DINNER: (PROTEIN, CARB, VEG, FAT),
    SNACK: (PROTEIN, CARB, FAT),
}
# A snack is a smaller meal — give it less of the day's macros.
_SNACK_WEIGHT = 0.6

# "Main" protein families shouldn't fill a meal's fat slot even when they're
# macro-fat-dominant (salmon, fatty beef, egg) — the fat slot is for actual fats
# (oil, nuts, nut butter, avocado), not a second main on the plate.
_MAIN_FAMILIES = {"poultry", "fish", "red_meat", "egg"}
_DEFAULT_TEMPLATE: tuple[str, ...] = (PROTEIN, CARB, FAT, VEG)

# A meal's flavor lean — breakfast skews sweet, mains savory; snacks are neutral.
_MEAL_FLAVOR: dict[str, str] = {BREAKFAST: "sweet", LUNCH: "savory", DINNER: "savory"}
_OPPOSITE_FLAVOR = {"sweet": "savory", "savory": "sweet"}

# Minimum grams per role so a chosen food shows up as a real portion.
DEFAULT_ROLE_MINIMUMS: dict[str, float] = {PROTEIN: 40.0, CARB: 40.0, FAT: 5.0, VEG: 80.0}
# ...but a floor must never dominate a small meal: for a light user on many
# meals, a fixed 40g whey floor alone can exceed the meal's entire protein
# target, systematically overshooting the day (the solver can only go UP from
# a floor). Cap each floor so the food's own-macro contribution at the floor
# stays within this share of the meal's target for that macro.
_FLOOR_SHARE_CAP = 0.5

# Variety (don't repeat within a day) applies to the centerpiece roles only — you
# vary protein/carb across meals, but reusing oil or a vegetable is normal and
# keeps fat targets reachable.
_VARIETY_ROLES = {PROTEIN, CARB}

# How density is judged per role (g of that macro per 100 g of food).
_ROLE_DENSITY = {
    PROTEIN: lambda f: f.protein,
    CARB: lambda f: f.carb,
    FAT: lambda f: f.fat,
    VEG: lambda f: -f.kcal,        # veg: prefer the lowest-energy options
}

# Minimum g/100g for a food to actually *serve* a role — keeps near-zero-density
# items (almond milk as a "fat", a watery "protein") out of generated meals even
# when they'd pair nicely. Veg has no floor (it's defined by being low-energy).
_ROLE_MIN_DENSITY = {PROTEIN: 10.0, CARB: 15.0, FAT: 10.0}

_MEAL_LABELS = {
    1: ["All-day"],
    2: ["Lunch", "Dinner"],
    3: ["Breakfast", "Lunch", "Dinner"],
    4: ["Breakfast", "Lunch", "Dinner", "Snack"],
    5: ["Breakfast", "Snack", "Lunch", "Snack 2", "Dinner"],
}

# Keyword cues for meal-suitability (matched against the food name, lowercased).
_BREAKFAST_KW = (
    "oat", "cereal", "corn flake", "cornflake", "granola", "muesli", "porridge",
    "weetabix", "bran", "yogurt", "yoghurt", "egg", "milk", "banana", "berry",
    "berries", "bagel", "pancake", "waffle", "honey", "jam", "whey", "casein",
    "protein powder", "protein bar", "peanut butter", "almond butter", "nut butter",
)
_SAVORY_KW = (
    "chicken", "beef", "pork", "turkey", "lamb", "steak", "mince", "veal", "bacon",
    "ham", "sausage", "salmon", "tuna", "cod", "shrimp", "prawn", "fish", "seafood",
    "tilapia", "mackerel", "rice", "pasta", "noodle", "potato", "broccoli", "spinach",
    "kale", "carrot", "pepper", "tomato", "cauliflower", "asparagus", "zucchini",
    "courgette", "bean", "lentil", "chickpea", "tofu", "vegetable", "quinoa",
    "couscous", "mushroom", "onion",
)
_SNACK_KW = (
    "bar", "nuts", "almond", "peanut", "cashew", "walnut", "pistachio", "jerky",
    "yogurt", "yoghurt", "banana", "apple", "berry", "berries", "cracker",
    "rice cake", "whey", "casein", "protein powder",
)


def role_of(item: FoodItem) -> str:
    """Classify a food by what it mainly contributes (which macro carries the most
    calories), with veg split out as low-energy carb-leaning whole foods."""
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

    A food can suit several; if nothing matches it's a savory lunch/dinner food.
    Name only — source categories are too coarse (USDA lumps oats under "Cereal
    Grains and Pasta", which would wrongly make oats a savory pasta dish).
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


def flavor(item: FoodItem) -> str:
    """sweet / savory / neutral — keeps banana out of a chicken dinner and broccoli
    out of a yogurt breakfast. Neutral foods (oats, plain dairy, oil, nuts) go with
    either."""
    n = item.name.lower()
    # "Sweet potato" is a savory staple despite the word — without this it gets
    # banned from every savory meal and the recommender falls back to
    # protein-heavy carbs (bread) that contaminate the day's protein total.
    if "sweet potato" in n or "sweetcorn" in n or "sweet corn" in n:
        return "savory"
    sweet = ("banana", "berry", "berries", "apple", "orange", "grape", "mango",
             "peach", "pear", "honey", "jam", "chocolate", "cookie", "vanilla",
             "caramel", "cinnamon", "granola", "corn flake", "cornflake", "raisin",
             "date", "sweet", "dessert", "cocoa", "fruit")
    savory = ("chicken", "turkey", "beef", "pork", "fish", "salmon", "tuna", "shrimp",
              "egg", "broccoli", "spinach", "kale", "bean", "lentil", "tofu", "rice",
              "potato", "pasta", "cheese", "vegetable", "carrot", "pepper", "tomato",
              "mushroom", "oil", "avocado", "sausage", "ham", "savory", "savoury",
              "cod", "onion", "garlic", "pesto")
    if any(k in n for k in sweet):
        return "sweet"
    if any(k in n for k in savory):
        return "savory"
    return "neutral"


# Food families — the unit affinity is judged on (scales better than per-food pairs).
_FAMILY_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("chicken", "turkey", "duck", "poultry"), "poultry"),
    (("beef", "pork", "lamb", "steak", "mince", "veal", "bacon", "ham", "sausage"), "red_meat"),
    (("salmon", "tuna", "cod", "fish", "shrimp", "prawn", "tilapia", "seafood",
      "sardine", "mackerel", "trout", "haddock"), "fish"),
    (("egg",), "egg"),
    (("whey", "casein", "protein powder", "protein bar", "isolate", "mass gainer", "bar"), "supplement"),
    (("yogurt", "yoghurt", "milk", "cheese", "cottage", "quark", "skyr", "kefir"), "dairy"),
    (("oat", "cereal", "corn flake", "cornflake", "granola", "muesli", "porridge", "bran"), "cereal"),
    (("bread", "bagel", "tortilla", "toast", "wrap", "pita", "roll", "baguette"), "bread"),
    (("rice", "pasta", "noodle", "quinoa", "couscous", "spaghetti", "macaroni"), "grain"),
    (("bean", "lentil", "chickpea", "tofu", "edamame", "hummus"), "legume"),
    (("potato", "yam"), "starchy_veg"),
    (("broccoli", "spinach", "kale", "carrot", "pepper", "tomato", "cauliflower",
      "asparagus", "zucchini", "courgette", "greens", "vegetable", "lettuce",
      "cucumber", "onion", "mushroom"), "vegetable"),
    (("banana", "apple", "berry", "berries", "orange", "grape", "mango", "melon",
      "peach", "pear", "avocado", "pineapple"), "fruit"),
    (("almond", "peanut", "cashew", "walnut", "pistachio", "nut", "seed"), "nut"),
    (("oil", "butter"), "oil"),
)


def family(item: FoodItem) -> str:
    n = item.name.lower()
    for keys, fam in _FAMILY_RULES:
        if any(k in n for k in keys):
            return fam
    return "other"


# Family-pair affinities (symmetric). Positive = goes together, negative = clashes.
_PAIRS: dict[tuple[str, str], int] = {
    ("poultry", "vegetable"): 2, ("poultry", "grain"): 2, ("poultry", "starchy_veg"): 2,
    ("poultry", "legume"): 1, ("poultry", "bread"): 1,
    ("red_meat", "vegetable"): 2, ("red_meat", "starchy_veg"): 2, ("red_meat", "grain"): 1,
    ("fish", "vegetable"): 2, ("fish", "grain"): 2, ("fish", "starchy_veg"): 1,
    ("grain", "legume"): 2, ("legume", "vegetable"): 1, ("legume", "grain"): 2,
    ("egg", "bread"): 2, ("egg", "vegetable"): 1,
    ("cereal", "fruit"): 2, ("cereal", "dairy"): 2, ("cereal", "supplement"): 2, ("cereal", "nut"): 1,
    ("dairy", "fruit"): 2, ("dairy", "nut"): 1, ("dairy", "cereal"): 2,
    ("supplement", "fruit"): 1, ("supplement", "dairy"): 1, ("supplement", "cereal"): 2,
    ("nut", "fruit"): 2, ("nut", "bread"): 1, ("nut", "cereal"): 1,
    ("bread", "vegetable"): 1,
    ("oil", "vegetable"): 1, ("oil", "poultry"): 1, ("oil", "fish"): 1, ("oil", "red_meat"): 1,
    # competing mains / sweet-savory clashes
    ("fish", "poultry"): -1, ("fish", "red_meat"): -1, ("poultry", "red_meat"): -1,
    ("fruit", "poultry"): -2, ("fruit", "fish"): -2, ("fruit", "red_meat"): -2,
}


def _affinity(a: str, b: str) -> int:
    if a == b:
        return -1  # same family in one meal (two fish, two grains): discourage
    return _PAIRS.get((a, b), _PAIRS.get((b, a), 0))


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
    return None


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


def _score(item: FoodItem, role: str, chosen: list[FoodItem]) -> float:
    """Rank a candidate: how well it pairs with what's already on the plate
    (primary), then macro density so portions stay sane (tiebreak)."""
    fam = family(item)
    affinity = sum(_affinity(fam, family(c)) for c in chosen)
    density = (-item.kcal / 1000.0) if role == VEG else (_ROLE_DENSITY[role](item) / 100.0)
    return 2.0 * affinity + density


# When sampling for variety, how many of the top-ranked candidates to choose among.
_VARIETY_TOP_K = 4


def _select_meal(
    enabled: list[FoodItem],
    kind: str | None,
    template: tuple[str, ...],
    used: set[str],
    rng: random.Random | None = None,
) -> list[FoodItem]:
    """Fill a meal's roles. Protein (the anchor) is chosen first; the rest are scored
    for how well they pair with what's on the plate. Each filter degrades to the
    wider pool so macros stay reachable.

    With no `rng` the best-scored food always wins (deterministic). Given an `rng`,
    each role is sampled from its top few candidates — same quality of pairing, but a
    different plate each time, which is what "Regenerate" needs."""
    lean = _MEAL_FLAVOR.get(kind) if kind is not None else None
    chosen: list[FoodItem] = []
    for role in template:
        pool = [f for f in enabled if role_of(f) == role]
        if not pool:
            continue
        pool = [f for f in pool if kind is None or kind in meals_for(f)] or pool   # meal fit
        if role == FAT:
            pool = [f for f in pool if family(f) not in _MAIN_FAMILIES] or pool    # fats, not mains
        floor = _ROLE_MIN_DENSITY.get(role, 0.0)
        if floor:
            pool = [f for f in pool if _ROLE_DENSITY[role](f) >= floor] or pool     # real source
        if lean:
            pool = [f for f in pool if flavor(f) != _OPPOSITE_FLAVOR[lean]] or pool  # flavor
        if role in _VARIETY_ROLES:
            pool = [f for f in pool if f.id not in used] or pool                    # vary protein/carb
        ranked = sorted(pool, key=lambda f: (-_score(f, role, chosen), f.name))
        pick = rng.choice(ranked[:_VARIETY_TOP_K]) if rng is not None else ranked[0]
        used.add(pick.id)
        chosen.append(pick)
    return chosen


def _lower_bounds(
    foods: list[FoodItem], meal_targets: MacroTargets, mins: dict[str, float]
) -> list[float]:
    """Per-food gram floors for one meal: the role minimum, capped so the floor's
    own-macro contribution can't exceed `_FLOOR_SHARE_CAP` of the meal's target
    for that macro. Veg keeps its full floor (it's low-energy by definition, so
    it can't dominate anything)."""
    tgt = {PROTEIN: meal_targets.protein, CARB: meal_targets.carb, FAT: meal_targets.fat}
    out = []
    for f in foods:
        role = role_of(f)
        floor = mins.get(role, 0.0)
        if role in tgt and tgt[role] > 0:
            density = _ROLE_DENSITY[role](f) / 100.0   # g of the macro per g of food
            if density > 1e-9:
                floor = min(floor, _FLOOR_SHARE_CAP * tgt[role] / density)
        out.append(floor)
    return out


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
    disabled_ids: set[str] | None = None,
    max_grams: float = 1000.0,
    seed: int | None = None,
) -> DayRecommendation:
    """Build a `meals`-meal day from the recommendable pantry foods to hit `targets`.

    Daily targets are split across meals (even by default, or by `weights`). Each
    meal draws meal-appropriate, flavor-coherent, well-pairing foods (see
    `_select_meal`), then the same engine build-your-own uses finds the grams.
    `disabled_ids` are toggled-off foods to skip (without mutating the pantry).
    `seed` turns on variety: a given seed is reproducible, a fresh one each call
    (what the UI's Regenerate sends) yields a different plate every time.
    """
    if meals < 1:
        raise ValueError("meals must be >= 1")
    rng = random.Random(seed) if seed is not None else None
    # Auto-generate from curated staples, not the noisy full catalog (which is for
    # search/build-your-own/logging). Fall back to everything if nothing's marked.
    skip = disabled_ids or set()
    enabled = [f for f in pantry.recommendable() if f.id not in skip]
    if not enabled:
        enabled = [f for f in pantry.enabled() if f.id not in skip]
    if not enabled:
        raise ValueError("no foods available to build from")

    mins = DEFAULT_ROLE_MINIMUMS if role_minimums is None else role_minimums
    labels = _labels(meals)
    if weights is None:  # snacks get a smaller share of the day's macros
        weights = [_SNACK_WEIGHT if _meal_kind(lbl) == SNACK else 1.0 for lbl in labels]
    meal_targets = _split_targets(targets, meals, weights)
    used: set[str] = set()

    out: list[Meal] = []
    for label, mt in zip(labels, meal_targets):
        kind = _meal_kind(label)
        template = _MEAL_TEMPLATES.get(kind, _DEFAULT_TEMPLATE)
        foods = _select_meal(enabled, kind, template, used, rng=rng)
        if not foods:
            foods = _select_meal(enabled, None, _DEFAULT_TEMPLATE, used, rng=rng)
        plan = build_your_own(foods, mt, lower=_lower_bounds(foods, mt, mins),
                              max_grams=max_grams)
        out.append(Meal(label=label, plan=plan))
    return DayRecommendation(targets=targets, meals=out)


def recommend_meal(
    pantry: Pantry,
    targets: MacroTargets,
    meals: int,
    index: int,
    *,
    seed: int | None = None,
    disabled_ids: set[str] | None = None,
    used_ids: set[str] | None = None,
    role_minimums: dict[str, float] | None = None,
    max_grams: float = 1000.0,
) -> Meal:
    """Rebuild just one meal slot of a `meals`-meal day — the per-meal Regenerate.

    Mirrors `recommend_day`'s per-meal step (same target split, label, template and
    build engine), so a single refreshed meal stays consistent with the rest of the
    day. `used_ids` are the foods already on the other meals' plates, passed in as the
    "used" set so the refreshed meal still varies its protein/carb from them. A fresh
    `seed` makes each refresh a different plate.
    """
    if meals < 1:
        raise ValueError("meals must be >= 1")
    if not 0 <= index < meals:
        raise ValueError(f"index must be in [0, {meals}), got {index}")
    rng = random.Random(seed) if seed is not None else None
    skip = disabled_ids or set()
    enabled = [f for f in pantry.recommendable() if f.id not in skip]
    if not enabled:
        enabled = [f for f in pantry.enabled() if f.id not in skip]
    if not enabled:
        raise ValueError("no foods available to build from")

    mins = DEFAULT_ROLE_MINIMUMS if role_minimums is None else role_minimums
    labels = _labels(meals)
    weights = [_SNACK_WEIGHT if _meal_kind(lbl) == SNACK else 1.0 for lbl in labels]
    meal_target = _split_targets(targets, meals, weights)[index]

    label = labels[index]
    kind = _meal_kind(label)
    template = _MEAL_TEMPLATES.get(kind, _DEFAULT_TEMPLATE)
    used = set(used_ids or ())
    foods = _select_meal(enabled, kind, template, used, rng=rng)
    if not foods:
        foods = _select_meal(enabled, None, _DEFAULT_TEMPLATE, used, rng=rng)
    plan = build_your_own(foods, meal_target,
                          lower=_lower_bounds(foods, meal_target, mins),
                          max_grams=max_grams)
    return Meal(label=label, plan=plan)
