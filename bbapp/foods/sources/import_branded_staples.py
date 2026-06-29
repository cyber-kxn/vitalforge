"""Curate recommendable branded staples from USDA FDC *Branded* Foods.

FDC Branded is manufacturer-submitted label data — the accurate source for
branded supplements/foods (far more reliable than crowd-sourced entries). This
queries a hand-picked list of popular real products, filters each to a sensible
macro range for its type (a whey powder is ~70-85% protein, a bar ~28-42%), picks
the best match, and writes FDC-shape records to data/branded_staples.json. Those
load as *recommendable* (every value traceable to its fdcId).

Needs an FDC API key (free: https://fdc.nal.usda.gov/api-key-signup.html). The
shared DEMO_KEY is rate-limited to ~30/hr, so this MERGES across runs — re-run to
fill in whatever got throttled.

    FDC_API_KEY=your-key python -m bbapp.foods.sources.import_branded_staples
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.nal.usda.gov/fdc/v1/foods/search"
DEST = Path(__file__).parent / "data" / "branded_staples.json"

# (query, min protein/100g, max protein/100g, foodCategory) — popular real products.
TARGETS = [
    ("Optimum Nutrition Gold Standard 100% Whey", 60, 88, "Protein powders"),
    ("Dymatize ISO100 Whey Isolate", 70, 95, "Protein powders"),
    ("Optimum Nutrition Gold Standard 100% Casein", 60, 88, "Protein powders"),
    ("Myprotein Impact Whey Protein", 60, 88, "Protein powders"),
    ("Optimum Nutrition Serious Mass", 10, 30, "Protein powders"),
    ("Quest Nutrition Protein Bar", 28, 42, "Protein bars"),
    ("Pure Protein Bar", 28, 48, "Protein bars"),
    ("Barebells Protein Bar", 25, 45, "Protein bars"),
    ("Premier Protein Powder", 40, 85, "Protein powders"),
    ("Fairlife Core Power Protein Shake", 5, 14, "Protein drinks"),
]

# FDC nutrient ids we emit (stable), keyed by the search response's nutrientName.
_NAME_TO_ID = {
    "Protein": 1003,
    "Total lipid (fat)": 1004,
    "Carbohydrate, by difference": 1005,
    "Energy": 1008,
}


def best_match(query: str, pmin: float, pmax: float, key: str) -> dict | None:
    params = urllib.parse.urlencode(
        {"api_key": key, "query": query, "dataType": "Branded", "pageSize": 25}
    )
    with urllib.request.urlopen(f"{API}?{params}", timeout=30) as r:
        foods = json.load(r).get("foods", [])
    for f in foods:
        vals = {n["nutrientName"]: n.get("value") for n in f.get("foodNutrients", [])}
        protein = vals.get("Protein")
        if protein is None or not (pmin <= protein <= pmax):
            continue
        nutrients = [
            {"nutrientId": nid, "nutrientName": name,
             "unitName": "KCAL" if name == "Energy" else "G", "value": vals[name]}
            for name, nid in _NAME_TO_ID.items() if vals.get(name) is not None
        ]
        return {"fdcId": f["fdcId"], "description": f.get("description", query),
                "dataType": "Branded", "foodCategory": f.get("foodCategory"),
                "brandOwner": f.get("brandOwner"), "foodNutrients": nutrients}
    return None


def main() -> None:
    key = os.environ.get("FDC_API_KEY")
    if not key:
        sys.exit("set FDC_API_KEY (free: https://fdc.nal.usda.gov/api-key-signup.html)")

    by_id: dict[int, dict] = {}
    if DEST.exists():                       # keep already-verified entries
        for rec in json.loads(DEST.read_text(encoding="utf-8")):
            by_id[rec["fdcId"]] = rec

    for query, pmin, pmax, _cat in TARGETS:
        try:
            rec = best_match(query, pmin, pmax, key)
        except Exception as e:  # noqa: BLE001
            print(f"  warn {query!r}: {e}")
            rec = None
        if rec:
            by_id.setdefault(rec["fdcId"], rec)   # don't clobber curated entries
            print(f"  ok   fdc{rec['fdcId']}  {rec['description'][:48]}")
        else:
            print(f"  miss {query!r} (no sensible match / throttled)")
        DEST.write_text(json.dumps(list(by_id.values()), indent=2), encoding="utf-8")
        time.sleep(2.0)

    print(f"\n{len(by_id)} branded staples -> {DEST}")


if __name__ == "__main__":
    main()
