"""Tests for Pillar 2 (training): adapter, library, instant form info, logging.

Run:  python -m bbapp.tests.test_training
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from bbapp.training import ExerciseLibrary, WorkoutLog
from bbapp.training.sources.freeexercisedb import FreeExerciseDbAdapter, SAMPLE_DATA

# Pin tests to the curated sample so they stay deterministic; the app itself
# loads the full ~870-exercise dataset when it's been fetched.
LIB = ExerciseLibrary([FreeExerciseDbAdapter(SAMPLE_DATA)])


def test_adapter_loads_and_normalises():
    exercises = FreeExerciseDbAdapter(SAMPLE_DATA).load()
    assert len(exercises) >= 10
    for ex in exercises:
        assert ex.id.startswith("fedb:")
        assert ex.name and ex.primary_muscles
        assert ex.instructions  # form info present


def test_full_dataset_loads_when_present():
    # from_default() uses the full set if fetched, else the curated sample.
    assert len(ExerciseLibrary.from_default()) >= 10


def test_lookup_gives_instant_form_info():
    bench = LIB.lookup("bench press")
    assert "Bench" in bench.name
    brief = bench.form_brief()
    assert "form:" in brief and "chest" in brief.lower()
    assert any("bench" in step.lower() or "bar" in step.lower() for step in bench.instructions)


def test_search_by_name():
    assert any("Squat" in ex.name for ex in LIB.search("squat"))
    assert LIB.search("") == []


def test_for_muscle_primary_and_secondary():
    chest = {ex.id for ex in LIB.for_muscle("chest")}
    assert LIB.lookup("bench press").id in chest          # primary
    lats = {ex.id for ex in LIB.for_muscle("lats")}
    assert LIB.lookup("pull-up").id in lats               # primary
    # bench press hits triceps as a secondary mover
    assert LIB.lookup("bench press").targets("triceps")


def test_filter_by_equipment():
    barbell = {ex.id for ex in LIB.with_equipment("barbell")}
    assert LIB.lookup("deadlift").id in barbell
    assert LIB.lookup("pull-up").id not in barbell        # body only


def test_log_set_returns_form_and_tracks_volume():
    log = WorkoutLog(date="2026-06-25")
    squat = LIB.lookup("back squat")
    card = log.log_set(squat, reps=5, weight=100)
    assert "Barbell Back Squat" in card and "form:" in card
    log.log_set(squat, reps=5, weight=100)
    assert log.exercises[0].total_volume == 1000          # 2 x (5 x 100)
    assert log.total_volume == 1000


def test_workout_log_save_load_roundtrip():
    log = WorkoutLog(date="2026-06-25")
    log.log_set(LIB.lookup("bench press"), 8, 80)
    log.log_set(LIB.lookup("deadlift"), 3, 140)
    path = Path(tempfile.gettempdir()) / "bbapp_workout.json"
    log.save(path)
    reloaded = WorkoutLog.load(path, LIB)
    assert reloaded.total_volume == log.total_volume
    assert {le.exercise.id for le in reloaded.exercises} == \
        {le.exercise.id for le in log.exercises}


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
