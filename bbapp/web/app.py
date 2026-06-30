"""FastAPI app: the bbapp core behind a small JSON API + the single-page UI."""

from __future__ import annotations

import datetime
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .store import Store
from ..connect import targets_for_profile
from ..foods import Pantry
from ..macros import MacroTargets
from ..planner import (
    build_your_own,
    portions_macros,
    recommend_day,
    role_of,
    round_portions,
)
from ..planner.log import DayLog, Portion
from ..theory import TheoryHub
from ..training import ExerciseLibrary, WorkoutLog

app = FastAPI(title="bbapp")
STATIC = Path(__file__).parent / "static"

# Built once — the datasets are small and read-only.
LIB = ExerciseLibrary.from_default()
HUB = TheoryHub.from_default()
STORE = Store()
# Load the full food catalog once (it's large + read-only); per-request toggles
# are passed as disabled_ids rather than mutating this shared instance.
CATALOG = Pantry.from_default()


def _short(name: str) -> str:
    return name.split(",")[0].strip()


def _food_json(item) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "short": _short(item.name),
        "source": item.source,
        "protein": round(item.protein, 1),
        "carb": round(item.carb, 1),
        "fat": round(item.fat, 1),
        "kcal": round(item.kcal),
    }


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/foods")
def foods(q: str = "", limit: int = 200) -> list[dict]:
    # Empty query -> the recommendable staples (the toggle list that steers the
    # recommender). A query -> the full catalog (so build-your-own / logging can
    # reach any of the thousands of foods).
    items = CATALOG.search(q, limit=limit) if q.strip() else CATALOG.recommendable()
    return [_food_json(it) for it in items[:limit]]


class RecommendReq(BaseModel):
    protein: float
    carb: float
    fat: float
    meals: int = 3
    disabled_ids: list[str] = []
    round_to: float = 5.0


@app.post("/api/recommend")
def recommend(req: RecommendReq) -> dict:
    try:
        targets = MacroTargets(req.protein, req.carb, req.fat)
        rec = recommend_day(CATALOG, targets, meals=max(1, min(req.meals, 6)),
                            disabled_ids=set(req.disabled_ids))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e

    meals = [(m.label, m.plan.used()) for m in rec.meals]
    return _plan_response(meals, rec.targets, req.round_to)


class BuildReq(BaseModel):
    food_ids: list[str]
    protein: float
    carb: float
    fat: float
    round_to: float = 5.0


@app.post("/api/build")
def build(req: BuildReq) -> dict:
    """Build-your-own: caller picks the foods, the solver finds the grams."""
    try:
        foods = [CATALOG.get(i) for i in req.food_ids]
    except KeyError as e:
        raise HTTPException(400, str(e)) from e
    if not foods:
        raise HTTPException(400, "pick at least one food to build a plan")
    targets = MacroTargets(req.protein, req.carb, req.fat)
    plan = build_your_own(foods, targets)
    return _plan_response([("Your plan", plan.used())], targets, req.round_to)


def _portion_json(used) -> list[dict]:
    return [
        {"id": pf.item.id, "name": pf.item.name, "short": _short(pf.item.name),
         "grams": round(pf.grams), "role": role_of(pf.item)}
        for pf in used if pf.grams > 0
    ]


def _plan_response(meals, targets, round_to) -> dict:
    """Shared shape for /api/recommend and /api/build: meals (each a list of
    rounded portions) + day totals vs target + an accuracy badge."""
    out = []
    day = np.zeros(3)
    for label, used in meals:
        if round_to and round_to > 0:
            used = round_portions(used, increment=round_to)
        macros = portions_macros(used)
        day += macros
        out.append({"label": label, "foods": _portion_json(used),
                    "macros": _macros_json(macros)})
    tgt = targets.grams
    denom = np.where(tgt > 1e-9, tgt, 1.0)
    worst = float(np.max(np.abs(day - tgt) / denom) * 100)
    return {
        "meals": out,
        "target": _macros_json(tgt),
        "achieved": _macros_json(day),
        "worst_pct": round(worst, 1),
        "hit": worst <= 5.0,
    }


def _macros_json(g) -> dict:
    p, c, f = float(g[0]), float(g[1]), float(g[2])
    return {"protein": round(p), "carb": round(c), "fat": round(f),
            "kcal": round(4 * p + 4 * c + 9 * f)}


@app.get("/api/profile")
def profile(bodyweight: float, goal: str = "maintain", activity: str = "moderate") -> dict:
    try:
        rx = targets_for_profile(bodyweight, goal, activity, hub=HUB)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    t = rx.targets
    kcal = t.kcal or 1.0
    return {
        "macros": _macros_json(t.grams),
        "split": {
            "protein_pct": round(4 * t.protein / kcal * 100),
            "carb_pct": round(4 * t.carb / kcal * 100),
            "fat_pct": round(9 * t.fat / kcal * 100),
        },
        "maintenance_kcal": round(rx.maintenance_kcal),
        "rationale": [{"title": e.title, "summary": e.summary} for e in rx.rationale],
    }


@app.get("/api/exercises")
def exercises(q: str = "") -> list[dict]:
    found = LIB.search(q) if q.strip() else LIB.all()
    return [
        {"id": ex.id, "name": ex.name,
         "primary": list(ex.primary_muscles), "equipment": ex.equipment,
         "mechanic": ex.mechanic}
        for ex in found
    ]


