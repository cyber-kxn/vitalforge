"""Tests for user-created recipes (bbapp/planner/recipe.py).

Run:  python -m bbapp.tests.test_recipe
"""

from __future__ import annotations

from bbapp.foods import Pantry
from bbapp.planner.recipe import from_ingredients, from_manual_macros

PANTRY = Pantry.from_usda()


def test_from_ingredients_sums_macros_at_the_grams_given():
    chicken = PANTRY.find("chicken breast")
    rice = PANTRY.find("rice white cooked")
    recipe = from_ingredients(
        "Chicken & Rice", [(chicken, 200.0), (rice, 150.0)], ["Cook it."],
        recipe_id="recipe:test1",
    )
    assert recipe.total_grams == 350.0
    expected_protein = chicken.protein * 2 + rice.protein * 1.5
    assert abs(recipe.protein - expected_protein) < 1e-9
    assert len(recipe.ingredients) == 2
    assert recipe.ingredients[0].food_id == chicken.id
    assert recipe.ingredients[0].grams == 200.0


def test_from_ingredients_rejects_empty_or_non_positive_grams():
    chicken = PANTRY.find("chicken breast")
    try:
        from_ingredients("Empty", [], [], recipe_id="recipe:t2")
    except ValueError:
        pass
    else:
        raise AssertionError("a recipe with no ingredients should raise")
    try:
        from_ingredients("Bad grams", [(chicken, 0.0)], [], recipe_id="recipe:t3")
    except ValueError:
        pass
    else:
        raise AssertionError("zero/negative grams should raise")


def test_from_manual_macros_computes_atwater_kcal():
    recipe = from_manual_macros(
        "Protein Shake", ["1 scoop whey", "milk"], [],
        protein=30.0, carb=10.0, fat=5.0, serving_grams=300.0,
        recipe_id="recipe:test4",
    )
    assert recipe.kcal == 4 * 30.0 + 4 * 10.0 + 9 * 5.0
    assert recipe.total_grams == 300.0
    assert [i.name for i in recipe.ingredients] == ["1 scoop whey", "milk"]
    assert all(i.grams is None and i.food_id is None for i in recipe.ingredients)


def test_from_manual_macros_blank_ingredient_lines_are_dropped():
    recipe = from_manual_macros(
        "Quick Meal", ["chicken", "  ", "", "rice"], [],
        protein=20, carb=20, fat=5, recipe_id="recipe:test5",
    )
    assert [i.name for i in recipe.ingredients] == ["chicken", "rice"]


def test_from_manual_macros_rejects_bad_input():
    try:
        from_manual_macros("Bad", [], [], protein=10, carb=10, fat=10,
                            serving_grams=0, recipe_id="recipe:t6")
    except ValueError:
        pass
    else:
        raise AssertionError("zero serving size should raise")
    try:
        from_manual_macros("Bad", [], [], protein=-1, carb=10, fat=10,
                            recipe_id="recipe:t7")
    except ValueError:
        pass
    else:
        raise AssertionError("negative macro should raise")


def test_to_food_item_is_correct_per_100g_and_not_recommendable():
    chicken = PANTRY.find("chicken breast")
    recipe = from_ingredients(
        "Just Chicken", [(chicken, 200.0)], [], recipe_id="recipe:test8",
    )
    item = recipe.to_food_item()
    assert item.source == "recipe"
    assert item.recommendable is False
    assert item.typical_serving_g == 200.0
    # 200g of chicken -> per-100g macros should equal the chicken's own per-100g
    assert abs(item.protein - chicken.protein) < 1e-9
    assert abs(item.fat - chicken.fat) < 1e-9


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
