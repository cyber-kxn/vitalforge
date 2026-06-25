"""The ExerciseLibrary: the training pillar's repository.

Mirrors foods/pantry.py. Loads exercises from any set of sources and offers the
two things Pillar 2 needs: find a movement by name, and filter by muscle or
equipment. The headline feature — log a movement and instantly see its form — is
just `lookup(name).form_brief()`.
"""

from __future__ import annotations

import re
from typing import Iterable

from .schema import Exercise
from .sources.base import ExerciseSource
from .sources.freeexercisedb import FreeExerciseDbAdapter


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def _score(query_tokens: list[str], name: str) -> float:
    name_tokens = _tokens(name)
    name_set = set(name_tokens)
    score = 0.0
    for q in query_tokens:
        if q in name_set:
            score += 2.0
        elif any(w.startswith(q) for w in name_tokens):
            score += 1.0
    return score


class ExerciseLibrary:
    def __init__(self, sources: Iterable[ExerciseSource]) -> None:
        self._items: dict[str, Exercise] = {}
        for source in sources:
            for ex in source.load():
                self._items[ex.id] = ex

    @classmethod
    def from_default(cls) -> "ExerciseLibrary":
        return cls([FreeExerciseDbAdapter()])

    def __len__(self) -> int:
        return len(self._items)

    def all(self) -> list[Exercise]:
        return list(self._items.values())

    def get(self, exercise_id: str) -> Exercise:
        try:
            return self._items[exercise_id]
        except KeyError:
            raise KeyError(f"no exercise with id {exercise_id!r}") from None

    def search(self, query: str, limit: int = 10) -> list[Exercise]:
        q = _tokens(query)
        if not q:
            return []
        scored = [(s, ex) for ex in self.all() if (s := _score(q, ex.name)) > 0]
        scored.sort(key=lambda t: (-t[0], len(t[1].name), t[1].name.lower()))
        return [ex for _, ex in scored[:limit]]

    def lookup(self, query: str) -> Exercise:
        """Best single match — what 'log this movement' resolves to."""
        hits = self.search(query, limit=1)
        if not hits:
            raise LookupError(f"no exercise matches {query!r}")
        return hits[0]

    def for_muscle(self, muscle: str) -> list[Exercise]:
        """Every movement that works a given muscle (primary or secondary)."""
        return [ex for ex in self.all() if ex.targets(muscle)]

    def with_equipment(self, equipment: str) -> list[Exercise]:
        eq = equipment.lower()
        return [ex for ex in self.all() if (ex.equipment or "").lower() == eq]
