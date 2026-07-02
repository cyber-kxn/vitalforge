"""Tests for the SQLite-backed web store (persistence + multi-user isolation).

Run:  python -m bbapp.tests.test_web
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np

from bbapp.foods import Pantry
from bbapp.macros import MacroTargets
from bbapp.planner.log import DayLog, Portion
from bbapp.training import ExerciseLibrary, WorkoutLog
from bbapp.training.sources.freeexercisedb import FreeExerciseDbAdapter, SAMPLE_DATA
from bbapp.web.store import Store

LIB = ExerciseLibrary([FreeExerciseDbAdapter(SAMPLE_DATA)])
PANTRY = Pantry.from_usda()


def _fresh_store() -> Store:
    path = Path(tempfile.gettempdir()) / f"bbapp_test_{os.getpid()}.db"
    if path.exists():
        path.unlink()
    return Store(path)


def test_logbook_roundtrip_through_sqlite():
    store = _fresh_store()
    day = DayLog(
        date="2026-06-25",
        targets=MacroTargets(80, 90, 20),
        planned=[Portion.from_item(PANTRY.find("chicken breast"), 200),
                 Portion.from_item(PANTRY.find("rice white cooked"), 300)],
    )
    book = store.load_logbook()
    book.days["2026-06-25"] = day
    store.save_logbook(book)

    reloaded = store.load_logbook().days["2026-06-25"]
    assert len(reloaded.planned) == 2
    assert np.allclose(reloaded.planned_macros(), day.planned_macros(), atol=1e-6)
    assert (reloaded.targets.protein, reloaded.targets.carb, reloaded.targets.fat) == (80, 90, 20)


def test_eaten_portions_persist():
    store = _fresh_store()
    book = store.load_logbook()
    book.days["2026-06-25"] = DayLog(
        date="2026-06-25", targets=MacroTargets(80, 90, 20),
        planned=[Portion.from_item(PANTRY.find("chicken breast"), 200)],
    )
    book.eat_as_planned("2026-06-25")
    store.save_logbook(book)
    reloaded = store.load_logbook().days["2026-06-25"]
    assert np.allclose(reloaded.eaten_macros(), reloaded.planned_macros(), atol=1e-6)


def test_workouts_roundtrip_and_grouping():
    store = _fresh_store()
    wl = WorkoutLog(date="2026-06-25")
    wl.log_set(LIB.lookup("back squat"), 5, 140)
    wl.log_set(LIB.lookup("back squat"), 5, 140)
    wl.log_set(LIB.lookup("bench press"), 8, 80)
    store.save_workouts({"2026-06-25": wl})

    reloaded = store.load_workouts(LIB)["2026-06-25"]
    assert reloaded.total_volume == wl.total_volume
    assert len(reloaded.exercises) == 2          # squat sets grouped, bench separate
    assert len(reloaded.exercises[0].sets) == 2  # the two squat sets stayed together


def test_users_are_isolated():
    store = _fresh_store()
    alice = store.load_logbook("alice")
    alice.days["2026-06-25"] = DayLog(date="2026-06-25", targets=MacroTargets(100, 100, 30))
    store.save_logbook(alice, "alice")
    assert store.load_logbook("bob").days == {}            # bob sees nothing
    assert "2026-06-25" in store.load_logbook("alice").days  # alice keeps hers


def test_exercise_images_built_from_source_id():
    from bbapp.web.app import _exercise_images
    ex = LIB.lookup("bench press")           # a free-exercise-db (fedb) movement
    imgs = _exercise_images(ex)
    assert len(imgs) == 2                     # start + end position frames
    assert imgs[0].endswith(f"/{ex.source_id}/0.jpg")
    assert imgs[1].endswith(f"/{ex.source_id}/1.jpg")
    # a movement from an unknown source gets no diagram (graceful)
    from bbapp.training.schema import Exercise
    assert _exercise_images(Exercise(id="x:1", name="X", primary_muscles=())) == []


def test_theory_category_splits_nutrition_from_training():
    from bbapp.web.app import _theory_category
    assert _theory_category(["protein", "nutrition", "hypertrophy"]) == "nutrition"
    assert _theory_category(["calories", "bulk", "cut"]) == "nutrition"
    assert _theory_category(["training", "hypertrophy", "volume"]) == "training"
    assert _theory_category(["compound", "isolation"]) == "training"


def test_workout_endpoints_add_last_remove():
    """Add sets across days, fetch the prior session, then delete a set / exercise.
    Drives the real endpoint functions with the app's STORE pointed at a temp DB."""
    from bbapp.web import app as W
    orig = W.STORE
    W.STORE = _fresh_store()
    try:
        bench = W.LIB.lookup("bench press").id
        W.workout_set(W.WorkoutSetReq(date="2026-06-20", exercise_id=bench, reps=8, weight=60))
        W.workout_set(W.WorkoutSetReq(date="2026-06-20", exercise_id=bench, reps=8, weight=60))
        today = W.workout_set(W.WorkoutSetReq(date="2026-06-22", exercise_id=bench, reps=5, weight=70))
        assert today["exercises"][0]["sets"] == [{"reps": 5, "weight": 70}]

        # the "beat your logbook" reference = the most recent day strictly before
        last = W.exercise_last(bench, before="2026-06-22")
        assert last["exists"] and last["date"] == "2026-06-20" and len(last["sets"]) == 2
        assert W.exercise_last(bench, before="2026-06-20")["exists"] is False  # nothing earlier

        # drop one of the two sets on the 20th -> one remains
        d = W.workout_remove_set(W.RemoveSetReq(date="2026-06-20", exercise_id=bench, index=0))
        assert len(d["exercises"][0]["sets"]) == 1
        # remove the whole exercise on the 22nd -> that day is now empty
        d2 = W.workout_remove_exercise(W.RemoveExerciseReq(date="2026-06-22", exercise_id=bench))
        assert d2["exists"] is False
    finally:
        W.STORE = orig


