# VitalForge

An all-in-one bodybuilding app: **nutrition** (the hero — a portion solver that
turns macro targets into real meals), **training** (log a movement, instantly
see its form, diagram and history), and a **theory hub** (the why), all wired
together. Python core + FastAPI JSON API + a single-file mobile web UI that
installs on Android as a PWA.

## Run

Requires Python 3.12+ (this machine: `C:\Users\Kane\AppData\Local\Programs\Python\Python312\python.exe`, not on PATH).

```bash
pip install -r requirements.txt

# from the repo root
PYTHONPATH=. python -m bbapp.web          # http://127.0.0.1:8000
PYTHONPATH=. python -m bbapp.cli          # terminal walkthrough of the whole core
PYTHONPATH=. python -m bbapp.tests.run_all
```

Environment: `PORT` (default 8000), `HOST` (default `127.0.0.1`; set `0.0.0.0`
to reach the app from another device on your network during development).

## Tests — run them after every change

```bash
PYTHONPATH=. python -m bbapp.tests.run_all
```

Six suites (nutrition, training, theory, connect, web, recipe). All green is
the bar; several tests are regressions for real bugs that shipped once —
don't delete them.

## Android / PWA

The web app is a full PWA: manifest + icons (`bbapp/web/static/manifest.json`,
`static/icons/`) + a root-scoped service worker (`static/sw.js`).

**Install on a phone** requires HTTPS (browsers only enable service workers on
secure origins), so: deploy first (below), open the URL in Chrome on Android →
menu → **Install app**. Fullscreen, home-screen icon, splash, long-press
shortcuts (Log food / Train), offline shell. A Play-Store package can be
generated later from the same deployed URL with PWABuilder — no code changes.

For quick device testing without a deploy: `HOST=0.0.0.0 PYTHONPATH=. python
-m bbapp.web`, then open `http://<pc-ip>:8000` on the phone. The app works;
install/offline are disabled on plain HTTP by browser policy.

### Service-worker rules (read before touching sw.js)

- `/api/*` is **never cached** — data is always live.
- Navigations are **network-first**; the cached shell is only an offline
  fallback. A deploy therefore reaches every user on their next open — do not
  change this to cache-first, that's how PWAs get wedged on stale UI forever.
- **Bump `VERSION` in `sw.js`** whenever static assets change; old caches are
  deleted on activate.

## Deploy

`render.yaml` + `Dockerfile` are ready: connect the repo at
https://dashboard.render.com/blueprints and Render builds and serves it (free
plan). Note: the free plan's filesystem is ephemeral — the SQLite database
resets on redeploy. Attach a Render Disk (or move to Postgres) before relying
on it for real logs.

## Architecture (one paragraph)

Every pillar has the same shape: a canonical schema, one adapter per data
source, and a repository (`foods/` → `Pantry`, `training/` → `ExerciseLibrary`,
`theory/` → `TheoryHub`). The macro engine (`macros/`) solves grams from
targets; the planner (`planner/`) builds days/meals on top of it (recommender =
build-your-own with the food selection automated) and user recipes become
ordinary catalog foods. `connect.py` is the only cross-pillar module. The web
layer (`web/`) is a thin JSON API over those objects plus one static
`index.html`; state persists to SQLite (`web/store.py`, per-user rows, single
"local" user until accounts land).

## Data accuracy ground rules

Auto-generated meals draw **only** from verified sources: curated USDA staples
(`usda_sample.json`, each traceable to a USDA FDC id) and FDC-verified branded
staples. The big searchable catalog (~15k foods incl. Open Food Facts imports)
is loggable but never auto-recommended. Keep it that way: if you add foods to
the recommendable set, they must be traceable to a source of record.

## Known gaps

- Auth/accounts (schema is multi-user ready; app uses one "local" user).
- Water tracking is browser-local only.
- Exercise diagrams load from GitHub at runtime (offline → hidden).
- The recommender trades a few % of macro precision for realistic meals on
  extreme profiles (worst measured ~7–9% on small-bodyweight bulks).
