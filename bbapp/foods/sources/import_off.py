"""Scale the branded food data: pull real products from Open Food Facts and write
them to data/off_full.json (which the adapter prefers when present).

OFF is the branded/barcode database — protein powders, bars, branded yogurts,
cereals, nut butters, etc. No API key needed (just a User-Agent). The catch is
data quality: OFF is crowd-sourced and full of partial/garbage entries, so this
filters hard — every kept product must have a name, all three macros, an energy
value that roughly matches its macros (Atwater sanity check), and a brand.

    python -m bbapp.foods.sources.import_off

Tune CATEGORIES / PER_CATEGORY for a bigger or smaller pull.
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://world.openfoodfacts.org/api/v2/search"
UA = "bbapp/0.1 (bodybuilding app; contact saplingfs@gmail.com)"
PER_CATEGORY = 100
PAGES = 2          # pages of PER_CATEGORY pulled per category (by popularity)

# Protein-relevant supplements + the common branded/packaged foods a lifter
# actually logs (catalog only — searchable/loggable, never auto-recommended).
CATEGORIES = [
    # supplements & high-protein
    "en:protein-powders", "en:whey-proteins", "en:protein-bars",
    "en:high-protein-yogurts", "en:greek-yogurts", "en:yogurts",
    "en:protein-milks", "en:meat-analogues", "en:tofu",
    # breakfast & grains
    "en:breakfast-cereals", "en:mueslis", "en:oat-flakes", "en:granolas",
    "en:breads", "en:pastas", "en:rices", "en:crackers",
    # fats & spreads
    "en:peanut-butters", "en:nut-butters", "en:vegetable-oils", "en:nuts",
    # dairy & drinks
    "en:cheeses", "en:plant-based-milks", "en:milks", "en:fruit-juices",
    # proteins (packaged)
    "en:canned-tuna", "en:canned-fishes", "en:hams", "en:sausages",
    "en:chicken-breasts", "en:legumes", "en:canned-beans",
    # snacks & fruit
    "en:energy-bars", "en:chocolates", "en:biscuits", "en:fresh-fruits",
    "en:dried-fruits", "en:chips-and-fries",
]


def _is_clean(name: str) -> bool:
    return bool(name) and name.isascii() and 2 < len(name) < 70


def _macros_ok(p: float, c: float, f: float, kcal: float | None) -> bool:
    if min(p, c, f) < 0 or max(p, c, f) > 100 or (p + c + f) > 105:
        return False
    if p == c == f == 0:
        return False
    atwater = 4 * p + 4 * c + 9 * f
    if kcal is None:
        return True
    return abs(atwater - kcal) <= max(40.0, 0.30 * kcal)   # reported energy is sane


def _fetch_page(cat: str, page: int) -> list[dict]:
    params = urllib.parse.urlencode({
        "categories_tags": cat,
        "fields": "code,product_name,brands,categories,serving_size,nutriments",
        "page_size": PER_CATEGORY, "page": page, "sort_by": "popularity_key",
    })
    req = urllib.request.Request(f"{API}?{params}", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp).get("products") or []


def fetch_category(cat: str) -> list[dict]:
    products: list[dict] = []
    for page in range(1, PAGES + 1):
        batch = _fetch_page(cat, page)
        products.extend(batch)
        if len(batch) < PER_CATEGORY:
            break
        time.sleep(0.5)

    out = []
    for prod in products:
        name = (prod.get("product_name") or "").strip()
        brand = (prod.get("brands") or "").strip()
        n = prod.get("nutriments") or {}
        try:
            p = float(n["proteins_100g"]); c = float(n["carbohydrates_100g"]); f = float(n["fat_100g"])
        except (KeyError, TypeError, ValueError):
            continue
        kcal = n.get("energy-kcal_100g")
        kcal = float(kcal) if isinstance(kcal, (int, float)) else None
        if not (_is_clean(name) and brand and _macros_ok(p, c, f, kcal)):
            continue
        nutr = {"proteins_100g": p, "carbohydrates_100g": c, "fat_100g": f}
        if kcal is not None:
            nutr["energy-kcal_100g"] = kcal
        out.append({
            "code": prod["code"], "product_name": name, "brands": brand,
            "categories": prod.get("categories"),
            "serving_size": prod.get("serving_size"), "nutriments": nutr,
        })
    return out


def main() -> None:
    dest = Path(__file__).parent / "data" / "off_full.json"
    # Accumulate across runs so retrying flaky/503 categories fills gaps rather
    # than overwriting what a previous run already pulled.
    by_code: dict[str, dict] = {}
    if dest.exists():
        for rec in json.loads(dest.read_text(encoding="utf-8")):
            by_code[rec["code"]] = rec
        print(f"  (seeded {len(by_code)} from existing off_full.json)")
    for cat in CATEGORIES:
        try:
            kept = fetch_category(cat)
        except Exception as e:  # noqa: BLE001
            print(f"  warn {cat}: {e}")
            kept = []
        for rec in kept:
            by_code.setdefault(rec["code"], rec)
        print(f"  {cat:<26} +{len(kept):<3} -> {len(by_code)} unique")
        time.sleep(0.5)

    dest.write_text(json.dumps(list(by_code.values()), indent=2), encoding="utf-8")
    print(f"\nwrote {len(by_code)} products -> {dest} ({dest.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
