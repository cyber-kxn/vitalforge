"""Persistence for the web app — backed by SQLite.

Replaces the earlier single-file JSON store with a real (still zero-infra)
database: SQLite ships with Python, needs no server, and lives in one file.
Every row carries a `user_id`, so this is already the schema a multi-user
deployment needs — today the app just uses a single "local" user until accounts
land. The public methods return/accept the same domain objects (LogBook,
WorkoutLog) the rest of the app already speaks, so callers don't change.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from ..macros import MacroTargets
from ..planner.log import DayLog, LogBook, Portion
from ..planner.recipe import Recipe, RecipeIngredient
from ..training.log import WorkoutLog

DATA = Path(__file__).parent / "data"
DB_PATH = DATA / "bbapp.db"
DEFAULT_USER = "local"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS day_targets (
  user_id TEXT NOT NULL, date TEXT NOT NULL,
  protein REAL, carb REAL, fat REAL,
  PRIMARY KEY (user_id, date)
);
CREATE TABLE IF NOT EXISTS portions (
  user_id TEXT NOT NULL, date TEXT NOT NULL, kind TEXT NOT NULL,   -- planned | eaten
  food_id TEXT, name TEXT, p100 REAL, c100 REAL, f100 REAL, kcal100 REAL, grams REAL
);
CREATE TABLE IF NOT EXISTS workout_sets (
  user_id TEXT NOT NULL, date TEXT NOT NULL, exercise_id TEXT NOT NULL,
  reps INTEGER, weight REAL, seq INTEGER
);
CREATE TABLE IF NOT EXISTS recipes (
  user_id TEXT NOT NULL, id TEXT NOT NULL,
  name TEXT NOT NULL, instructions TEXT, ingredients TEXT,
  total_grams REAL, protein REAL, carb REAL, fat REAL, kcal REAL,
  PRIMARY KEY (user_id, id)
);
"""


class Store:
    def __init__(self, db_path: str | Path = DB_PATH) -> None:
        self.db_path = Path(db_path)

    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.executescript(_SCHEMA)
        return conn

    # -- nutrition log ------------------------------------------------------
    def load_logbook(self, user_id: str = DEFAULT_USER) -> LogBook:
        book = LogBook()
        with closing(self._conn()) as conn:
            for date, p, c, f in conn.execute(
                "SELECT date, protein, carb, fat FROM day_targets WHERE user_id=?",
                (user_id,),
            ).fetchall():
                day = DayLog(date=date, targets=MacroTargets(p, c, f))
                for kind, fid, name, p100, c100, f100, k100, grams in conn.execute(
                    "SELECT kind, food_id, name, p100, c100, f100, kcal100, grams "
                    "FROM portions WHERE user_id=? AND date=?",
                    (user_id, date),
                ):
                    port = Portion(fid, name, (p100, c100, f100), grams, k100)
                    (day.planned if kind == "planned" else day.eaten).append(port)
                book.days[date] = day
        return book

    def save_logbook(self, book: LogBook, user_id: str = DEFAULT_USER) -> None:
        with closing(self._conn()) as conn, conn:
            conn.execute("DELETE FROM day_targets WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM portions WHERE user_id=?", (user_id,))
            for date, day in book.days.items():
                t = day.targets
                conn.execute(
                    "INSERT INTO day_targets VALUES (?,?,?,?,?)",
                    (user_id, date, t.protein, t.carb, t.fat),
                )
                for kind, ports in (("planned", day.planned), ("eaten", day.eaten)):
                    for po in ports:
                        conn.execute(
                            "INSERT INTO portions "
                            "(user_id,date,kind,food_id,name,p100,c100,f100,kcal100,grams) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (user_id, date, kind, po.food_id, po.name,
                             po.per100[0], po.per100[1], po.per100[2],
                             po.kcal_per_100g, po.grams),
                        )

    # -- workouts -----------------------------------------------------------
    def load_workouts(self, library, user_id: str = DEFAULT_USER) -> dict[str, WorkoutLog]:
        out: dict[str, WorkoutLog] = {}
        with closing(self._conn()) as conn:
            rows = conn.execute(
                "SELECT date, exercise_id, reps, weight FROM workout_sets "
                "WHERE user_id=? ORDER BY date, seq",
                (user_id,),
            ).fetchall()
        for date, exid, reps, weight in rows:
            try:
                ex = library.get(exid)
            except KeyError:
                continue  # exercise dropped from the dataset — skip its rows
            wl = out.get(date) or WorkoutLog(date=date)
            wl.log_set(ex, reps, weight)
            out[date] = wl
        return out

    def save_workouts(self, workouts: dict[str, WorkoutLog],
                      user_id: str = DEFAULT_USER) -> None:
        with closing(self._conn()) as conn, conn:
            conn.execute("DELETE FROM workout_sets WHERE user_id=?", (user_id,))
            for date, wl in workouts.items():
                seq = 0
                for le in wl.exercises:
                    for s in le.sets:
                        conn.execute(
                            "INSERT INTO workout_sets "
                            "(user_id,date,exercise_id,reps,weight,seq) VALUES (?,?,?,?,?,?)",
                            (user_id, date, le.exercise.id, s.reps, s.weight, seq),
                        )
                        seq += 1

    # -- recipes --------------------------------------------------------------
    def load_recipes(self, user_id: str = DEFAULT_USER) -> list[Recipe]:
        with closing(self._conn()) as conn:
            rows = conn.execute(
                "SELECT id, name, instructions, ingredients, total_grams, "
                "protein, carb, fat, kcal FROM recipes WHERE user_id=? ORDER BY name",
                (user_id,),
            ).fetchall()
        out = []
        for id_, name, instr, ing, total_grams, protein, carb, fat, kcal in rows:
            ingredients = tuple(RecipeIngredient(**d) for d in json.loads(ing))
            out.append(Recipe(
                id=id_, name=name, ingredients=ingredients,
                instructions=tuple(json.loads(instr)), total_grams=total_grams,
                protein=protein, carb=carb, fat=fat, kcal=kcal,
            ))
        return out

    def save_recipe(self, recipe: Recipe, user_id: str = DEFAULT_USER) -> None:
        ingredients = [
            {"name": i.name, "grams": i.grams, "food_id": i.food_id}
            for i in recipe.ingredients
        ]
        with closing(self._conn()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO recipes "
                "(user_id,id,name,instructions,ingredients,total_grams,protein,carb,fat,kcal) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (user_id, recipe.id, recipe.name, json.dumps(list(recipe.instructions)),
                 json.dumps(ingredients), recipe.total_grams,
                 recipe.protein, recipe.carb, recipe.fat, recipe.kcal),
            )

    def delete_recipe(self, recipe_id: str, user_id: str = DEFAULT_USER) -> None:
        with closing(self._conn()) as conn, conn:
            conn.execute("DELETE FROM recipes WHERE user_id=? AND id=?", (user_id, recipe_id))
