"""Step 7 — where the three pillars feed each other.

This is the *only* module that imports across pillars; each pillar stays
independent and unaware of the others, and the connections live here:

  * training -> nutrition : a lifter's profile (bodyweight + goal) drives concrete
                            macro targets, justified by theory.
  * theory in context     : the right principle surfaced next to the exercise
                            you're doing or the macro decision you're making —
                            not a library you go dig through.

It's deliberately thin: it composes the pillars' public APIs, it doesn't
reimplement them.
"""

from __future__ import annotations

from dataclasses import dataclass

from .macros import KCAL, MacroTargets
from .theory.hub import TheoryHub
from .theory.schema import TopicEntry
from .training.schema import Exercise

# Maintenance estimate (kcal per kg of bodyweight) by activity level — a simple,
# transparent stand-in for a full TDEE formula.
ACTIVITY_KCAL_PER_KG = {"sedentary": 28.0, "moderate": 33.0, "active": 38.0}

# Calorie adjustment vs maintenance by goal (see the energy-balance theory entry).
GOAL_ADJUSTMENT = {"cut": -0.20, "maintain": 0.0, "bulk": 0.15}


@dataclass
class NutritionPrescription:
    """Macro targets derived from a training profile, with the theory behind them."""

    targets: MacroTargets
    maintenance_kcal: float
    goal: str
    rationale: list[TopicEntry]

    def report(self) -> str:
        t = self.targets
        lines = [
            f"  goal: {self.goal}   maintenance ~{self.maintenance_kcal:.0f} kcal",
            f"  -> target {t.kcal:.0f} kcal  (P {t.protein:.0f}  C {t.carb:.0f}  F {t.fat:.0f} g)",
            "  why:",
        ]
        for e in self.rationale:
            lines.append(f"    - {e.title}: {e.summary}")
        return "\n".join(lines)


def targets_for_profile(
    bodyweight_kg: float,
    goal: str = "maintain",
    activity: str = "moderate",
    *,
    hub: TheoryHub | None = None,
    protein_g_per_kg: float = 2.0,
    fat_g_per_kg: float = 0.9,
) -> NutritionPrescription:
    """Turn a training profile into nutrition macro targets (training -> nutrition).

    Protein and fat are set per kg of bodyweight (the levers theory anchors), and
    carbohydrate fills the remaining calories for the chosen goal. The relevant
    theory entries are attached as the rationale.
    """
    if goal not in GOAL_ADJUSTMENT:
        raise ValueError(f"goal must be one of {sorted(GOAL_ADJUSTMENT)}, got {goal!r}")
    if activity not in ACTIVITY_KCAL_PER_KG:
        raise ValueError(
            f"activity must be one of {sorted(ACTIVITY_KCAL_PER_KG)}, got {activity!r}"
        )
    if bodyweight_kg <= 0:
        raise ValueError(f"bodyweight_kg must be > 0, got {bodyweight_kg}")

    maintenance = bodyweight_kg * ACTIVITY_KCAL_PER_KG[activity]
    kcal = maintenance * (1 + GOAL_ADJUSTMENT[goal])

    protein = protein_g_per_kg * bodyweight_kg
    fat = fat_g_per_kg * bodyweight_kg
    remaining_kcal = kcal - (KCAL[0] * protein + KCAL[2] * fat)
    carb = max(remaining_kcal, 0.0) / KCAL[1]

    rationale = hub.by_tag("energy-balance", "protein") if hub else []
    return NutritionPrescription(
        targets=MacroTargets(protein=protein, carb=carb, fat=fat),
        maintenance_kcal=maintenance,
        goal=goal,
        rationale=rationale,
    )


def theory_for_exercise(exercise: Exercise, hub: TheoryHub) -> list[TopicEntry]:
    """The principles worth seeing next to a given movement (theory in context)."""
    tags = ["exercise-selection", "progression"]
    if exercise.mechanic:                      # "compound" / "isolation"
        tags.append(exercise.mechanic)
    return hub.by_tag(*tags)


def theory_for_targets(targets: MacroTargets, hub: TheoryHub) -> list[TopicEntry]:
    """The principles behind a set of macro targets (theory next to the numbers)."""
    return hub.by_tag("protein", "calories", "energy-balance")
