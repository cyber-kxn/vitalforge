"""Planning + logging built on the macro engine and the pantry.

build_your_own : you pick the foods, the solver finds the grams (spec pillar 1,
                 build-your-own mode). Same engine the recommender will reuse.
LogBook        : what you planned vs what you actually ate, and how close both
                 land to your targets.
"""

from .buildyourown import MealPlan, PlannedFood, build_your_own
from .log import DayLog, LogBook, Portion
from .practical import portions_macros, round_portions
from .recipe import Recipe, RecipeIngredient, from_ingredients, from_manual_macros
from .recommender import (
    DayRecommendation,
    Meal,
    family,
    flavor,
    meals_for,
    recommend_day,
    recommend_meal,
    role_of,
)

__all__ = [
    "MealPlan",
    "PlannedFood",
    "build_your_own",
    "DayLog",
    "LogBook",
    "Portion",
    "DayRecommendation",
    "Meal",
    "recommend_day",
    "recommend_meal",
    "role_of",
    "meals_for",
    "flavor",
    "family",
    "round_portions",
    "portions_macros",
    "Recipe",
    "RecipeIngredient",
    "from_ingredients",
    "from_manual_macros",
]
