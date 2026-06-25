"""Provenance script: pull the full free-exercise-db and write it (minus image
paths) to data/exercises_full.json.

free-exercise-db (github.com/yuhonas/free-exercise-db) is public-domain. Kept
in-repo so the dataset is reproducible. The app reads the JSON; it never calls
the network. Run:  python fetch_free_exercise_db.py
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

URL = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/dist/exercises.json"
KEEP = ("id", "name", "force", "level", "mechanic", "equipment",
        "primaryMuscles", "secondaryMuscles", "instructions", "category")


def main() -> None:
    with urllib.request.urlopen(URL, timeout=60) as resp:
        raw = json.load(resp)
    trimmed = [{k: ex.get(k) for k in KEEP if k in ex} for ex in raw]
    dest = Path(__file__).parent / "data" / "exercises_full.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(trimmed), encoding="utf-8")
    print(f"wrote {len(trimmed)} exercises -> {dest} ({dest.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
