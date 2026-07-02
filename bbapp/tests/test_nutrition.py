"""Tests for nutrition step 2: USDA adapter, pantry, build-your-own, logging.

Run:  python -m bbapp.tests.test_nutrition     (self-runs; also pytest-compatible)
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np

from bbapp.foods import Pantry
from bbapp.foods.schema import FoodItem
from bbapp.foods.sources import OffAdapter, UsdaAdapter
from bbapp.foods.sources.off import SAMPLE_DATA as OFF_SAMPLE
from bbapp.foods.sources.usda import SAMPLE_DATA as USDA_SAMPLE
from bbapp.macros import FEASIBLE_TOL, MacroTargets, targets_from_calories
from bbapp.planner import (
    LogBook,
    build_your_own,
    family,
    flavor,
    meals_for,
    portions_macros,
    recommend_day,
    role_of,
    round_portions,
)

PANTRY = Pantry.from_usda()
TARGETS = targets_from_calories(2400, protein_pct=35, carb_pct=40, fat_pct=25)


# -- adapter / schema -------------------------------------------------------
def test_adapter_loads_and_normalises():
    items = UsdaAdapter(USDA_SAMPLE).load()
    assert len(items) >= 10, "expected a meaningful bundled sample"
    for it in items:
        assert it.id.startswith("usda:")
        assert it.protein >= 0 and it.carb >= 0 and it.fat >= 0
        assert it.kcal > 0
        assert it.typical_serving_g > 0


def test_chicken_maps_to_sane_macros():
    # The nutrient-id mapping must land protein high, carb ~0 for chicken breast.
    chicken = PANTRY.find("chicken breast")
    assert chicken.protein > 20, chicken
    assert chicken.carb < 5, chicken
    assert chicken.fat < 15, chicken


def test_ids_are_unique():
    ids = [it.id for it in PANTRY.all()]
    assert len(ids) == len(set(ids))


def test_to_solver_food_preserves_macros():
    item = PANTRY.find("olive oil")
    f = item.to_solver_food()
    assert (f.protein, f.carb, f.fat) == (item.protein, item.carb, item.fat)
    assert f.typical_serving == item.typical_serving_g


# -- pantry search / toggle -------------------------------------------------
def test_search_finds_by_name():
    assert any("rice" in it.name.lower() for it in PANTRY.search("rice"))
    assert PANTRY.search("") == []  # empty query -> no guesses


def test_toggle_excludes_from_enabled_only():
    item = PANTRY.find("broccoli")
    assert PANTRY.is_enabled(item.id)
    PANTRY.disable(item.id)
    try:
        assert item.id not in {h.id for h in PANTRY.search("broccoli", enabled_only=True)}
        assert any(h.id == item.id for h in PANTRY.search("broccoli"))  # still found w/o filter
    finally:
        PANTRY.enable(item.id)
    assert PANTRY.is_enabled(item.id)


# -- build-your-own (the solver, via real foods) ----------------------------
def test_build_your_own_hits_target():
    picks = [PANTRY.find(q) for q in
             ("chicken breast", "rice white cooked", "olive oil", "broccoli")]
    plan = build_your_own(picks, TARGETS)
    assert plan.feasible, plan.report()
    assert plan.max_pct_error < FEASIBLE_TOL * 100, plan.report()


def test_build_your_own_respects_bounds():
    picks = [PANTRY.find(q) for q in
             ("chicken breast", "rice white cooked", "olive oil", "broccoli")]
    # cap olive oil (index 2) at 10 g
    plan = build_your_own(picks, TARGETS, upper=[1000, 1000, 10, 1000])
    assert plan.foods[2].grams <= 10 + 1e-6


# -- logging ----------------------------------------------------------------
def _plan():
    picks = [PANTRY.find(q) for q in
             ("chicken breast", "rice white cooked", "olive oil", "broccoli")]
    return build_your_own(picks, TARGETS)


def test_eat_as_planned_matches_plan():
    book = LogBook()
    book.record_plan(_plan(), "2026-06-25")
    book.eat_as_planned("2026-06-25")
    day = book.days["2026-06-25"]
    assert np.allclose(day.eaten_macros(), day.planned_macros(), atol=1e-6)


def test_eating_extra_increases_eaten_macros():
    book = LogBook()
    book.record_plan(_plan(), "2026-06-25")
    book.eat_as_planned("2026-06-25")
    base = book.days["2026-06-25"].eaten_kcal()
    book.eat("2026-06-25", PANTRY.find("peanut butter"), 40)
    assert book.days["2026-06-25"].eaten_kcal() > base


def test_eat_before_plan_raises():
    book = LogBook()
    try:
        book.eat("2026-06-25", PANTRY.find("broccoli"), 100)
    except KeyError:
        return
    raise AssertionError("expected KeyError eating before a plan is recorded")


def test_logbook_save_load_roundtrip():
    book = LogBook()
    book.record_plan(_plan(), "2026-06-25")
    book.eat_as_planned("2026-06-25")
    before = book.days["2026-06-25"].eaten_macros()
    path = Path(tempfile.gettempdir()) / "bbapp_test_log.json"
    book.save(path)
    after = LogBook.load(path).days["2026-06-25"].eaten_macros()
    assert np.allclose(before, after, atol=1e-6)


# -- second source: Open Food Facts (step 4) --------------------------------
def test_off_adapter_loads_and_normalises():
    items = OffAdapter().load()
    assert len(items) >= 5
    for it in items:
        assert it.id.startswith("off:")
        assert it.source == "off"
        assert it.kcal > 0
        assert it.protein >= 0 and it.carb >= 0 and it.fat >= 0


def test_off_parses_serving_size():
    whey = next(it for it in OffAdapter(OFF_SAMPLE).load() if "whey" in it.name.lower())
    assert whey.typical_serving_g == 31.0  # from "31 g"
    assert whey.protein > 50               # protein powder


def test_pantry_merges_sources_and_marks_recommendable():
    merged = Pantry.from_default()
    assert {it.source for it in merged.all()} == {"usda", "off"}
    # curated recommendable staples are a (non-empty) subset of the full catalog
    rec = merged.recommendable()
    assert 0 < len(rec) <= len(merged)
    assert all(it.recommendable for it in rec)
    # a branded item is searchable in the full catalog
    assert any(it.source == "off" for it in merged.search("protein"))


# -- recommender (step 3: app picks the foods, same solver) -----------------
def test_role_classification():
    assert role_of(PANTRY.find("chicken breast")) == "protein"
    assert role_of(PANTRY.find("rice white cooked")) == "carb"
    assert role_of(PANTRY.find("olive oil")) == "fat"
    assert role_of(PANTRY.find("broccoli")) == "veg"


def test_recommender_hits_daily_target():
    rec = recommend_day(PANTRY, TARGETS, meals=3)
    assert len(rec.meals) == 3
    assert rec.feasible, rec.report()
    assert rec.max_pct_error < FEASIBLE_TOL * 100, rec.report()


def test_recommender_labels_by_meal_count():
    assert [m.label for m in recommend_day(PANTRY, TARGETS, meals=3).meals] \
        == ["Breakfast", "Lunch", "Dinner"]
    assert [m.label for m in recommend_day(PANTRY, TARGETS, meals=2).meals] \
        == ["Lunch", "Dinner"]


def test_recommender_varies_foods_across_meals():
    rec = recommend_day(PANTRY, TARGETS, meals=3)
    proteins = []
    for meal in rec.meals:
        proteins += [pf.item.id for pf in meal.plan.foods if role_of(pf.item) == "protein"]
    assert len(set(proteins)) >= 2, "recommender repeated the same protein every meal"


def _plan_ids(rec):
    return [pf.item.id for meal in rec.meals for pf in meal.plan.foods]


def test_recommender_seed_makes_regenerate_reproducible_and_variable():
    # No seed = deterministic (same plate twice); same seed = reproducible.
    assert _plan_ids(recommend_day(PANTRY, TARGETS, meals=3)) \
        == _plan_ids(recommend_day(PANTRY, TARGETS, meals=3))
    assert _plan_ids(recommend_day(PANTRY, TARGETS, meals=3, seed=7)) \
        == _plan_ids(recommend_day(PANTRY, TARGETS, meals=3, seed=7))
    # Across many seeds at least one plate differs from the deterministic one,
    # and every seeded plate still hits the target (variety must not break macros).
    base = _plan_ids(recommend_day(PANTRY, TARGETS, meals=3))
    plates = [recommend_day(PANTRY, TARGETS, meals=3, seed=s) for s in range(8)]
    assert any(_plan_ids(p) != base for p in plates), "seeding never changed the plan"
    assert all(p.max_pct_error < FEASIBLE_TOL * 100 for p in plates), "a varied plan missed target"


def test_recommend_meal_rebuilds_a_single_slot():
    from bbapp.planner import recommend_meal
    breakfast = recommend_meal(PANTRY, TARGETS, meals=3, index=0, seed=1)
    assert breakfast.label == "Breakfast"
    assert breakfast.plan.feasible, "a regenerated meal must still be solvable"
    # the per-meal endpoint depends on a seed being reproducible
    again = recommend_meal(PANTRY, TARGETS, meals=3, index=0, seed=1)
    assert [pf.item.id for pf in breakfast.plan.foods] \
        == [pf.item.id for pf in again.plan.foods]
    assert recommend_meal(PANTRY, TARGETS, meals=3, index=2).label == "Dinner"  # slot label
    try:
        recommend_meal(PANTRY, TARGETS, meals=3, index=5)
    except ValueError:
        pass
    else:
        raise AssertionError("index 5 of a 3-meal day should raise")


def test_recommender_respects_toggles():
    chicken = PANTRY.find("chicken breast")
    PANTRY.disable(chicken.id)
    try:
        rec = recommend_day(PANTRY, TARGETS, meals=3)
        used = {pf.item.id for meal in rec.meals for pf in meal.plan.foods}
        assert chicken.id not in used, "disabled food still recommended"
    finally:
        PANTRY.enable(chicken.id)


# -- realism pass: role minimums, rounding, per-meal weighting --------------
def test_recommender_enforces_role_minimums():
    rec = recommend_day(PANTRY, TARGETS, meals=3)
    # where a veg IS on the plate (lunch/dinner), it's a real serving, not a token.
    for meal in rec.meals:
        veg = [pf for pf in meal.plan.foods if role_of(pf.item) == "veg" and pf.grams > 0]
        assert all(pf.grams >= 80 - 1e-6 for pf in veg), meal.plan.report()
    assert rec.feasible, rec.report()


def test_meals_for_classification():
    # the heuristic that keeps meals realistic
    assert "breakfast" not in meals_for(PANTRY.find("broccoli"))
    assert "breakfast" in meals_for(PANTRY.find("oats"))
    assert {"lunch", "dinner"} <= meals_for(PANTRY.find("chicken breast"))


def test_breakfast_has_no_vegetable():
    # the exact complaint: no broccoli (or any veg) as a breakfast side.
    breakfast = recommend_day(PANTRY, TARGETS, meals=3).meals[0]
    assert breakfast.label == "Breakfast"
    veg = [pf.item.name for pf in breakfast.plan.used() if role_of(pf.item) == "veg"]
    assert veg == [], f"breakfast should have no veg, got {veg}"


def test_breakfast_foods_suit_breakfast():
    breakfast = recommend_day(PANTRY, TARGETS, meals=3).meals[0]
    for pf in breakfast.plan.used():
        assert "breakfast" in meals_for(pf.item), f"{pf.item.name} isn't a breakfast food"


# -- synergy: flavor / family / pairing -------------------------------------
def test_flavor_and_family_classification():
    assert flavor(PANTRY.find("banana")) == "sweet"
    assert flavor(PANTRY.find("chicken breast")) == "savory"
    assert flavor(PANTRY.find("oats")) == "neutral"
    # regression: the word "sweet" must not ban sweet potato from savory dinners
    assert flavor(PANTRY.find("sweet potato")) == "savory"
    assert family(PANTRY.find("salmon")) == "fish"
    assert family(PANTRY.find("rice white cooked")) == "grain"
    assert family(PANTRY.find("broccoli")) == "vegetable"
    assert family(PANTRY.find("peanut butter")) == "nut"


def test_recommender_stays_accurate_for_small_users_and_many_meals():
    """Regression: fixed role floors used to dominate small meals — a 60 kg user
    on 5 meals got a day 32% over on protein (the 40 g whey floor alone exceeded
    a snack's entire protein share; floors can only push UP). `_lower_bounds`
    now caps each floor to a share of the meal's own macro target."""
    from bbapp.connect import targets_for_profile
    cat = Pantry.from_default()
    for bw in (60.0, 82.0, 100.0):
        for goal in ("cut", "maintain", "bulk"):
            for meals in (3, 4, 5):
                rx = targets_for_profile(bw, goal, "moderate")
                rec = recommend_day(cat, rx.targets, meals=meals)
                # measured worst after the floor-cap + sweet-potato fixes: 5.6%
                assert rec.max_pct_error < 6.5, (
                    f"bw{bw} {goal} meals={meals}: {rec.max_pct_error:.1f}%\n"
                    + rec.report()
                )


def test_recommendable_set_has_cut_and_species_variety():
    """Kane's complaint: the curated recommendable list used to have exactly one
    chicken cut and only two fish species, so 'is that breast or thigh, cod or
    salmon' had only one real answer either way. Lock in the wider variety."""
    cat = Pantry.from_default()
    names = {it.name.lower() for it in cat.recommendable()}

    def has(*words):
        return [n for n in names if all(w in n for w in words)]

    chicken_cuts = [has("chicken", "breast"), has("chicken", "thigh")]
    assert all(chicken_cuts), "expected both chicken breast and thigh as recommendable"

    fish_species = [has("salmon"), has("tuna"), has("cod"), has("tilapia")]
    assert all(fish_species), "expected salmon, tuna, cod and tilapia all present"

    assert has("turkey", "breast"), "expected a lean turkey option"
    assert has("pork", "tenderloin"), "expected a lean pork option"
    assert has("shrimp"), "expected a lean seafood option"

    # distinct entries must carry distinct macros (not the same food twice) —
    # searched within recommendable specifically; the full catalog has enough
    # similarly-named branded items that a catalog-wide find() isn't reliable here.
    rec = cat.recommendable()
    breast = next(it for it in rec if "breast" in it.name.lower() and "chicken" in it.name.lower())
    thigh = next(it for it in rec if "thigh" in it.name.lower() and "chicken" in it.name.lower())
    assert breast.id != thigh.id
    assert abs(breast.fat - thigh.fat) > 1.0, "breast and thigh should differ in fat"


def test_recommender_uses_recommendable_and_one_main_per_meal():
    cat = Pantry.from_default()                       # full catalog (USDA + OFF)
    rec_ids = {it.id for it in cat.recommendable()}
    mains = {"poultry", "fish", "red_meat", "egg"}
    rec = recommend_day(cat, TARGETS, meals=4)
    for meal in rec.meals:
        used = meal.plan.used()
        assert all(pf.item.id in rec_ids for pf in used), "non-recommendable food picked"
        # no two competing mains on one plate (e.g. chicken + salmon)
        assert sum(family(pf.item) in mains for pf in used) <= 1, meal.plan.report()
    # a constrained generator trades a little per-meal precision for realism;
    # the day as a whole should still land close.
    assert rec.max_pct_error < 6.0, rec.report()


def test_savory_dinner_has_no_sweet_food():
    dinner = recommend_day(Pantry.from_default(), TARGETS, meals=3).meals[-1]
    assert dinner.label == "Dinner"
    assert not any(flavor(pf.item) == "sweet" for pf in dinner.plan.used()), dinner.plan.report()


def test_per_meal_weights_shift_meal_size():
    rec = recommend_day(PANTRY, TARGETS, meals=3, weights=[1, 1, 2])  # bigger dinner
    kcals = [m.plan.achieved_kcal for m in rec.meals]
    assert kcals[2] > kcals[0] * 1.5, kcals


def test_round_portions_to_increment_barely_moves_macros():
    picks = [PANTRY.find(q) for q in
             ("chicken breast", "rice white cooked", "olive oil", "broccoli")]
    plan = build_your_own(picks, TARGETS)
    rounded = round_portions(plan.used(), increment=5.0)
    assert all(abs(pf.grams % 5) < 1e-6 for pf in rounded)
    drift = np.max(np.abs(portions_macros(rounded) - plan.achieved))
    assert drift < 5.0, f"rounding moved a macro by {drift:.1f} g"


def test_round_portions_to_whole_units():
    egg = PANTRY.find("egg")
    plan = build_your_own([egg, PANTRY.find("rice white cooked")],
                          MacroTargets(protein=40, carb=60, fat=20))
    rounded = round_portions(plan.used(), unit_grams={egg.id: 50.0})
    egg_portion = next(pf for pf in rounded if pf.item.id == egg.id)
    assert abs(egg_portion.grams % 50) < 1e-6, egg_portion.grams  # whole eggs only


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
