# bbapp — the bodybuilding app core (build order steps 1–7)

The living, headless core for all three pillars — nutrition, training, theory —
and the connections between them. No UI, no app stack: just the engine a web or
mobile front-end will sit on later. Step 1 proved the portion solver in isolation
(`../prototypes/macro_solver`); everything since lives and grows here.

**Status: all seven build-order steps done; 38 tests passing.**

## Run it

```sh
# from the bodybuilding-app/ directory (so `bbapp` is importable):
PYTHONPATH=. python -m bbapp.cli              # end-to-end walkthrough, all pillars
PYTHONPATH=. python -m bbapp.tests.run_all    # every suite (also pytest-compatible)

# web UI (needs: pip install fastapi "uvicorn[standard]"):
PYTHONPATH=. python -m bbapp.web              # then open http://127.0.0.1:8000
```

On Windows PowerShell: `$env:PYTHONPATH="."; python -m bbapp.cli`.

## Web UI (`bbapp/web/`)

A FastAPI backend exposes the core as a small JSON API and serves a single-page,
dark-themed UI (vanilla HTML/CSS/JS — no build step). Stack chosen so the front
end reuses the Python core with zero porting and needs no JS toolchain. Three
tabs: **Nutrition** (set targets or pull them from a training profile → generate
a meal-by-meal day with macro progress bars + an on-target badge; toggle foods
on/off), **Training** (search a movement → form instructions), **Theory**
(searchable principles). Endpoints in `web/app.py`; UI in `web/static/index.html`.

## Layout

```
bbapp/
  macros/     portion solver + macro model — the engine the nutrition pillar rides on
  foods/      FoodItem schema + per-source adapters (USDA, Open Food Facts) + Pantry
  planner/    build_your_own + recommend_day (both use the solver) + LogBook
  training/   Exercise schema + free-exercise-db adapter + ExerciseLibrary + WorkoutLog
  theory/     curated, tagged TopicEntry content + TheoryHub
  connect.py  step 7: the pillars feeding each other (the ONLY cross-pillar module)
  cli.py      the end-to-end demo · tests/
```

Every pillar has the **same shape** — a canonical schema, a per-source adapter,
a repository — so the codebase reads uniformly and a new data source is always
"write one `load()`".

## Pillar 1 — Nutrition (steps 1–4)

The hero. Two modes over **one engine**: build-your-own (you pick the foods) and
the recommender (the app picks them) both call the same `solve_lsq`.

- **Solver** (`macros/`) — bounded least-squares finds grams to hit macro targets;
  degrades gracefully when a target is unreachable; handles keto/zero targets.
- **Data layer** (`foods/`) — one `FoodItem` schema (per 100 g); **USDA** adapter
  (clean whole foods) and **Open Food Facts** adapter (branded/barcode) behind one
  `FoodSource` interface; the `Pantry` merges them with namespaced ids and offers
  search + enable/disable toggles.
- **Build-your-own + logging** (`planner/`) — solve a chosen food list; log planned
  vs eaten with *adherence* and *outcome* readings; persists to JSON.
- **Recommender** (`planner/recommender.py`) — **role-templated selection**: split
  the day across N meals, fill protein/carb/fat/veg slots from the *enabled* pantry
  with rotation for variety, solve each meal. Hits a daily target to ~0.01%.

## Pillar 2 — Training (step 5)

`training/` — log the movement you're doing and instantly get its form card
(`WorkoutLog.log_set` returns `Exercise.form_brief()`). Library search and filters
by muscle/equipment, backed by a free-exercise-db adapter. Workouts persist.

## Pillar 3 — Theory (step 6)

`theory/` — the only pillar with no dataset, so the content is written and curated
here. A searchable `TheoryHub` of principles, each **tagged** with the same
vocabulary the other pillars use (protein, calories, compound, hypertrophy, …).

## Connecting them (step 7)

`connect.py` is thin and the only place pillars import each other:

- **training → nutrition:** `targets_for_profile(bodyweight, goal, activity)`
  derives macro targets and attaches the theory that justifies them. Feed the
  result straight into `recommend_day` for a training-driven meal plan.
- **theory in context:** `theory_for_exercise` / `theory_for_targets` surface the
  right principle next to the movement you're doing or the macros you're setting.

## Decisions & lessons (kept on purpose)

- **USDA first** — bodybuilding runs on whole foods; USDA is clean and curated.
  Open Food Facts is the branded/barcode second source, not the foundation.
- **Recommender scope = role-templated selection** — bounded and shippable, not
  open-ended generation. The selection layer can get smarter later; the solver
  underneath never changes.
- **`reg` tuning** — the solver's realism ridge was over-tuned to hand-set 150 g
  servings and undershot a 210 g protein target by 17% once real USDA 100 g
  servings replaced them. Dropping the default to `1e-6` made it a near-pure
  tie-breaker (accuracy ~0.2%, plate still spreads). The ridge must never fight
  the target, whatever the serving-size data says.

## Bundled data (provenance)

All three datasets are small curated snapshots in their sources' authentic shapes,
so adapters are exercised against real record structures while the app stays
offline:

- `foods/sources/data/usda_sample.json` — ~18 USDA SR Legacy staples (FDC shape).
  `fetch_usda_sample.py` refreshes live (needs a free FDC API key; the build hit
  DEMO_KEY's rate limit, so the snapshot was hand-curated from SR Legacy values).
- `foods/sources/data/off_sample.json` — branded items in Open Food Facts shape.
- `training/sources/data/exercises_sample.json` — common lifts in free-exercise-db
  shape, with real form instructions.

## Realism pass (done)

- **Per-role minimum portions** — the recommender floors each role (veg 80 g,
  protein/carb 40 g, fat 5 g) via solver lower bounds, so chosen foods appear as
  real servings instead of the veg slot collapsing to ~3 g. Daily target still
  lands ~0.01%. (`recommend_day(..., role_minimums=...)`.)
- **Practical rounding** (`planner/practical.py`) — `round_portions` snaps a solved
  plan to a clean gram increment (default 5 g) or whole units (eggs, scoops),
  reporting the small macro drift instead of hiding it.
- **Per-meal weighting** — `recommend_day(..., weights=[1, 1, 2])` for a bigger
  dinner, etc.

## Deploy

A `Dockerfile`, `requirements.txt`, and `.dockerignore` live at the project root.

```sh
docker build -t bbapp .
docker run -p 8000:8000 bbapp        # -> http://localhost:8000
```

The image runs `uvicorn bbapp.web.app:app` and honours `$PORT`, so it drops onto
Render / Railway / Fly.io as-is (point the platform at the Dockerfile). One caveat:
the log/workout JSON under `bbapp/web/data/` is container-ephemeral — attach a
volume or swap `web/store.py` for a database before relying on persistence in prod.

## Status / next

Done: all 7 build-order steps, realism pass, a web UI with **both** nutrition modes
(recommend + build-your-own), nutrition + workout logging persisted through the UI,
the **full ~870-exercise** free-exercise-db, and deploy artifacts. **43 tests pass.**

Next:
- **Scale the food data:** full USDA / Open Food Facts imports (large; needs an
  FDC API key + a real datastore) behind the existing adapters.
- **Per-user accounts + a database** to replace the single-user JSON store.
- The macro engine is duplicated in `../prototypes/macro_solver` (the frozen
  step-1 proof) and `macros/` (canonical, living) — retire the prototype copy
  when it stops earning its keep.
