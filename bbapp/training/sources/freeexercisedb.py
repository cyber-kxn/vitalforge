"""free-exercise-db adapter.

free-exercise-db (github.com/yuhonas/free-exercise-db) is an open, public-domain
exercise dataset. Its record shape — name / primaryMuscles / secondaryMuscles /
instructions / mechanic / force / level / category / equipment — maps cleanly to
our `Exercise`. Data is read from a bundled JSON snapshot; the app never hits the
network.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..schema import Exercise
from .base import ExerciseSource

_DATA_DIR = Path(__file__).parent / "data"
SAMPLE_DATA = _DATA_DIR / "exercises_sample.json"   # curated 14, deterministic
FULL_DATA = _DATA_DIR / "exercises_full.json"       # full ~870, fetched
# Prefer the full dataset when it's been fetched; fall back to the curated sample.
DEFAULT_DATA = FULL_DATA if FULL_DATA.exists() else SAMPLE_DATA


class FreeExerciseDbAdapter(ExerciseSource):
    name = "fedb"

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_DATA

    def load(self) -> list[Exercise]:
        records = json.loads(self.path.read_text(encoding="utf-8"))
        return [self._to_exercise(r) for r in records]

    def _to_exercise(self, r: dict) -> Exercise:
        return Exercise(
            id=f"{self.name}:{r['id']}",
            name=r["name"],
            primary_muscles=tuple(r.get("primaryMuscles", [])),
            secondary_muscles=tuple(r.get("secondaryMuscles", [])),
            equipment=r.get("equipment"),
            mechanic=r.get("mechanic"),
            force=r.get("force"),
            level=r.get("level"),
            category=r.get("category"),
            instructions=tuple(r.get("instructions", [])),
            source=self.name,
            source_id=str(r["id"]),
        )