@app.get("/api/exercise")
def exercise(id: str) -> dict:
    try:
        ex = LIB.get(id)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    return {
        "id": ex.id, "name": ex.name,
        "primary": list(ex.primary_muscles), "secondary": list(ex.secondary_muscles),
        "equipment": ex.equipment, "mechanic": ex.mechanic, "level": ex.level,
        "instructions": list(ex.instructions),
    }


@app.get("/api/theory")
def theory(q: str = "") -> list[dict]:
    found = HUB.search(q) if q.strip() else HUB.all()
    return [
        {"id": e.id, "title": e.title, "summary": e.summary,
         "body": e.body, "tags": list(e.tags)}
        for e in found
    ]


# ----- nutrition logging (planned vs eaten, persisted) ---------------------
class LogPlanReq(BaseModel):
    date: str
    foods: list[dict]              # [{food_id, grams}, ...]
    protein: float
    carb: float
    fat: float


def _portions_from(foods: list[dict]) -> list[Portion]:
    try:
        return [Portion.from_item(CATALOG.get(f["food_id"]), float(f["grams"])) for f in foods]
    except KeyError as e:
        raise HTTPException(400, str(e)) from e


def _day_json(day: DayLog) -> dict:
    def foods(ps):
        return [{"name": p.name, "short": _short(p.name), "grams": round(p.grams)} for p in ps]
    return {
        "exists": True, "date": day.date,
        "target": _macros_json(day.targets.grams),
        "planned": _macros_json(day.planned_macros()),
        "eaten": _macros_json(day.eaten_macros()),
        "planned_foods": foods(day.planned),
        "eaten_foods": foods(day.eaten),
    }


@app.post("/api/log/plan")
def log_plan(req: LogPlanReq) -> dict:
    book = STORE.load_logbook()
    book.days[req.date] = DayLog(
        date=req.date,
        targets=MacroTargets(req.protein, req.carb, req.fat),
        planned=_portions_from(req.foods),
    )
    STORE.save_logbook(book)
    return _day_json(book.days[req.date])


class EatReq(BaseModel):
    date: str
    food_id: str
    grams: float


@app.post("/api/log/eat")
def log_eat(req: EatReq) -> dict:
    book = STORE.load_logbook()
    if req.date not in book.days:
        raise HTTPException(400, "log a plan for this day first")
    book.days[req.date].eaten.append(_portions_from([{"food_id": req.food_id, "grams": req.grams}])[0])
    STORE.save_logbook(book)
    return _day_json(book.days[req.date])


class DateReq(BaseModel):
    date: str


@app.post("/api/log/eat-as-planned")
def eat_as_planned(req: DateReq) -> dict:
    book = STORE.load_logbook()
    if req.date not in book.days:
        raise HTTPException(400, "log a plan for this day first")
    book.eat_as_planned(req.date)
    STORE.save_logbook(book)
    return _day_json(book.days[req.date])


@app.get("/api/log/{date}")
def get_log(date: str) -> dict:
    book = STORE.load_logbook()
    return _day_json(book.days[date]) if date in book.days else {"exists": False}


# ----- workout logging -----------------------------------------------------
class WorkoutSetReq(BaseModel):
    date: str
    exercise_id: str
    reps: int
    weight: float


def _workout_json(wl: WorkoutLog) -> dict:
    return {
        "exists": True, "date": wl.date, "total_volume": wl.total_volume,
        "exercises": [
            {"id": le.exercise.id, "name": le.exercise.name,
             "volume": le.total_volume,
             "sets": [{"reps": s.reps, "weight": s.weight} for s in le.sets]}
            for le in wl.exercises
        ],
    }


@app.post("/api/workout/set")
def workout_set(req: WorkoutSetReq) -> dict:
    try:
        ex = LIB.get(req.exercise_id)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    workouts = STORE.load_workouts(LIB)
    wl = workouts.get(req.date) or WorkoutLog(date=req.date)
    wl.log_set(ex, req.reps, req.weight)
    workouts[req.date] = wl
    STORE.save_workouts(workouts)
    return _workout_json(wl)


@app.get("/api/workout/{date}")
def get_workout(date: str) -> dict:
    workouts = STORE.load_workouts(LIB)
    wl = workouts.get(date)
    return _workout_json(wl) if wl else {"exists": False, "exercises": []}


# ----- dashboard / progress (read across days) -----------------------------
@app.get("/api/today")
def today() -> dict:
    date = datetime.date.today().isoformat()
    book = STORE.load_logbook()
    if date not in book.days:
        return {"date": date, "has_plan": False}
    return {"date": date, "has_plan": True, **_day_json(book.days[date])}


@app.get("/api/history")
def history(days: int = 14) -> list[dict]:
    book = STORE.load_logbook()
    return [
        {"date": d,
         "target": _macros_json(book.days[d].targets.grams),
         "planned": _macros_json(book.days[d].planned_macros()),
         "eaten": _macros_json(book.days[d].eaten_macros())}
        for d in sorted(book.days)[-days:]
    ]


@app.get("/api/workout-history")  # NB: hyphen, not /workout/history (clashes with /workout/{date})
def workout_history(days: int = 30) -> list[dict]:
    workouts = STORE.load_workouts(LIB)
    out = []
    for d in sorted(workouts)[-days:]:
        wl = workouts[d]
        out.append({
            "date": d, "volume": wl.total_volume,
            "sets": sum(len(le.sets) for le in wl.exercises),
            "exercises": [le.exercise.name for le in wl.exercises],
        })
    return out


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
