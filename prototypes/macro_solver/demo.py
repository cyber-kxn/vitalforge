"""Runnable proof. `python demo.py` walks through the things the solver must do.

Each scenario prints what went in and what came out, so you can eyeball that the
macros land and the portions look sane.
"""

from __future__ import annotations

import numpy as np

from foods import SAMPLE_FOODS, pick
from model import MacroTargets, targets_from_calories
from solver import solve_lp, solve_lsq


def header(title: str) -> None:
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


def recommend_foods(targets: MacroTargets, db=SAMPLE_FOODS, k_protein=2):
    """Stand-in 'recommender': the APP picks the foods, then the SAME solver runs.

    Deliberately dumb - grab the densest protein sources, a starchy carb, a fat
    source, and a veg. The point of the prototype isn't a clever selector; it's
    that recommender == build-your-own with the food list chosen for you.
    """
    by_protein = sorted(db, key=lambda f: f.protein, reverse=True)
    by_carb = sorted(db, key=lambda f: f.carb, reverse=True)
    by_fat = sorted(db, key=lambda f: f.fat, reverse=True)
    chosen = {f.name: f for f in by_protein[:k_protein]}
    chosen[by_carb[0].name] = by_carb[0]
    chosen[by_fat[0].name] = by_fat[0]
    chosen["Broccoli"] = next(f for f in db if f.name == "Broccoli")
    return list(chosen.values())


def main() -> None:
    # ----------------------------------------------------------------- targets
    header("STEP 0  -  'calories + split' resolves to macro grams")
    targets = targets_from_calories(kcal=2400, protein_pct=35, carb_pct=40, fat_pct=25)
    print(f"  2400 kcal at 35/40/25 (P/C/F % of energy)  ->")
    print(f"    protein {targets.protein:.0f} g   carb {targets.carb:.0f} g   "
          f"fat {targets.fat:.0f} g")
    print(f"    (check: those grams = {targets.kcal:.0f} kcal - calories are derived)")

    # ------------------------------------------------- build-your-own (LSQ)
    header("SCENARIO 1  -  Build-your-own: you give the foods, solver finds grams")
    foods = pick("Chicken breast", "White rice (cooked)", "Olive oil", "Broccoli")
    print("  foods you chose: " + ", ".join(f.name for f in foods))
    sol = solve_lsq(foods, targets)
    print(sol.report())

    # ------------------------------------------- build-your-own with bounds
    header("SCENARIO 2  -  Same, but with real-world constraints")
    print("  rules: at least 200 g chicken, cap broccoli at 200 g (keep it realistic)")
    lower = [200, 0, 0, 0]
    upper = [1000, 1000, 1000, 200]
    sol = solve_lsq(foods, targets, lower=lower, upper=upper)
    print(sol.report())

    # --------------------------------------------------- recommender (LSQ)
    header("SCENARIO 3  -  Recommender: APP picks the foods, SAME solver runs")
    chosen = recommend_foods(targets)
    print("  app picked: " + ", ".join(f.name for f in chosen))
    sol = solve_lsq(chosen, targets)
    print(sol.report())

    # ------------------------------------------------- LSQ vs LP contrast
    header("SCENARIO 4  -  Two engines on the same plate: least-squares vs LP")
    foods = pick("Chicken breast", "Whey protein", "White rice (cooked)",
                 "Oats (dry)", "Olive oil", "Almonds", "Avocado", "Broccoli")
    print("  foods: " + ", ".join(f.name for f in foods))
    print("\n  -- bounded least-squares (spreads across the plate) --")
    print(solve_lsq(foods, targets).report())
    print("\n  -- linear program (compact, tends to use fewer foods) --")
    print(solve_lp(foods, targets, tol=0.05).report())

    # ------------------------------------------------- graceful infeasible
    header("SCENARIO 5  -  When the target can't be hit (the important case)")
    print("  ask for 200 g protein but only offer carby/fatty foods")
    hard = pick("White rice (cooked)", "Olive oil", "Banana", "Avocado")
    tough = MacroTargets(protein=200, carb=150, fat=70)
    print("\n  -- least-squares: returns the CLOSEST plan, never errors --")
    print(solve_lsq(hard, tough).report())
    print("\n  -- linear program: reports it cannot meet the +/-5% band --")
    lp = solve_lp(hard, tough, tol=0.05)
    print(lp.report())
    print(f"\n  feasible? {lp.feasible}  <- this is the graceful-degradation point: "
          "LSQ adapts, LP tells you it's impossible.")


if __name__ == "__main__":
    np.set_printoptions(suppress=True)
    main()
