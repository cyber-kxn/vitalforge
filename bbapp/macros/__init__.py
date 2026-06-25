"""The macro engine: the portion solver and the macro data model.

Canonical home for what prototypes/macro_solver proved. Re-exported here so the
rest of the app imports from one place: `from bbapp.macros import solve_lsq, ...`
"""

from .model import KCAL, Food, MacroTargets, targets_from_calories
from .solver import FEASIBLE_TOL, Solution, solve_lp, solve_lsq

__all__ = [
    "KCAL",
    "Food",
    "MacroTargets",
    "targets_from_calories",
    "FEASIBLE_TOL",
    "Solution",
    "solve_lp",
    "solve_lsq",
]
