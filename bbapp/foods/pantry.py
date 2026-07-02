"""The Pantry: the app's in-memory food repository.

Loads `FoodItem`s from any set of sources, then offers the two things the
nutrition pillar needs from its data layer:

  * search  — find a food by name (build-your-own: "add chicken breast")
  * toggle  — enable/disable foods so a later recommender only suggests what
              you'll actually eat (the spec's on/off foods). Build-your-own
              ignores the flags; they're here so step 3 can lean on them.
"""

from __future__ import annotations

import re
from typing import Iterable

from .schema import FoodItem
from .sources.base import FoodSource
from .sources.off import FULL_DATA as OFF_FULL, OffAdapter, SAMPLE_DATA as OFF_SAMPLE
from .sources.usda import (
    BRANDED_STAPLES,
    FULL_DATA as USDA_FULL,
    SAMPLE_DATA as USDA_SAMPLE,
    UsdaAdapter,
)


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def _score(query_tokens: list[str], name: str) -> float:
    """Cheap word-level relevance: full-word matches score highest, word-prefix
    matches (plurals, 'oat' -> 'Oats') a bit less, with a bonus when the query
    hits the headword (first word). Matching whole words rather than raw
    substrings avoids nonsense like 'oil' hitting 'hard-bOILed'; the headword
    bonus ranks 'Chicken, breast' above 'Fat, chicken' for the query 'chicken'."""
    name_tokens = _tokens(name)
    name_set = set(name_tokens)
    head = name_tokens[0] if name_tokens else ""
    score = 0.0
    for q in query_tokens:
        if q in name_set:
            score += 2.0
        elif any(w.startswith(q) for w in name_tokens):
            score += 1.0
        if q == head:
            score += 1.5
    return score


class Pantry:
    def __init__(self, sources: Iterable[FoodSource]) -> None:
        self._items: dict[str, FoodItem] = {}
        self._enabled: set[str] = set()
        for source in sources:
            for item in source.load():
                self._items[item.id] = item
                self._enabled.add(item.id)

    @classmethod
    def from_usda(cls, path=None) -> "Pantry":
        """Convenience: a pantry backed by the curated USDA sample (deterministic;
        used by tests). Pass a path to load a different file."""
        return cls([UsdaAdapter(path or USDA_SAMPLE)])

    @classmethod
    def from_default(cls) -> "Pantry":
        """The full searchable catalog: USDA whole foods + Open Food Facts branded.

        Only *accurate* sources are auto-recommended: USDA whole foods and the
        FDC-verified branded staples (every value traceable to an fdcId). The
        crowd-sourced OFF imports and the hand-approximated OFF sample load as the
        *catalog* — searchable / build-your-own / loggable, but never auto-picked
        into a generated meal. Recommendable sources are loaded last so they win
        any id collision.
        """
        sources: list[FoodSource] = []
        if USDA_FULL.exists():
            sources.append(UsdaAdapter(USDA_FULL, recommendable=False))
        if OFF_FULL.exists():
            sources.append(OffAdapter(OFF_FULL, recommendable=False))
        sources.append(OffAdapter(OFF_SAMPLE, recommendable=False))   # approximate brands -> catalog
        sources.append(UsdaAdapter(USDA_SAMPLE, recommendable=True))  # USDA whole foods
        if BRANDED_STAPLES.exists():
            sources.append(UsdaAdapter(BRANDED_STAPLES, recommendable=True))  # FDC-verified brands
        return cls(sources)

    def recommendable(self) -> list[FoodItem]:
        """Enabled foods clean enough to auto-generate meals from (curated staples)."""
        return [self._items[i] for i in self._items
                if i in self._enabled and self._items[i].recommendable]

    def add_item(self, item: FoodItem) -> None:
        """Register a single food (e.g. a user-created recipe) into an
        already-built pantry, enabled by default."""
        self._items[item.id] = item
        self._enabled.add(item.id)

    def remove_item(self, food_id: str) -> None:
        self._items.pop(food_id, None)
        self._enabled.discard(food_id)

    # -- access -------------------------------------------------------------
    def __len__(self) -> int:
        return len(self._items)

    def all(self) -> list[FoodItem]:
        return list(self._items.values())

    def get(self, food_id: str) -> FoodItem:
        try:
            return self._items[food_id]
        except KeyError:
            raise KeyError(f"no food with id {food_id!r} in pantry") from None

    def search(
        self, query: str, limit: int = 10, enabled_only: bool = False
    ) -> list[FoodItem]:
        q = _tokens(query)
        if not q:
            return []
        pool = self.enabled() if enabled_only else self.all()
        scored = [(s, it) for it in pool if (s := _score(q, it.name)) > 0]
        scored.sort(key=lambda t: (-t[0], len(t[1].name), t[1].name.lower()))
        return [it for _, it in scored[:limit]]

    def find(self, query: str, enabled_only: bool = False) -> FoodItem:
        """Best single match — handy for scripting build-your-own by name."""
        hits = self.search(query, limit=1, enabled_only=enabled_only)
        if not hits:
            raise LookupError(f"no food matches {query!r}")
        return hits[0]

    # -- toggles ------------------------------------------------------------
    def enable(self, food_id: str) -> None:
        self.get(food_id)  # validate existence
        self._enabled.add(food_id)

    def disable(self, food_id: str) -> None:
        self.get(food_id)
        self._enabled.discard(food_id)

    def is_enabled(self, food_id: str) -> bool:
        return food_id in self._enabled

    def enabled(self) -> list[FoodItem]:
        return [self._items[i] for i in self._items if i in self._enabled]
