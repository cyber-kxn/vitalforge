"""Tests for step 7 — the pillars feeding each other.

Run:  python -m bbapp.tests.test_connect
"""

from __future__ import annotations

from bbapp.connect import (
    targets_for_profile,
    theory_for_exercise,
    theory_for_targets,
)
from bbapp.foods import Pantry
from bbapp.planner import recommend_day
from bbapp.theory import TheoryHub
from bbapp.training import ExerciseLibrary
from bbapp.training.sources.freeexercisedb import FreeExerciseDbAdapter, SAMPLE_DATA

HUB = TheoryHub.from_default()
# Pin to the curated sample so the squat lookup is deterministic.
LIB = ExerciseLibrary([FreeExerciseDbAdapter(SAMPLE_DATA)])


def test_goal_shifts_calories_the_right_way():
    bw = 80.0
    cut = targets_for_profile(bw, "cut", hub=HUB).targets.kcal
    maintain = targets_for_profile(bw, "maintain", hub=HUB).targets.kcal
    bulk = targets_for_profile(bw, "bulk", hub=HUB).targets.kcal
    assert cut < maintain < bulk


def test_protein_and_rationale_track_the_profile():
    rx = targets_for_profile(80.0, "bulk", hub=HUB)
    assert abs(rx.targets.protein - 160.0) < 1e-6   # 2.0 g/kg * 80
    assert rx.targets.carb >= 0
    ids = {e.id for e in rx.rationale}
    assert "energy-balance" in ids and "protein-intake" in ids


def test_training_profile_targets_are_solvable_by_the_recommender():
    # the whole chain: profile -> macro targets -> a recommended day that lands close
    # (a meal-appropriate, synergy-constrained generator won't be macro-perfect).
    rx = targets_for_profile(80.0, "maintain", hub=HUB)
    rec = recommend_day(Pantry.from_default(), rx.targets, meals=3)
    assert rec.max_pct_error < 6.0, rec.report()


def test_invalid_goal_raises():
    try:
        targets_for_profile(80.0, "shred", hub=HUB)
    except ValueError:
        return
    raise AssertionError("expected ValueError for an unknown goal")


def test_theory_surfaces_for_a_compound_exercise():
    squat = LIB.lookup("back squat")           # compound
    ids = {e.id for e in theory_for_exercise(squat, HUB)}
    assert "compound-vs-isolation" in ids
    assert "progressive-overload" in ids


def test_theory_surfaces_for_macro_targets():
    rx = targets_for_profile(80.0, "cut", hub=HUB)
    ids = {e.id for e in theory_for_targets(rx.targets, HUB)}
    assert "protein-intake" in ids
    assert "energy-balance" in ids


def _run_all():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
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
