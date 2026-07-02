"""Provenance script: pull a curated set of real USDA FoodData Central records
and write them to data/usda_sample.json in trimmed FDC shape.

This is how the bundled sample was produced — kept in-repo so the data is
reproducible and auditable, NOT run by the app at runtime. The app reads the
JSON via the UsdaAdapter; it never calls the network.

USDA FDC is public-domain. DEMO_KEY is rate-limited (~30 req/hr); we fetch once.
Run:  python fetch_usda_sample.py
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.nal.usda.gov/fdc/v1/foods/search"
API_KEY = "DEMO_KEY"

# Nutrient ids we keep (FDC is stable on these): protein, fat, carb, energy.
KEEP = {1003, 1004, 1005, 1008}

# (search query, data type) — a spread of protein / carb / fat / veg staples.
STAPLES = [
    "chicken breast roasted meat only",
    "chicken thigh roasted meat only",          # cut variety alongside breast
    "ground beef 90 lean cooked",
    "salmon atlantic cooked dry heat",
    "egg whole cooked hard boiled",
    "tuna light canned in water drained",
    "cod cooked dry heat",                      # fish species variety
    "tilapia cooked dry heat",                  # fish species variety
    "turkey breast roasted meat only",          # lean poultry alternative
    "pork tenderloin roasted",                  # lean red-meat variety
    "shrimp cooked",                            # lean seafood variety
    "yogurt greek plain nonfat",
    "cheese cottage lowfat 2%",
    "rice white long-grain cooked",
    "oats raw",
    "sweet potato cooked baked in skin",
    "banana raw",
    "bread whole wheat commercially prepared",
    "beans black mature seeds cooked boiled",
    "broccoli cooked boiled drained",
    "olive oil",
    "almonds raw",
    "peanut butter smooth",
    "avocados raw",
]


def fetch_one(query: str) -> dict | None:
    params = urllib.parse.urlencode(
        {"api_key": API_KEY, "query": query, "dataType": "SR Legacy", "pageSize": 1}
    )
    with urllib.request.urlopen(f"{API}?{params}", timeout=30) as resp:
        data = json.load(resp)
    foods = data.get("foods") or []
    if not foods:
        return None
    f = foods[0]
    nutrients = [
        {
            "nutrientId": n["nutrientId"],
            "nutrientName": n["nutrientName"],
            "unitName": n["unitName"],
            "value": n["value"],
        }
        for n in f.get("foodNutrients", [])
        if n.get("nutrientId") in KEEP
    ]
    return {
        "fdcId": f["fdcId"],
        "description": f["description"],
        "dataType": f.get("dataType"),
        "foodCategory": f.get("foodCategory"),
        "foodNutrients": nutrients,
    }


def main() -> None:
    # Merge into the existing file by fdcId rather than overwrite: the shared
    # DEMO_KEY is rate-limited, so a transient failure on one query must not
    # silently drop foods a prior run already fetched successfully.
    dest = Path(__file__).parent / "data" / "usda_sample.json"
    existing: dict[int, dict] = {}
    if dest.exists():
        for rec in json.loads(dest.read_text(encoding="utf-8")):
            existing[rec["fdcId"]] = rec

    for q in STAPLES:
        try:
            rec = fetch_one(q)
        except Exception as e:  # noqa: BLE001
            print(f"  FAIL  {q!r}: {e}")
            continue
        if rec is None:
            print(f"  none  {q!r}")
            continue
        print(f"  ok    {rec['fdcId']:>7}  {rec['description']}")
        existing[rec["fdcId"]] = rec
        time.sleep(1.5)  # be gentle with the shared DEMO_KEY

    out = list(existing.values())
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nwrote {len(out)} foods -> {dest}")


if __name__ == "__main__":
    main()
