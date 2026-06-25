"""The theory entry schema.

`tags` are the connective tissue: muscle names, "protein", "calories",
"compound", "hypertrophy" — the same vocabulary the nutrition and training
pillars use — so a topic can be matched to whatever the user is looking at.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TopicEntry:
    id: str
    title: str
    summary: str                     # one-line takeaway
    body: str                        # the explanation
    tags: tuple[str, ...] = ()
    related: tuple[str, ...] = ()    # ids of related topics

    def has_tag(self, tag: str) -> bool:
        t = tag.lower()
        return any(t == x.lower() for x in self.tags)

    def card(self, full: bool = False) -> str:
        lines = [f"  {self.title}", f"    {self.summary}"]
        if full:
            lines.append("")
            for para in self.body.split("\n"):
                lines.append(f"    {para}")
            if self.tags:
                lines.append(f"    tags: {', '.join(self.tags)}")
        return "\n".join(lines)
