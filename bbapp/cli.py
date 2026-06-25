"""End-to-end walkthrough of nutrition step 2. Run:  python -m bbapp.cli

Loads real USDA foods -> searches them -> builds a plan to hit a macro target
(the solver finds the grams) -> logs what was actually eaten vs planned -> saves
and reloads the log. No app/UI, no network - just the headless core working.
"""

from __future__ import annotations

import datetime
import sys
import tempfile
from pathlib import Path

# Emit UTF-8 so typographic characters in the theory content (en-dashes, etc.)
# render correctly instead of mojibake on a legacy console codepage.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from .connect import targets_for_profile, theory_for_exercise
from .foods import Pantry
from .macros import targets_from_calories
from .planner import LogBook, build_your_own, recommend_day
from .theory import TheoryHub
from .training import ExerciseLibrary, WorkoutLog


def section(title: str) -> None:
    print("\n" + "=" * 68 + f"\n{title}\n" + "=" * 68)


def main() -> None:
    section("STEP A - load the USDA pantry (canonical schema, via adapter)")
    pantry = Pantry.from_usda()
    print(f"  loaded {len(pantry)} foods from USDA")
    chicken = pantry.find("chicken breast")
    print(f"  e.g. {chicken.name}")
    print(f"       per 100 g -> P {chicken.protein}  C {chicken.carb}  "
          f"F {chicken.fat}  ({chicken.kcal:.0f} kcal)  [{chicken.id}]")

    section("STEP B - search (build-your-own: find foods by name)")
    for q in ("rice", "olive oil", "broccoli"):
        hits = pantry.search(q, limit=2)
        print(f"  '{q}':")
        for h in hits:
            print(f"       {h.name}  [{h.id}]")

    section("STEP C - build-your-own: pick foods, solver finds the grams")
    picks = [pantry.find(q) for q in
             ("chicken breast", "rice white cooked", "olive oil", "broccoli")]
    targets = targets_from_calories(2400, protein_pct=35, carb_pct=40, fat_pct=25)
    print(f"  target: P {targets.protein:.0f}  C {targets.carb:.0f}  "
          f"F {targets.fat:.0f}  ({targets.kcal:.0f} kcal)\n")
    plan = build_your_own(picks, targets)
    print(plan.report())

    section("STEP D - log what you actually ate vs the plan")
    today = datetime.date.today().isoformat()
    book = LogBook()
    book.record_plan(plan, today)
    book.eat_as_planned(today)                       # followed the plan...
    snack = pantry.find("peanut butter")
    book.eat(today, snack, 40)                        # ...plus an unplanned 40 g snack
    print(book.days[today].summary())

    section("STEP E - persist the log and reload it")
    path = Path(tempfile.gettempdir()) / "bbapp_logbook.json"
    book.save(path)
    reloaded = LogBook.load(path)
    day = reloaded.days[today]
    print(f"  saved -> {path}")
    print(f"  reloaded {len(reloaded.days)} day(s); {today} eaten "
          f"{day.eaten_kcal():.0f} kcal across {len(day.eaten)} foods")

    section("STEP F - recommender: app picks the foods (same solver underneath)")
    print("  (only enabled pantry foods are used; here we drop salmon to show toggles)")
    pantry.disable(pantry.find("salmon").id)
    rec = recommend_day(pantry, targets, meals=3)
    print(rec.report())

    section("STEP G - training (pillar 2): log a movement, get instant form info")
    lib = ExerciseLibrary.from_default()
    print(f"  loaded {len(lib)} exercises")
    workout = WorkoutLog(date=today)
    squat = lib.lookup("back squat")
    card = workout.log_set(squat, reps=5, weight=140)
    workout.log_set(squat, 5, 140)
    print(f"  logged {squat.name} 2x5 @ 140 -- the form card pops up instantly:")
    print(card)

    section("STEP H - theory (pillar 3): the 'why', standalone and in context")
    hub = TheoryHub.from_default()
    print(f"  hub holds {len(hub)} topics; search 'volume':")
    for e in hub.search("volume", limit=2):
        print(f"    - {e.title}: {e.summary}")
    print(f"\n  in context -- theory beside the {squat.name} you just logged:")
    for e in theory_for_exercise(squat, hub):
        print(f"    - {e.title}: {e.summary}")

    section("STEP I - connect: training profile -> nutrition targets (+ the why)")
    rx = targets_for_profile(bodyweight_kg=82, goal="bulk", activity="moderate", hub=hub)
    print(rx.report())
    print("\n  ...and a recommended day that hits those training-driven targets:")
    day_pantry = Pantry.from_default()
    print(recommend_day(day_pantry, rx.targets, meals=4).report())


if __name__ == "__main__":
    main()
