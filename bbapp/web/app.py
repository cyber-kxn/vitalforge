"""FastAPI app: the bbapp core behind a small JSON API + the single-page UI."""

from __future__ import annotations

import datetime
import uuid
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .store import Store
from ..connect import targets_for_profile, theory_for_exercise
from ..foods import Pantry
from ..macros import MacroTargets
from ..planner import (
    Recipe,
    build_your_own,
    from_ingredients,
    from_manual_macros,
    portions_macros,
    recommend_day,
    recommend_meal,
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
# Recipes are persisted separately (so they survive a restart) but live in the
# same searchable/loggable catalog as everything else once built.
for _r in STORE.load_recipes():
    CATALOG.add_item(_r.to_food_item())


_FEDB_IMG = "https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/exercises"
# Theory tags that mark an entry as nutrition-side; everything else is training.
_NUTRITION_TAGS = {"nutrition", "protein", "calories", "carb", "carbs", "fat",
                   "energy-balance", "bulk", "cut", "fat-loss", "timing"}


# USDA names are comma-delimited descriptions, e.g. "Chicken, broilers or fryers,
# breast, meat only, cooked, roasted" or "Fish, salmon, Atlantic, farmed, cooked,
# dry heat". Cutting at the first comma (the old behaviour) collapsed every cut and
# every cooking method down to the base food — tuna and salmon both became "Fish",
# chicken breast and thigh both became "Chicken" — even though the underlying
# macros (and the data) are already specific per cut/species/prep. These segments
# carry no macro-relevant information, so they're safe to drop from the display name.
_NAME_FILLER = {
    "meat only", "all commercial varieties", "commercially prepared",
    "drained solids", "broilers or fryers", "broiler or fryer", "mature seeds",
    "not further specified", "nfs", "regular",
    "enriched",  # a fortification regulatory term, not a macro or cooking detail
}
# Cooking-method cues (matched as a substring of a segment) — always kept, since
# this is exactly the "how is it cooked" detail that changes the calorie count.
_COOKING_KW = (
    "roasted", "baked", "boiled", "grilled", "fried", "broiled", "steamed",
    "poached", "canned", "smoked", "stewed", "braised", "microwaved",
    "rotisserie", "dry heat", "moist heat", "scrambled", "raw",
)
# USDA's own lab-methodology vocabulary, not how anyone actually talks about food.
# "Dry heat"/"moist heat" are USDA's broad cooking-method *categories*, not a
# specific technique — their data genuinely doesn't track grill vs. oven vs. air
# fryer (that distinction doesn't exist in the source), so translate to the
# honest, non-overclaiming English equivalent of the category rather than
# guessing a specific method the data doesn't actually support.
_PLAIN_ENGLISH = {
    "dry heat": "baked/grilled",
    "moist heat": "boiled/steamed",
}


def _plain(segment: str) -> str:
    low = segment.lower()
    return _PLAIN_ENGLISH.get(low, segment)


def _short(name: str, max_len: int = 34) -> str:
    """A descriptive but compact name: base food + cut/species + cooking method,
    instead of just the text before the first comma. Drops generic USDA filler
    segments; a specific cooking-method segment (roasted/canned/boiled/...) is
    always kept even if it pushes past `max_len`, since that's the detail that
    actually changes the macros."""
    segs = [s.strip() for s in name.split(",") if s.strip()
            and s.strip().lower() not in _NAME_FILLER]
    if not segs:
        return name.strip()
    base, rest = segs[0], segs[1:]

    def is_cooking(s: str) -> bool:
        low = s.lower()
        return low == "cooked" or any(k in low for k in _COOKING_KW)

    cooking = [s for s in rest if is_cooking(s)]
    specific = [s for s in cooking if s.lower() != "cooked"]
    if specific:                                   # a real method beats the generic "cooked"
        cooking = specific
        rest = [s for s in rest if s.lower() != "cooked"]
    other = [s for s in rest if s not in cooking]

    kept: list[str] = []
    for s in other + cooking:                      # "what it is" first, "how it's cooked" last
        candidate = ", ".join([base, *kept, s])
        if s in cooking or len(candidate) <= max_len:
            kept.append(_plain(s) if s in cooking else s)
    return ", ".join([base, *kept])


def _exercise_images(ex) -> list[str]:
    """Start/end position diagram URLs (free-exercise-db hosts two per movement).
    Built from the source id so the bundled dataset stays image-path-free."""
    if ex.source == "fedb" and ex.source_id:
        return [f"{_FEDB_IMG}/{ex.source_id}/{n}.jpg" for n in (0, 1)]
    return []


def _theory_category(tags) -> str:
    return "nutrition" if any(t.lower() in _NUTRITION_TAGS for t in tags) else "training"


def _theory_brief(e) -> dict:
    return {"id": e.id, "title": e.title, "summary": e.summary,
            "category": _theory_category(e.tags)}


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
        "serving": round(item.typical_serving_g),   # sensible default grams to log
    }


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/sw.js")
def service_worker() -> FileResponse:
    # Served from the root (not /static/) so its scope covers the whole app.
    return FileResponse(STATIC / "sw.js", media_type="application/javascript")


