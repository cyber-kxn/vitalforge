"""The canonical exercise schema — mirrors how foods/schema.py works for nutrition.

Open exercise datasets (free-exercise-db, wger, ExerciseDB) each have their own
JSON shape; an adapter normalises each into this `Exercise`. The rest of the
training pillar only ever sees `Exercise`.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Exercise:
    id: str                          # "<source>:<source_id>", e.g. "fedb:Barbell_Bench_Press"
    name: str
    primary_muscles: tuple[str, ...]
    secondary_muscles: tuple[str, ...] = ()
    equipment: str | None = None
    mechanic: str | None = None      # "compound" | "isolation"
    force: str | None = None         # "push" | "pull" | "static"
    level: str | None = None         # "beginner" | "intermediate" | "expert"
    category: str | None = None      # "strength", "stretching", ...
    instructions: tuple[str, ...] = ()
    source: str = ""
    source_id: str = ""

    def targets(self, muscle: str) -> bool:
        """Does this movement work `muscle` (primary or secondary)?"""
        m = muscle.lower()
        return any(m in x.lower() for x in self.primary_muscles + self.secondary_muscles)

    def form_brief(self) -> str:
        """The instant in-session card: what it hits + how to do it properly."""
        lines = [f"  {self.name}"]
        meta = " | ".join(
            x for x in (self.mechanic, self.equipment, self.level) if x
        )
        if meta:
            lines.append(f"    ({meta})")
        if self.primary_muscles:
            lines.append(f"    primary:   {', '.join(self.primary_muscles)}")
        if self.secondary_muscles:
            lines.append(f"    secondary: {', '.join(self.secondary_muscles)}")
        if self.instructions:
            lines.append("    form:")
            for i, step in enumerate(self.instructions, 1):
                lines.append(f"      {i}. {step}")
        return "\n".join(lines)
