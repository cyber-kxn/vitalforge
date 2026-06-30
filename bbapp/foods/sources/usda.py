"""USDA FoodData Central adapter.

USDA is the first source on purpose: clean, curated, consistent per-100g data for
the whole foods that bodybuilding meal planning runs on. The native shape is an
FDC record with a `foodNutrients` list keyed by numeric `nutrientId`; this adapter
maps the four ids we need into a `FoodItem` and applies a serving-size heuristic.

Data is read from a bundled JSON snapshot (see fetch_usda_sample.py for provenance).
The app never calls the network — the adapter just reads the file.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..schema import FoodItem
from .base import FoodSource

# FDC nutrient ids are stable. These four are all the macro engine needs.
PROTEIN, FAT, CARB, ENERGY_KCAL = 1003, 1004, 1005, 1008

_DATA_DIR = Path(__file__).parent / "data"
SAMPLE_DATA = _DATA_DIR / "usda_sample.json"        # curated ~18, always present
FULL_DATA = _DATA_DIR / "usda_full.json"            # large import (run import_usda.py)
BRANDED_STAPLES = _DATA_DIR / "branded_staples.json"  # FDC-verified real brands
# Prefer the full import once it's been pulled; fall back to the curated sample.
DEFAULT_DATA = FULL_DATA if FULL_DATA.exists() else SAMPLE_DATA

# Serving-size heuristic (grams). Only affects the solver's realism ridge, not
# correctness — a sensible "one normal portion" so plans don't read as 9 g of
# olive oil or 600 g of almonds. Checked in order; first hit wins.
_SERVING_RULES: tuple[tuple[tuple[str, ...], float], ...] = (
    (("oil", "lard", "shortening"), 14.0),       # ~1 tbsp of pure fat
    (("whey", "casein", "isolate", "protein powder", "mass gainer"), 30.0),  # one scoop
    (("protein bar",), 60.0),
    (("peanut butter", "almond butter", "nut butter"), 32.0),
    (("almond", "peanut", "cashew", "walnut", "pistachio", "nuts", "seeds"), 30.0),
    (("bread", "tortilla", "bagel"), 45.0),
    (("avocado",), 100.0),
)


def _guess_serving(name: str, category: str | None) -> float:
    text = f"{name} {category or ''}".lower()
    for keywords, grams in _SERVING_RULES:
        if any(k in text for k in keywords):
            return grams
    return 100.0


class UsdaAdapter(FoodSource):
    name = "usda"

    def __init__(self, path: str | Path | None = None, recommendable: bool = True) -> None:
        self.path = Path(path) if path else DEFAULT_DATA
        self.recommendable = recommendable

    def load(self) -> list[FoodItem]:
        records = json.loads(self.path.read_text(encoding="utf-8"))
        return [self._to_item(r) for r in records]

    def _to_item(self, record: dict) -> FoodItem:
        # FDC reports macros per 100 g; pull the four ids we care about.
        amount = {
            n["nutrientId"]: n.get("value", 0.0)
            for n in record.get("foodNutrients", [])
        }
        # "Carbohydrate, by difference" is computed and can come out slightly
        # negative for some foods; clamp macros to >= 0 at ingestion.
        protein = max(0.0, float(amount.get(PROTEIN, 0.0)))
        carb = max(0.0, float(amount.get(CARB, 0.0)))
        fat = max(0.0, float(amount.get(FAT, 0.0)))
        # Prefer USDA's reported energy; fall back to Atwater if it's absent.
        kcal = amount.get(ENERGY_KCAL)
        if kcal is None:
            kcal = 4 * protein + 4 * carb + 9 * fat

        name = record["description"].strip()
        category = record.get("foodCategory")
        return FoodItem(
            id=f"{self.name}:{record['fdcId']}",
            name=name,
            protein=protein,
            carb=carb,
            fat=fat,
            kcal=float(kcal),
            source=self.name,
            source_id=str(record["fdcId"]),
            category=category,
            typical_serving_g=_guess_serving(name, category),
            recommendable=self.recommendable,
        )
