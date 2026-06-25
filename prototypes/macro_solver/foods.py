"""A tiny hand-entered food table (per 100 g) — bodybuilding staples.

Just enough variety to exercise the solver: lean proteins, starchy carbs, fats,
and high-volume veg. Values are rounded typical figures, cooked where it makes
sense. In the real app these rows come from USDA / Open Food Facts via adapters;
the solver neither knows nor cares about the source.
"""

from model import Food

SAMPLE_FOODS: list[Food] = [
    # name                       P     C     F    typical serving (g)
    Food("Chicken breast",      31.0,  0.0,  3.6, typical_serving=150),
    Food("Whole egg",           13.0,  1.1, 11.0, typical_serving=50),
    Food("Whey protein",        80.0,  8.0,  6.0, typical_serving=30),
    Food("Greek yogurt 0%",     10.0,  4.0,  0.4, typical_serving=170),
    Food("Salmon fillet",       25.0,  0.0, 13.0, typical_serving=150),
    Food("Lean beef 90/10",     26.0,  0.0, 10.0, typical_serving=150),
    Food("White rice (cooked)",  2.7, 28.0,  0.3, typical_serving=150),
    Food("Oats (dry)",          13.0, 67.0,  7.0, typical_serving=50),
    Food("Sweet potato",         1.6, 20.0,  0.1, typical_serving=150),
    Food("Banana",               1.1, 23.0,  0.3, typical_serving=120),
    Food("Whole-wheat bread",   13.0, 43.0,  4.0, typical_serving=50),
    Food("Olive oil",            0.0,  0.0,100.0, typical_serving=10),
    Food("Almonds",             21.0, 22.0, 49.0, typical_serving=30),
    Food("Peanut butter",       25.0, 20.0, 50.0, typical_serving=32),
    Food("Avocado",              2.0,  9.0, 15.0, typical_serving=100),
    Food("Broccoli",             2.8,  7.0,  0.4, typical_serving=150),
]

BY_NAME = {f.name: f for f in SAMPLE_FOODS}


def pick(*names: str) -> list[Food]:
    """Grab a subset by name — convenient for build-your-own scenarios."""
    return [BY_NAME[n] for n in names]