def test_exercise_endpoint_carries_diagram_and_theory():
    from bbapp.web import app as W
    detail = W.exercise(id=W.LIB.lookup("bench press").id)
    assert len(detail["images"]) == 2                 # start/end diagram frames
    assert detail["theory"] and "category" in detail["theory"][0]  # in-context "why"


def test_short_name_keeps_cut_species_and_cooking_method():
    """The old _short() cut at the first comma, so 'Fish, tuna, ...' and 'Fish,
    salmon, ...' both displayed as bare 'Fish', and chicken breast vs thigh were
    indistinguishable. The fixed version must keep the disambiguating detail."""
    from bbapp.web.app import _short

    tuna = _short("Fish, tuna, light, canned in water, drained solids")
    salmon = _short("Fish, salmon, Atlantic, farmed, cooked, dry heat")
    assert tuna != salmon, "different fish species must not collapse to the same name"
    assert "tuna" in tuna.lower() and "salmon" in salmon.lower()
    assert "canned" in tuna.lower()                   # cooking/prep method survives
    # "dry heat" is USDA lab jargon, not how anyone talks about cooking, and their
    # data doesn't actually distinguish grill/oven/air-fryer — translate to the
    # honest non-overclaiming equivalent instead of leaving the raw term or
    # inventing a specific method the source doesn't support.
    assert "dry heat" not in salmon.lower()
    assert "baked" in salmon.lower() or "grilled" in salmon.lower()

    rice = _short("Rice, white, long-grain, regular, enriched, cooked")
    assert "enriched" not in rice.lower(), "fortification jargon carries no macro info"

    chicken = _short("Chicken, broilers or fryers, breast, meat only, cooked, roasted")
    assert "breast" in chicken.lower() and "roasted" in chicken.lower()
    assert "broilers" not in chicken.lower()           # pure taxonomy jargon, dropped

    beef = _short("Beef, ground, 90% lean meat / 10% fat, patty, cooked, pan-broiled")
    assert "ground" in beef.lower() and "pan-broiled" in beef.lower()

    # foods with nothing to add (no commas, already a clean name) pass through
    assert _short("Oats") == "Oats"
    assert _short("Bananas, raw") == "Bananas, raw"


def test_remove_eaten_entry():
    """Un-log a fat-fingered portion: removes exactly the indexed entry, and
    out-of-range indices are a clean 400 (not a crash)."""
    from fastapi import HTTPException
    from bbapp.web import app as W

    orig = W.STORE
    W.STORE = _fresh_store()
    try:
        chicken = W.CATALOG.search("chicken breast", limit=1)[0]
        W.log_plan(W.LogPlanReq(date="2026-06-23", foods=[], protein=100, carb=100, fat=30))
        W.log_eat(W.EatReq(date="2026-06-23", food_id=chicken.id, grams=500))  # oops
        W.log_eat(W.EatReq(date="2026-06-23", food_id=chicken.id, grams=150))
        day = W.remove_eaten(W.RemoveEatenReq(date="2026-06-23", index=0))
        assert [f["grams"] for f in day["eaten_foods"]] == [150]
        try:
            W.remove_eaten(W.RemoveEatenReq(date="2026-06-23", index=5))
        except HTTPException as e:
            assert e.status_code == 400
        else:
            raise AssertionError("out-of-range index should 400")
    finally:
        W.STORE = orig


