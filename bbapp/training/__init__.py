"""Pillar 2 — training.

Same shape as the nutrition data layer, on purpose: a canonical `Exercise`
schema, a per-source adapter (free-exercise-db), and an `ExerciseLibrary`
repository. The pillar's job: log the movement you're doing and instantly get its
form info — never stop mid-set to Google.
"""

from .schema import Exercise
from .library import ExerciseLibrary
from .log import WorkoutLog, SetEntry

__all__ = ["Exercise", "ExerciseLibrary", "WorkoutLog", "SetEntry"]