# Manifest + icons (the PWA identity) live under /static/.
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/api/foods")
def foods(q: str = "", limit: int = 200) -> list[dict]:
    # Empty query -> the recommendable staples (the toggle list that steers the
    # recommender). A query -> the full catalog (so build-your-own / logging can
    # reach any of the thousands of foods).
    items = CATALOG.search(q, limit=limit) if q.strip() else CATALOG.recommendable()
    return [_food_json(it) for it in items[:limit]]


# ----- recipes (user-created; become a regular searchable/loggable food) ---
def _recipe_json(r: Recipe) -> dict:
    totals = np.array([r.protein, r.carb, r.fat])
    return {
        "id": r.id, "name": r.name,
        "instructions": list(r.instructions),
        "ingredients": [
            {"name": i.name, "grams": i.grams, "food_id": i.food_id}
            for i in r.ingredients
        ],
        "total_grams": round(r.total_grams),
        "totals": _macros_json(totals),
        "per100": _macros_json(totals * (100.0 / r.total_grams)),
    }


class RecipeIngredientReq(BaseModel):
    food_id: str
    grams: float


class CreateRecipeReq(BaseModel):
    name: str
    instructions: list[str] = []
    mode: str = "auto"                       # "auto" | "manual"
    ingredients: list[RecipeIngredientReq] = []   # auto mode: real catalog foods
    ingredient_names: list[str] = []         # manual mode: freeform/descriptive only
    protein: float = 0.0                     # manual mode
    carb: float = 0.0
    fat: float = 0.0
    serving_grams: float = 100.0             # manual mode


@app.post("/api/recipes")
def create_recipe(req: CreateRecipeReq) -> dict:
    name = req.name.strip()
    if not name:
        raise HTTPException(400, "name your recipe")
    recipe_id = f"recipe:{uuid.uuid4().hex[:10]}"
    try:
        if req.mode == "manual":
            recipe = from_manual_macros(
                name, req.ingredient_names, req.instructions,
                protein=req.protein, carb=req.carb, fat=req.fat,
                serving_grams=req.serving_grams, recipe_id=recipe_id,
            )
        else:
            picks = [(CATALOG.get(i.food_id), i.grams) for i in req.ingredients]
            recipe = from_ingredients(name, picks, req.instructions, recipe_id=recipe_id)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e)) from e
    STORE.save_recipe(recipe)
    CATALOG.add_item(recipe.to_food_item())
    return _recipe_json(recipe)


@app.get("/api/recipes")
def list_recipes() -> list[dict]:
    return [_recipe_json(r) for r in STORE.load_recipes()]


@app.get("/api/recipes/{recipe_id}")
def get_recipe(recipe_id: str) -> dict:
    for r in STORE.load_recipes():
        if r.id == recipe_id:
            return _recipe_json(r)
    raise HTTPException(404, f"no recipe {recipe_id!r}")


@app.delete("/api/recipes/{recipe_id}")
def delete_recipe(recipe_id: str) -> dict:
    STORE.delete_recipe(recipe_id)
    CATALOG.remove_item(recipe_id)
    return {"deleted": True}


class RecommendReq(BaseModel):
    protein: float
    carb: float
    fat: float
    meals: int = 3
    disabled_ids: list[str] = []
    round_to: float = 5.0
    seed: int | None = None       # set (e.g. by Regenerate) to vary the plan


@app.post("/api/recommend")
def recommend(req: RecommendReq) -> dict:
    try:
        targets = MacroTargets(req.protein, req.carb, req.fat)
        rec = recommend_day(CATALOG, targets, meals=max(1, min(req.meals, 6)),
                            disabled_ids=set(req.disabled_ids), seed=req.seed)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e

    meals = [(m.label, m.plan.used()) for m in rec.meals]
    return _plan_response(meals, rec.targets, req.round_to)


class RecommendMealReq(BaseModel):
    protein: float                # the DAY's targets — split server-side per meal
    carb: float
    fat: float
    meals: int = 3
    index: int = 0                # which meal slot to rebuild
    used_ids: list[str] = []      # foods on the other meals (keeps protein/carb varied)
    disabled_ids: list[str] = []
    round_to: float = 5.0
    seed: int | None = None


@app.post("/api/recommend-meal")
def recommend_one_meal(req: RecommendMealReq) -> dict:
    """Regenerate a single meal of the day (the per-meal Regenerate in the UI)."""
    try:
        targets = MacroTargets(req.protein, req.carb, req.fat)
        meal = recommend_meal(
            CATALOG, targets, meals=max(1, min(req.meals, 6)), index=req.index,
            seed=req.seed, disabled_ids=set(req.disabled_ids), used_ids=set(req.used_ids),
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    used = meal.plan.used()
    if req.round_to and req.round_to > 0:
        used = round_portions(used, increment=req.round_to)
    return {"label": meal.label, "foods": _portion_json(used),
            "macros": _macros_json(portions_macros(used))}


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
    out = []
    for pf in used:
        if pf.grams <= 0:
            continue
        it, f = pf.item, pf.grams / 100.0
        out.append({
            "id": it.id, "name": it.name, "short": _short(it.name),
            "grams": round(pf.grams), "role": role_of(it),
            "protein": round(it.protein * f, 1), "carb": round(it.carb * f, 1),
            "fat": round(it.fat * f, 1), "kcal": round(it.kcal * f),
        })
    return out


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
        "force": ex.force, "category": ex.category,
        "instructions": list(ex.instructions),
        "images": _exercise_images(ex),
        "theory": [_theory_brief(e) for e in theory_for_exercise(ex, HUB)[:3]],
    }


