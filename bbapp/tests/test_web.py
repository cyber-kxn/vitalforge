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
