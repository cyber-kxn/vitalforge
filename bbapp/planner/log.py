"""Food logging: what you planned vs what you actually ate.

A plan is the intention; the log is reality. Each `DayLog` keeps both the planned
portions and the eaten portions, so you can see two different things:

  * adherence  — how closely what you ate matched the plan
  * outcome     — how close what you ate landed to your macro targets (you can
                  miss the plan but still hit your numbers, and vice-versa)

Portions snapshot their own per-100g macros, so a saved log stays correct even if
the food database later changes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..foods.schema import FoodItem
from ..macros import KCAL, MacroTargets
from .buildyourown import MealPlan, PlannedFood

MACRO_NAMES = ("protein", "carb", "fat")


def _pct(actual: float, ref: float) -> float:
    """Signed % deviation of actual from ref; 0 when both ~0, else large if ref~0."""
    if abs(ref) < 1e-9:
        return 0.0 if abs(actual) < 1e-9 else 100.0
    return (actual - ref) / ref * 100.0


@dataclass
class Portion:
    """A specific amount of a specific food, carrying its own macros."""

    food_id: str
    name: str
    per100: tuple[float, float, float]   # protein, carb, fat per 100 g
    grams: float
    kcal_per_100g: float = 0.0

    @property
    def macros(self) -> np.ndarray:
        return np.array(self.per100) * self.grams / 100.0

    @property
    def kcal(self) -> float:
        return self.kcal_per_100g * self.grams / 100.0

    @classmethod
    def from_item(cls, item: FoodItem, grams: float) -> "Portion":
        return cls(item.id, item.name, (item.protein, item.carb, item.fat),
                   float(grams), item.kcal)

    @classmethod
    def from_planned(cls, pf: PlannedFood) -> "Portion":
        return cls.from_item(pf.item, pf.grams)

    def to_dict(self) -> dict:
        return {
            "food_id": self.food_id,
            "name": self.name,
            "per100": list(self.per100),
            "grams": self.grams,
            "kcal_per_100g": self.kcal_per_100g,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Portion":
        return cls(d["food_id"], d["name"], tuple(d["per100"]),
                   d["grams"], d.get("kcal_per_100g", 0.0))


@dataclass
class DayLog:
    date: str
    targets: MacroTargets
    planned: list[Portion] = field(default_factory=list)
    eaten: list[Portion] = field(default_factory=list)

    @staticmethod
    def _sum(portions: list[Portion]) -> np.ndarray:
        total = np.zeros(3)
        for p in portions:
            total += p.macros
        return total

    def planned_macros(self) -> np.ndarray:
        return self._sum(self.planned)

    def eaten_macros(self) -> np.ndarray:
        return self._sum(self.eaten)

    def planned_kcal(self) -> float:
        return float(KCAL @ self.planned_macros())

    def eaten_kcal(self) -> float:
        return float(KCAL @ self.eaten_macros())

    def summary(self) -> str:
        tgt = self.targets.grams
        plan = self.planned_macros()
        eat = self.eaten_macros()
        lines = [f"  {self.date}   (target {self.targets.kcal:.0f} kcal)"]
        lines.append(f"  {'macro':<8} {'target':>8} {'planned':>8} {'eaten':>8}")
        for m, name in enumerate(MACRO_NAMES):
            lines.append(
                f"  {name:<8} {tgt[m]:8.0f} {plan[m]:8.0f} {eat[m]:8.0f}"
            )
        lines.append(
            f"  {'kcal':<8} {self.targets.kcal:8.0f} "
            f"{self.planned_kcal():8.0f} {self.eaten_kcal():8.0f}"
        )
        adher = max(abs(_pct(eat[m], plan[m])) for m in range(3))
        outcome = max(abs(_pct(eat[m], tgt[m])) for m in range(3))
        lines.append(
            f"  adherence to plan: worst macro {adher:.0f}% off; "
            f"vs target: worst {outcome:.0f}% off"
        )
        return "\n".join(lines)

    def to_dict(self) -> dict:
        t = self.targets
        return {
            "date": self.date,
            "targets": [t.protein, t.carb, t.fat],
            "planned": [p.to_dict() for p in self.planned],
            "eaten": [p.to_dict() for p in self.eaten],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "DayLog":
        p, c, f = d["targets"]
        return cls(
            date=d["date"],
            targets=MacroTargets(p, c, f),
            planned=[Portion.from_dict(x) for x in d.get("planned", [])],
            eaten=[Portion.from_dict(x) for x in d.get("eaten", [])],
        )


class LogBook:
    """A collection of DayLogs, keyed by date, that can persist to JSON."""

    def __init__(self) -> None:
        self.days: dict[str, DayLog] = {}

    def _require(self, date: str) -> DayLog:
        if date not in self.days:
            raise KeyError(f"no plan recorded for {date}; call record_plan first")
        return self.days[date]

    def record_plan(self, plan: MealPlan, date: str) -> DayLog:
        """Store a plan's used portions as the planned intention for `date`."""
        day = DayLog(
            date=date,
            targets=plan.targets,
            planned=[Portion.from_planned(pf) for pf in plan.used()],
        )
        self.days[date] = day
        return day

    def eat(self, date: str, item: FoodItem, grams: float) -> None:
        """Record actually eating `grams` of `item` (planned or not)."""
        self._require(date).eaten.append(Portion.from_item(item, grams))

    def eat_as_planned(self, date: str) -> None:
        """Ensure everything planned is logged as eaten. Idempotent and additive:
        planned portions already present in the eaten log (matched by food and
        grams, with multiplicity) aren't duplicated, and anything logged
        individually on top of the plan is left untouched — marking the plan as
        eaten must never erase a separately-logged snack."""
        day = self._require(date)
        remaining = list(day.eaten)

        def already_eaten(p: Portion) -> bool:
            for i, e in enumerate(remaining):
                if e.food_id == p.food_id and abs(e.grams - p.grams) < 1e-6:
                    remaining.pop(i)
                    return True
            return False

        for p in day.planned:
            if not already_eaten(p):
                day.eaten.append(
                    Portion(p.food_id, p.name, p.per100, p.grams, p.kcal_per_100g)
                )

    def save(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps({d: day.to_dict() for d, day in self.days.items()}, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: str | Path) -> "LogBook":
        book = cls()
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        book.days = {date: DayLog.from_dict(d) for date, d in raw.items()}
        return book
