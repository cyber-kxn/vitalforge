"""Assertions that prove the engine does what step 1 needs. Run with pytest,
or just `python test_solver.py` (self-runs without pytest installed)."""

from __future__ import annotations

import numpy as np

from foods import pick
from model import Food, MacroTargets, targets_from_calories
from solver import FEASIBLE_TOL, solve_lp, solve_lsq

# A target the sample foods can comfortably reach.
TARGET = MacroTargets(protein=180, carb=220, fat=70)
# Foods that span all three macros, so an exact-ish hit exists.
SPAN = pick("Chicken breast", "Whey protein", "White rice (cooked)",
            "Oats (dry)", "Olive oil", "Almonds", "Broccoli")


def test_calories_are_derived_from_macros():
    t = targets_from_calories(2400, 35, 40, 25)
    assert abs(t.kcal - 2400) < 1.0
    # split adds back up to the requested energy fractions
    assert abs(t.protein * 4 - 0.35 * 2400) < 1.0
    assert abs(t.fat * 9 - 0.25 * 2400) < 1.0


def test_split_must_sum_to_100():
    try:
        targets_from_calories(2400, 35, 40, 40)  # = 115%
    except ValueError:
        return
    raise AssertionError("expected ValueError for a split that doesn't sum to ~100")


def test_lsq_hits_a_feasible_target():
    # A truly feasible target should land inside the same tolerance the solver
    # uses to call a plan 'feasible' — keep the two linked, not two stray 2.0s.
    sol = solve_lsq(SPAN, TARGET)
    assert sol.max_pct_error < FEASIBLE_TOL * 100, sol.report()


def test_grams_are_nonnegative():
    sol = solve_lsq(SPAN, TARGET)
    assert np.all(sol.grams >= -1e-9)


def test_bounds_are_respected():
    foods = pick("Chicken breast", "White rice (cooked)", "Olive oil", "Broccoli")
    lower = [150, 0, 0, 0]
    upper = [1000, 1000, 15, 1000]
    sol = solve_lsq(foods, TARGET, lower=lower, upper=upper)
    assert sol.grams[0] >= 150 - 1e-6, "minimum chicken not honoured"
    assert sol.grams[2] <= 15 + 1e-6, "olive-oil cap not honoured"


def test_recommender_path_uses_the_same_engine_and_hits():
    # 'app-picked' foods -> identical solver call -> should still land the target.
    # (A carb-dense source is included so the target is actually reachable —
    # food selection is the recommender's job; the solver just hits what it's given.)
    chosen = pick("Chicken breast", "Whey protein", "Oats (dry)",
                  "Olive oil", "Broccoli")
    sol = solve_lsq(chosen, TARGET)
    assert sol.max_pct_error < 3.0, sol.report()


def test_lp_feasible_stays_within_tolerance():
    sol = solve_lp(SPAN, TARGET, tol=0.05)
    assert sol.feasible
    assert sol.max_pct_error <= 5.0 + 1e-6, sol.report()


def test_lsq_degrades_gracefully_when_infeasible():
    # Demand lots of protein from carby/fatty foods: cannot be hit...
    hard = pick("White rice (cooked)", "Olive oil", "Banana", "Avocado")
    tough = MacroTargets(protein=200, carb=150, fat=70)
    sol = solve_lsq(hard, tough)            # ...but must NOT raise
    assert sol.max_pct_error > 10.0         # genuinely far off
    assert np.all(sol.grams >= -1e-9)       # still a valid plan


def test_lp_flags_infeasible_when_band_unreachable():
    hard = pick("White rice (cooked)", "Olive oil", "Banana", "Avocado")
    tough = MacroTargets(protein=200, carb=150, fat=70)
    sol = solve_lp(hard, tough, tol=0.05)
    assert sol.feasible is False


def test_zero_carb_target_is_not_crowded_out():
    # Keto: carb target is 0, and the only protein source (whey) carries carbs.
    # The zero-carb weight must not crater protein — the pre-fix weighting drove
    # protein down to chase carb=0. Also: the error metric must stay finite.
    keto = targets_from_calories(1050, protein_pct=57, carb_pct=0, fat_pct=43)
    sol = solve_lsq(pick("Whey protein", "Olive oil"), keto)
    assert np.isfinite(sol.max_pct_error), "zero target produced NaN error"
    protein_err = abs(sol.achieved[0] - keto.protein) / keto.protein
    assert protein_err < 0.10, sol.report()


def test_feasible_flag_tracks_actual_fit():
    # feasible must mean 'hit the target', the SAME for both engines.
    assert solve_lsq(SPAN, TARGET).feasible is True
    hard = pick("White rice (cooked)", "Olive oil", "Banana", "Avocado")
    tough = MacroTargets(protein=200, carb=150, fat=70)
    assert solve_lsq(hard, tough).feasible is False


def test_empty_food_list_raises():
    try:
        solve_lsq([], TARGET)
    except ValueError:
        return
    raise AssertionError("expected ValueError for empty food list")


def test_mismatched_bounds_raise():
    foods = pick("Chicken breast", "White rice (cooked)")
    try:
        solve_lsq(foods, TARGET, lower=[0, 0, 0])  # 3 bounds, 2 foods
    except ValueError:
        return
    raise AssertionError("expected ValueError for mismatched lower bounds")


def test_bad_macro_priority_raises():
    try:
        solve_lsq(SPAN, TARGET, macro_priority=[1, 1])  # must be 3 (P/C/F)
    except ValueError:
        return
    raise AssertionError("expected ValueError for wrong-length macro_priority")


def test_food_rejects_nonpositive_serving():
    try:
        Food("bad", 10, 10, 10, typical_serving=0)
    except ValueError:
        return
    raise AssertionError("expected ValueError for typical_serving=0")


def test_inverted_bounds_raise():
    foods = pick("Chicken breast", "White rice (cooked)")
    try:
        solve_lsq(foods, TARGET, lower=[200, 0], upper=[100, 1000])  # food 0: lb>ub
    except ValueError:
        return
    raise AssertionError("expected ValueError for lower > upper")


def test_bound_note_counts_only_binding_caps():
    from solver import _bound_note

    grams = np.array([1000.0, 0.0, 150.0, 500.0])
    lb = np.array([0.0, 0.0, 150.0, 0.0])
    ub = np.array([1000.0, 0.0, 150.0, 1000.0])
    # 0: pushed to a positive cap (counts) | 1: toggled off, ub=0 (ignore)
    # 2: pinned by caller, lb==ub (ignore) | 3: well under its cap (ignore)
    assert _bound_note(grams, lb, ub) == "; 1 food(s) at their gram cap"


def test_calories_rejects_negative_pct():
    try:
        targets_from_calories(2000, protein_pct=-10, carb_pct=50, fat_pct=60)
    except ValueError:
        return
    raise AssertionError("expected ValueError for negative percentage")


def _run_all():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for t in tests:
        try:
            t()
        except AssertionError as e:
            print(f"FAIL  {t.__name__}\n      {e}")
        except Exception as e:  # noqa: BLE001
            print(f"ERROR {t.__name__}: {type(e).__name__}: {e}")
        else:
            print(f"ok    {t.__name__}")
            passed += 1
    print(f"\n{passed}/{len(tests)} passed")
    return passed == len(tests)


if __name__ == "__main__":
    raise SystemExit(0 if _run_all() else 1)
