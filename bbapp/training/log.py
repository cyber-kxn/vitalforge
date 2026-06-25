"""Workout logging — and the pillar's whole point: log a movement, get its form.

A `WorkoutLog` records the sets you do per exercise per day. Because every logged
exercise carries its `Exercise` info, `form_brief()` is available the instant you
log it — never stop mid-session to look up how to do the movement.

Persists to JSON. Logged exercises snapshot their form info, so an old log stays
readable even if the exercise database changes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .schema import Exercise


@dataclass
class SetEntry:
    reps: int
    weight: float                    # in whatever unit the caller uses (kg/lb)

    @property
    def volume(self) -> float:
        return self.reps * self.weight


@dataclass
class LoggedExercise:
    exercise: Exercise
    sets: list[SetEntry] = field(default_factory=list)

    @property
    def total_volume(self) -> float:
        return sum(s.volume for s in self.sets)

    @property
    def top_set(self) -> SetEntry | None:
        return max(self.sets, key=lambda s: s.weight, default=None)


@dataclass
class WorkoutLog:
    """One training day: the exercises performed, each with its sets."""

    date: str
    exercises: list[LoggedExercise] = field(default_factory=list)

    def _entry(self, exercise: Exercise) -> LoggedExercise:
        for le in self.exercises:
            if le.exercise.id == exercise.id:
                return le
        le = LoggedExercise(exercise=exercise)
        self.exercises.append(le)
        return le

    def log_set(self, exercise: Exercise, reps: int, weight: float) -> str:
        """Record a set and return the movement's form card (the instant info)."""
        self._entry(exercise).sets.append(SetEntry(reps=reps, weight=weight))
        return exercise.form_brief()

    @property
    def total_volume(self) -> float:
        return sum(le.total_volume for le in self.exercises)

    def summary(self) -> str:
        lines = [f"  {self.date}"]
        for le in self.exercises:
            sets = ", ".join(f"{s.reps}x{s.weight:g}" for s in le.sets)
            lines.append(f"    {le.exercise.name:<28} {sets}")
        lines.append(f"  total volume: {self.total_volume:g}")
        return "\n".join(lines)

    # -- persistence --------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "date": self.date,
            "exercises": [
                {
                    "id": le.exercise.id,
                    "name": le.exercise.name,
                    "sets": [{"reps": s.reps, "weight": s.weight} for s in le.sets],
                }
                for le in self.exercises
            ],
        }

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def from_dict(cls, d: dict, library) -> "WorkoutLog":
        """Rebuild from a dict, re-attaching full Exercise info from the library."""
        log = cls(date=d["date"])
        for e in d["exercises"]:
            le = LoggedExercise(exercise=library.get(e["id"]))
            le.sets = [SetEntry(reps=s["reps"], weight=s["weight"]) for s in e["sets"]]
            log.exercises.append(le)
        return log

    @classmethod
    def load(cls, path: str | Path, library) -> "WorkoutLog":
        """Reload a log from a file, re-attaching full Exercise info."""
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")), library)
