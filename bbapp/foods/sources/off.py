"""Open Food Facts adapter — the second source, proving the data layer extends.

OFF is crowd-sourced branded/barcode data: a different shape from USDA (a `code`
barcode, a `nutriments` dict with `*_100g` keys, a free-text `serving_size`,
messier and often partial). None of that leaks past this adapter — it normalises
into the same `FoodItem` the rest of the app already speaks. Adding OFF was
exactly the promise of the FoodSource interface: write one `load()`, nothing else
changes.

OFF complements USDA: USDA for clean whole foods, OFF for branded/packaged items
(protein powder, bars, cereal) you'd otherwise scan a barcode for.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..schema import FoodItem
from .base import FoodSource

_DATA_DIR = Path(__file__).parent / "data"
SAMPLE_DATA = _DATA_DIR / "off_sample.json"   # curated ~8, always present
FULL_DATA = _DATA_DIR / "off_full.json"       # large import (run import_off.py)
# Prefer the full import once it's been pulled; fall back to the curated sample.
DEFAULT_DATA = FULL_DATA if FULL_DATA.exists() else SAMPLE_DATA

_SERVING_RE = re.compile(r"([\d.]+)")


def _num(value, default: float = 0.0) -> float:
    """OFF values are sometimes strings or missing — coerce defensively."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_serving(serving_size: str | None) -> float:
    """'31 g' / '240 ml' -> 31.0 / 240.0; anything unparseable or non-positive
    (some OFF entries say '0 g') -> 100 g."""
    if not serving_size:
        return 100.0
    m = _SERVING_RE.search(serving_size)
    val = float(m.group(1)) if m else 100.0
    return val if val > 0 else 100.0


class OffAdapter(FoodSource):
    name = "off"

    def __init__(self, path: str | Path | None = None, recommendable: bool = True) -> None:
        self.path = Path(path) if path else DEFAULT_DATA
        self.recommendable = recommendable

    def load(self) -> list[FoodItem]:
        products = json.loads(self.path.read_text(encoding="utf-8"))
        items = []
        for p in products:
            item = self._to_item(p)
            if item is not None:
                items.append(item)
        return items

    def _to_item(self, product: dict) -> FoodItem | None:
        n = product.get("nutriments") or {}
        protein = max(0.0, _num(n.get("proteins_100g")))
        carb = max(0.0, _num(n.get("carbohydrates_100g")))
        fat = max(0.0, _num(n.get("fat_100g")))
        # A product with no macros at all is useless to the solver — skip it
        # (OFF is full of partial entries; better to drop than to inject zeros).
        if protein == 0 and carb == 0 and fat == 0:
            return None
        kcal = n.get("energy-kcal_100g")
        kcal = _num(kcal) if kcal is not None else 4 * protein + 4 * carb + 9 * fat

        name = product.get("product_name", "Unknown")
        brand = (product.get("brands") or "").split(",")[0].strip()
        if brand and brand.lower() not in name.lower():
            name = f"{name} ({brand})"
        category = (product.get("categories") or "").split(",")[-1].strip() or None

        return FoodItem(
            id=f"{self.name}:{product['code']}",
            name=name,
            protein=protein,
            carb=carb,
            fat=fat,
            kcal=kcal,
            source=self.name,
            source_id=str(product["code"]),
            category=category,
            typical_serving_g=_parse_serving(product.get("serving_size")),
            recommendable=self.recommendable,
        )
