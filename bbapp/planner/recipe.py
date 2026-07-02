"""User-created recipes: ingredients + instructions -> a food.

Once built, a recipe is just another `FoodItem` — same per-100g shape as
everything else — so it slots into search, build-your-own, and logging for
free; nothing downstream needs to know a "recipe" exists. This module only
adds the two things a recipe needs on top of that: computing its per-100g
macros (either by summing real ingredients, or from macros the user already
knows), and keeping the ingredient list + instructions around to display.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..foods.schema import FoodItem


@dataclass(frozen=True)
class RecipeIngredient:
    name: str
    grams: float | None = None     # None for a freeform (manual-mode) ingredient
    food_id: str | None = None     # set when it's a real catalog food


@dataclass(frozen=True)
class Recipe:
    """A recipe's macros are stored as TOTALS across `total_grams` (the whole
    batch, or whatever serving size was given for a manual entry) — not
    per-100g — because that's how both ingredients and a nutrition label
    naturally add up. `to_food_item` does the per-100g conversion."""

    id: str
    name: str
    ingredients: tuple[RecipeIngredient, ...]
    instructions: tuple[str, ...]
    total_grams: float
    protein: float
    carb: float
    fat: float
    kcal: float

    def to_food_item(self) -> FoodItem:
        f = 100.0 / self.total_grams
        return FoodItem(
            id=self.id,
            name=self.name,
            protein=self.protein * f,
            carb=self.carb * f,
            fat=self.fat * f,
            kcal=self.kcal * f,
            source="recipe",
            source_id=self.id.split(":", 1)[-1],
            typical_serving_g=self.total_grams,
            recommendable=False,  # personal/untested — never auto-picked into a plan
        )


def from_ingredients(
    name: str,
    picks: list[tuple[FoodItem, float]],
    instructions: list[str],
    *,
    recipe_id: str,
) -> Recipe:
    """Auto mode: macros computed by summing each real ingredient's contribution
    at the grams given. `picks` are (food, grams) pairs from the catalog."""
    if not picks:
        raise ValueError("a recipe needs at least one ingredient")
    protein = carb = fat = kcal = total_grams = 0.0
    ingredients: list[RecipeIngredient] = []
    for item, grams in picks:
        if grams <= 0:
            raise ValueError(f"{item.name}: grams must be > 0")
        scale = grams / 100.0
        protein += item.protein * scale
        carb += item.carb * scale
        fat += item.fat * scale
        kcal += item.kcal * scale
        total_grams += grams
        ingredients.append(RecipeIngredient(name=item.name, grams=grams, food_id=item.id))
    return Recipe(
        id=recipe_id, name=name, ingredients=tuple(ingredients),
        instructions=tuple(instructions), total_grams=total_grams,
        protein=protein, carb=carb, fat=fat, kcal=kcal,
    )


def from_manual_macros(
    name: str,
    ingredient_names: list[str],
    instructions: list[str],
    *,
    protein: float,
    carb: float,
    fat: float,
    serving_grams: float = 100.0,
    recipe_id: str,
) -> Recipe:
    """Manual mode: the user already knows the macros (off a label, or their own
    math) for a given serving size. Ingredients are freeform/descriptive only —
    they don't drive the macro calculation."""
    if serving_grams <= 0:
        raise ValueError("serving size must be > 0")
    if min(protein, carb, fat) < 0:
        raise ValueError("macros can't be negative")
    kcal = 4 * protein + 4 * carb + 9 * fat
    ingredients = tuple(RecipeIngredient(name=n) for n in ingredient_names if n.strip())
    return Recipe(
        id=recipe_id, name=name, ingredients=ingredients,
        instructions=tuple(instructions), total_grams=serving_grams,
        protein=protein, carb=carb, fat=fat, kcal=kcal,
    )
