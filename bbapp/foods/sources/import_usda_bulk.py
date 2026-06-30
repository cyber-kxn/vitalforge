"""Fill the USDA catalog from FoodData Central *bulk downloads* — the whole
SR Legacy + Foundation datasets (~8,000 accurate whole foods).

Unlike import_usda.py (which uses the rate-limited search API), this pulls the
public bulk JSON files: no API key, no rate limit. The result is written to
data/usda_full.json, which the adapter prefers — so the searchable/loggable
catalog becomes the full accurate USDA whole-food database.

    python -m bbapp.foods.sources.import_usda_bulk

(SR Legacy is analytical + manufacturer data; Foundation is high-quality
analytical data. Both are public domain.)
"""

from __future__ import annotations

import io
import json
import urllib.request
import zipfile
from pathlib import Path

SOURCES = [
    ("SR Legacy", "FoodData_Central_sr_legacy_food_json_2018-04.zip", "SRLegacyFoods"),
    ("Foundation", "FoodData_Central_foundation_food_json_2025-04-24.zip", "FoundationFoods"),
    # FNDDS survey foods: composite / restaurant dishes people actually log
    # (cheese pizza, cheeseburger, stir-fries). Small and accurate.
    ("FNDDS", "FoodData_Central_survey_food_json_2022-10-28.zip", "SurveyFoods"),
]
BASE = "https://fdc.nal.usda.gov/fdc-datasets/"

# FDC nutrient ids -> the names the adapter expects.
KEEP = {1003: "Protein", 1004: "Total lipid (fat)",
        1005: "Carbohydrate, by difference", 1008: "Energy"}


def parse(foods: list[dict], datatype: str) -> list[dict]:
    out = []
    for f in foods:
        amounts: dict[int, float] = {}
        for n in f.get("foodNutrients", []):
            nid = (n.get("nutrient") or {}).get("id")
            if nid in KEEP and n.get("amount") is not None:
                amounts[nid] = n["amount"]
        if not all(k in amounts for k in (1003, 1004, 1005)):
            continue  # need all three macros
        if sum(amounts.get(k, 0) for k in KEEP) <= 0:
            continue  # skip empty/no-data foods
        cat = f.get("foodCategory")
        cat = cat.get("description") if isinstance(cat, dict) else cat
        out.append({
            "fdcId": f["fdcId"],
            "description": f["description"],
            "dataType": datatype,
            "foodCategory": cat,
            "foodNutrients": [
                {"nutrientId": nid, "nutrientName": KEEP[nid],
                 "unitName": "KCAL" if nid == 1008 else "G", "value": amounts[nid]}
                for nid in KEEP if nid in amounts
            ],
        })
    return out


def main() -> None:
    by_id: dict[int, dict] = {}
    for label, fname, key in SOURCES:
        with urllib.request.urlopen(BASE + fname, timeout=180) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read()))
        data = json.loads(z.read(z.namelist()[0]))
        recs = parse(data.get(key, []), label)
        for rec in recs:
            by_id[rec["fdcId"]] = rec
        print(f"  {label:<11} +{len(recs):<5} -> {len(by_id)} total")

    dest = Path(__file__).parent / "data" / "usda_full.json"
    dest.write_text(json.dumps(list(by_id.values())), encoding="utf-8")
    print(f"\nwrote {len(by_id)} foods -> {dest} ({dest.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