@app.get("/api/theory")
def theory(q: str = "") -> list[dict]:
    found = HUB.search(q) if q.strip() else HUB.all()
    return [
        {"id": e.id, "title": e.title, "summary": e.summary,
         "body": e.body, "tags": list(e.tags),
         "category": _theory_category(e.tags)}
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
    """Create or REPLACE the day's plan. Replanning (e.g. regenerating the meal
    suggestions mid-day) must never erase what's already been eaten."""
    book = STORE.load_logbook()
    day = DayLog(
        date=req.date,
        targets=MacroTargets(req.protein, req.carb, req.fat),
        planned=_portions_from(req.foods),
    )
    existing = book.days.get(req.date)
    if existing:
        day.eaten = existing.eaten
    book.days[req.date] = day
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


class RemoveEatenReq(BaseModel):
    date: str
    index: int          # position in the day's eaten list


@app.post("/api/log/remove-eaten")
def remove_eaten(req: RemoveEatenReq) -> dict:
    """Un-log one eaten entry (a fat-fingered portion shouldn't wreck the day)."""
    book = STORE.load_logbook()
    if req.date not in book.days:
        raise HTTPException(400, "nothing logged for this day")
    day = book.days[req.date]
    if not 0 <= req.index < len(day.eaten):
        raise HTTPException(400, f"no eaten entry at index {req.index}")
    day.eaten.pop(req.index)
    STORE.save_logbook(book)
    return _day_json(day)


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


def _save_and_return(workouts, date) -> dict:
    """Persist a workouts dict (dropping a now-empty day) and echo that day back."""
    wl = workouts.get(date)
    if wl and not wl.exercises:
        workouts.pop(date, None)
        wl = None
    STORE.save_workouts(workouts)
    return _workout_json(wl) if wl else {"exists": False, "exercises": []}


class RemoveSetReq(BaseModel):
    date: str
    exercise_id: str
    index: int


@app.post("/api/workout/remove-set")
def workout_remove_set(req: RemoveSetReq) -> dict:
    """Drop one set by position; removes the exercise if it was its last set."""
    workouts = STORE.load_workouts(LIB)
    wl = workouts.get(req.date)
    if wl:
        for le in wl.exercises:
            if le.exercise.id == req.exercise_id:
                if 0 <= req.index < len(le.sets):
                    le.sets.pop(req.index)
                if not le.sets:
                    wl.exercises.remove(le)
                break
    return _save_and_return(workouts, req.date)


class RemoveExerciseReq(BaseModel):
    date: str
    exercise_id: str


@app.post("/api/workout/remove-exercise")
def workout_remove_exercise(req: RemoveExerciseReq) -> dict:
    workouts = STORE.load_workouts(LIB)
    wl = workouts.get(req.date)
    if wl:
        wl.exercises = [le for le in wl.exercises if le.exercise.id != req.exercise_id]
    return _save_and_return(workouts, req.date)


@app.get("/api/exercise/history")
def exercise_history(id: str, before: str = "", limit: int = 5) -> list[dict]:
    """The movement's recent sessions (newest first): sets, top set, volume —
    the progression context a lifter wants next to the add-set card."""
    workouts = STORE.load_workouts(LIB)
    out = []
    for d in sorted((d for d in workouts if not before or d < before), reverse=True):
        for le in workouts[d].exercises:
            if le.exercise.id == id and le.sets:
                top = le.top_set
                out.append({
                    "date": d, "volume": le.total_volume,
                    "sets": [{"reps": s.reps, "weight": s.weight} for s in le.sets],
                    "top": {"reps": top.reps, "weight": top.weight},
                })
        if len(out) >= limit:
            break
    return out[:limit]


@app.get("/api/exercise/last")
def exercise_last(id: str, before: str = "") -> dict:
    """The most recent prior session for this movement — the 'beat your logbook'
    reference behind progressive overload. `before` excludes the current day."""
    workouts = STORE.load_workouts(LIB)
    dates = sorted(d for d in workouts if not before or d < before)
    for d in reversed(dates):
        for le in workouts[d].exercises:
            if le.exercise.id == id:
                return {"exists": True, "date": d, "volume": le.total_volume,
                        "sets": [{"reps": s.reps, "weight": s.weight} for s in le.sets]}
    return {"exists": False}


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
    import os

    import uvicorn

    # Honour $PORT (preview harness assigns one; Render/most hosts set it too).
    # HOST=0.0.0.0 exposes the app on the local network (e.g. to open it on a
    # phone during development); the safe loopback default stays otherwise.
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"),
                port=int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
