"""The TheoryHub: a searchable, tag-filterable library of principles.

Standalone use is search/get/by_tag. The `by_tag` method is also what step 7
calls to surface the right entry next to an exercise or a macro decision.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

from .schema import TopicEntry

DEFAULT_DATA = Path(__file__).parent / "data" / "theory.json"


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


class TheoryHub:
    def __init__(self, entries: Iterable[TopicEntry]) -> None:
        self._entries: dict[str, TopicEntry] = {e.id: e for e in entries}

    @classmethod
    def from_default(cls) -> "TheoryHub":
        raw = json.loads(DEFAULT_DATA.read_text(encoding="utf-8"))
        return cls(
            TopicEntry(
                id=e["id"],
                title=e["title"],
                summary=e["summary"],
                body=e["body"],
                tags=tuple(e.get("tags", [])),
                related=tuple(e.get("related", [])),
            )
            for e in raw
        )

    def __len__(self) -> int:
        return len(self._entries)

    def all(self) -> list[TopicEntry]:
        return list(self._entries.values())

    def get(self, topic_id: str) -> TopicEntry:
        try:
            return self._entries[topic_id]
        except KeyError:
            raise KeyError(f"no theory topic with id {topic_id!r}") from None

    def search(self, query: str, limit: int = 10) -> list[TopicEntry]:
        q = _tokens(query)
        if not q:
            return []
        scored = []
        for e in self.all():
            hay = " ".join((e.title, e.summary, e.body, " ".join(e.tags))).lower()
            words = set(_tokens(hay))
            score = sum(2.0 if t in words else (0.5 if t in hay else 0.0) for t in q)
            # tag hits are worth extra — they're the curated index terms
            score += sum(1.0 for t in q if e.has_tag(t))
            if score > 0:
                scored.append((score, e))
        scored.sort(key=lambda t: (-t[0], t[1].title.lower()))
        return [e for _, e in scored[:limit]]

    def by_tag(self, *tags: str) -> list[TopicEntry]:
        """Entries matching ANY of the given tags — the in-context lookup."""
        wanted = {t.lower() for t in tags}
        return [e for e in self.all() if any(e.has_tag(t) for t in wanted)]

    def related(self, topic_id: str) -> list[TopicEntry]:
        return [self._entries[r] for r in self.get(topic_id).related
                if r in self._entries]