def test_exercise_history_lists_recent_sessions():
    from bbapp.web import app as W

    orig = W.STORE
    W.STORE = _fresh_store()
    try:
        bench = W.LIB.lookup("bench press").id
        for date, weight in (("2026-06-10", 60), ("2026-06-12", 62.5), ("2026-06-14", 65)):
            W.workout_set(W.WorkoutSetReq(date=date, exercise_id=bench, reps=8, weight=weight))
            W.workout_set(W.WorkoutSetReq(date=date, exercise_id=bench, reps=6, weight=weight + 5))
        hist = W.exercise_history(bench, before="2026-06-15", limit=2)
        assert [h["date"] for h in hist] == ["2026-06-14", "2026-06-12"]  # newest first
        assert hist[0]["top"] == {"reps": 6, "weight": 70}                # heaviest set
        assert len(hist[0]["sets"]) == 2
        assert W.exercise_history(bench, before="2026-06-10") == []       # nothing earlier
    finally:
        W.STORE = orig


def test_pwa_assets_are_complete_and_consistent():
    """The PWA contract: a valid manifest, real PNG icons at the declared paths,
    a root-scoped service worker that never caches /api, and an index.html that
    links it all up. Breaking any of these silently breaks Android install."""
    import json as _json

    static = Path(__file__).parent.parent / "web" / "static"

    manifest = _json.loads((static / "manifest.json").read_text(encoding="utf-8"))
    for field in ("name", "start_url", "display", "icons", "theme_color", "background_color"):
        assert field in manifest, f"manifest missing {field!r}"
    assert manifest["display"] == "standalone"
    sizes = {icon["sizes"] for icon in manifest["icons"]}
    assert {"192x192", "512x512"} <= sizes
    assert any(icon.get("purpose") == "maskable" for icon in manifest["icons"])
    for icon in manifest["icons"]:
        # declared as /static/<rel>; the file must exist and actually be a PNG
        path = static / icon["src"].removeprefix("/static/")
        assert path.exists(), f"declared icon missing: {icon['src']}"
        assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f"not a PNG: {icon['src']}"

    sw = (static / "sw.js").read_text(encoding="utf-8")
    assert "VERSION" in sw, "service worker needs a bumpable cache version"
    assert "/api/" in sw and "return" in sw, "service worker must skip /api requests"

    html = (static / "index.html").read_text(encoding="utf-8")
    assert 'rel="manifest"' in html
    assert "serviceWorker" in html and "register('/sw.js')" in html
    assert 'name="theme-color"' in html


def test_eat_as_planned_is_additive_and_idempotent():
    """Regression: eat_as_planned used to REPLACE the eaten list with the plan,
    erasing separately-logged items (e.g. a snack). It must add only what's
    missing, keep extras, and be safe to call twice."""
    from bbapp.web import app as W

    orig = W.STORE
    W.STORE = _fresh_store()
    try:
        chicken = W.CATALOG.search("chicken breast", limit=1)[0]
        rice = W.CATALOG.search("rice white cooked", limit=1)[0]
        W.log_plan(W.LogPlanReq(date="2026-06-22",
                                foods=[{"food_id": chicken.id, "grams": 200},
                                       {"food_id": rice.id, "grams": 250}],
                                protein=120, carb=200, fat=50))
        W.log_eat(W.EatReq(date="2026-06-22", food_id=chicken.id, grams=50))  # extra snack
        day = W.eat_as_planned(W.DateReq(date="2026-06-22"))
        grams = sorted(f["grams"] for f in day["eaten_foods"])
        assert grams == [50, 200, 250], grams          # snack kept + both planned added
        day = W.eat_as_planned(W.DateReq(date="2026-06-22"))   # second click: no-op
        assert sorted(f["grams"] for f in day["eaten_foods"]) == [50, 200, 250]
    finally:
        W.STORE = orig


