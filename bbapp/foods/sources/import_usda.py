"""Scale the USDA food data: pull a large curated set from FoodData Central and
write it to data/usda_full.json (which the adapter prefers when present).

This needs a free FDC API key (get one in ~1 minute at
https://fdc.nal.usda.gov/api-key-signup.html). The shared DEMO_KEY is rate-limited
to ~30 req/hr, which isn't enough for a real import.

    # PowerShell:  $env:FDC_API_KEY="your-key"; python import_usda.py
    # bash:        FDC_API_KEY=your-key python import_usda.py

It walks a list of whole-food seed terms (covering the major food groups),
paginates SR Legacy + Foundation results for each, dedupes by fdcId, keeps the
four macro nutrients, and writes the FDC-shaped JSON the UsdaAdapter already
parses. Tune SEED_TERMS / PAGES for a bigger or smaller pull.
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
KEEP = {1003, 1004, 1005, 1008}          # protein, fat, carb, energy(kcal)
PAGE_SIZE = 50
PAGES = 2                                # results per seed term = PAGE_SIZE * PAGES

# Broad whole-food seeds across the food groups. Extend freely.
SEED_TERMS = [
    "chicken", "beef", "pork", "turkey", "lamb", "egg",
    "salmon", "tuna", "cod", "shrimp", "tilapia", "sardine",
    "milk", "yogurt", "greek yogurt", "cheese", "cottage cheese", "whey",
    "rice", "brown rice", "oats", "quinoa", "pasta", "bread", "tortilla",
    "potato", "sweet potato", "corn", "couscous", "bagel",
    "banana", "apple", "orange", "berries", "grapes", "mango", "avocado",
    "broccoli", "spinach", "kale", "carrot", "pepper", "tomato", "cauliflower",
    "green beans", "peas", "asparagus", "zucchini", "mushroom",
    "beans", "black beans", "chickpeas", "lentils", "edamame", "tofu",
    "almonds", "walnuts", "peanut", "peanut butter", "cashews", "chia",
    "olive oil", "butter", "coconut oil",
]


def fetch_term(query: str, key: str) -> list[dict]:
    out: list[dict] = []
    for page in range(1, PAGES + 1):
        params = urllib.parse.urlencode({
            "api_key": key, "query": query, "dataType": "SR Legacy,Foundation",
            "pageSize": PAGE_SIZE, "pageNumber": page,
        })
        with urllib.request.urlopen(f"{API}?{params}", timeout=30) as resp:
            foods = (json.load(resp).get("foods") or [])
        for f in foods:
            nutrients = [
                {"nutrientId": n["nutrientId"], "nutrientName": n["nutrientName"],
                 "unitName": n["unitName"], "value": n["value"]}
                for n in f.get("foodNutrients", []) if n.get("nutrientId") in KEEP
            ]
            out.append({
                "fdcId": f["fdcId"], "description": f["description"],
                "dataType": f.get("dataType"), "foodCategory": f.get("foodCategory"),
                "foodNutrients": nutrients,
            })
        if len(foods) < PAGE_SIZE:
            break
        time.sleep(0.4)
    return out


def main() -> None:
    key = os.environ.get("FDC_API_KEY")
    if not key:
        sys.exit("set FDC_API_KEY (get a free key at "
                 "https://fdc.nal.usda.gov/api-key-signup.html)")
    by_id: dict[int, dict] = {}
    for term in SEED_TERMS:
        try:
            for rec in fetch_term(term, key):
                by_id.setdefault(rec["fdcId"], rec)
        except Exception as e:  # noqa: BLE001
            print(f"  warn {term!r}: {e}")
        print(f"  {term:<16} -> {len(by_id)} unique so far")
        time.sleep(0.4)

    dest = Path(__file__).parent / "data" / "usda_full.json"
    dest.write_text(json.dumps(list(by_id.values()), indent=2), encoding="utf-8")
    print(f"\nwrote {len(by_id)} foods -> {dest} ({dest.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