def test_replan_preserves_eaten():
    """Regression: /api/log/plan used to build a fresh DayLog, so replanning a
    day (regenerated suggestions now save themselves as the plan) silently
    erased everything already eaten that day."""
    from bbapp.web import app as W

    orig = W.STORE
    W.STORE = _fresh_store()
    try:
        chicken = W.CATALOG.search("chicken breast", limit=1)[0]
        W.log_plan(W.LogPlanReq(date="2026-06-21", foods=[{"food_id": chicken.id, "grams": 100}],
                                protein=100, carb=100, fat=30))
        W.log_eat(W.EatReq(date="2026-06-21", food_id=chicken.id, grams=150))
        day = W.log_plan(W.LogPlanReq(date="2026-06-21", foods=[{"food_id": chicken.id, "grams": 200}],
                                      protein=120, carb=90, fat=40))
        assert day["eaten_foods"] and day["eaten_foods"][0]["grams"] == 150  # eaten survived
        assert day["planned_foods"][0]["grams"] == 200                       # plan replaced
        assert day["target"]["protein"] == 120                               # targets replaced
    finally:
        W.STORE = orig


def test_recipe_roundtrips_through_sqlite():
    from bbapp.planner.recipe import from_ingredients, from_manual_macros

    store = _fresh_store()
    chicken = PANTRY.find("chicken breast")
    auto = from_ingredients("Chicken Bowl", [(chicken, 200.0)], ["Cook the chicken."],
                            recipe_id="recipe:rt1")
    manual = from_manual_macros("Shake", ["whey", "milk"], [],
                                protein=30, carb=10, fat=5, serving_grams=300,
                                recipe_id="recipe:rt2")
    store.save_recipe(auto)
    store.save_recipe(manual)

    loaded = {r.id: r for r in store.load_recipes()}
    assert set(loaded) == {"recipe:rt1", "recipe:rt2"}
    assert loaded["recipe:rt1"].ingredients[0].food_id == chicken.id
    assert loaded["recipe:rt1"].instructions == ("Cook the chicken.",)
    assert loaded["recipe:rt2"].total_grams == 300.0
    assert loaded["recipe:rt2"].kcal == 4 * 30 + 4 * 10 + 9 * 5

    store.delete_recipe("recipe:rt1")
    assert {r.id for r in store.load_recipes()} == {"recipe:rt2"}


def test_recipe_endpoints_create_and_become_a_loggable_food():
    """A created recipe must (1) persist, (2) immediately show up in the live
    catalog's search (so it can be logged like any food), and (3) actually be
    loggable via the existing /api/log/eat — no special-casing needed there."""
    from bbapp.web import app as W

    orig_store = W.STORE
    W.STORE = _fresh_store()
    created_ids = []
    try:
        chicken = W.CATALOG.search("chicken breast", limit=1)[0]
        auto_req = W.CreateRecipeReq(
            name="Test Chicken Rice Bowl", instructions=["Cook.", "Serve."],
            mode="auto", ingredients=[W.RecipeIngredientReq(food_id=chicken.id, grams=200.0)],
        )
        created = W.create_recipe(auto_req)
        created_ids.append(created["id"])
        assert created["total_grams"] == 200
        assert created["ingredients"][0]["food_id"] == chicken.id

        # it's immediately searchable in the shared CATALOG
        hits = W.CATALOG.search("Test Chicken Rice Bowl")
        assert any(h.id == created["id"] for h in hits)
        assert W.CATALOG.get(created["id"]).recommendable is False

        manual_req = W.CreateRecipeReq(
            name="Test Manual Shake", mode="manual", ingredient_names=["whey", "oat milk"],
            protein=40, carb=15, fat=5, serving_grams=350,
        )
        manual = W.create_recipe(manual_req)
        created_ids.append(manual["id"])
        assert manual["totals"]["protein"] == 40                            # the whole 350g batch
        assert abs(manual["per100"]["protein"] - 40 / 350 * 100) < 1.0      # per-100g conversion

        listed = {r["id"] for r in W.list_recipes()}
        assert {created["id"], manual["id"]} <= listed
        assert W.get_recipe(created["id"])["name"] == "Test Chicken Rice Bowl"

        # logging it works through the existing food-logging endpoint, unchanged
        day = W.log_plan(W.LogPlanReq(date="2026-06-20", foods=[], protein=100, carb=100, fat=30))
        eaten = W.log_eat(W.EatReq(date="2026-06-20", food_id=created["id"], grams=200))
        assert any(f["short"].startswith("Test Chicken") for f in eaten["eaten_foods"])

        W.delete_recipe(manual["id"])
        created_ids.remove(manual["id"])
        assert manual["id"] not in {r["id"] for r in W.list_recipes()}
        assert manual["id"] not in {f.id for f in W.CATALOG.all()}
    finally:
        for rid in created_ids:
            W.CATALOG.remove_item(rid)
        W.STORE = orig_store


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
