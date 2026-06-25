# Macro solver — prototype (build order, step 1)

> **Note:** this is the frozen step-1 proof. The validated engine now lives and
> grows in [`../../bbapp/macros`](../../bbapp/macros) — start there for the living
> code. This folder is kept as the isolated experiment that proved it.
> (One difference: the canonical copy lowered the default `reg` to `1e-6` after
> integrating real USDA serving sizes; this prototype tracks that value.)

The one engine the whole nutrition pillar rides on. Given a set of foods and
macro-gram targets, it finds **how many grams of each food** to eat.

> **Build-your-own** and **Recommender** are the *same call* with the inputs
> swapped. Build-your-own: the user picks the foods. Recommender: the app picks
> the foods first, then hands the same list to the same solver. Build it once.

This is deliberately a standalone, stack-agnostic prototype: pure Python + numpy
+ scipy, no app, no database. The goal is to **prove the maths works** before
anything app-shaped gets built around it. The formulation (a small weighted
least-squares / linear program) ports cleanly to JS, Swift, or Kotlin later.

## Run it

```sh
pip install -r requirements.txt
python demo.py          # walks through 5 scenarios, prints the plans
python test_solver.py   # 9 assertions (also works under pytest)
```

## What's here

| file             | what it is                                                        |
|------------------|-------------------------------------------------------------------|
| `model.py`       | `Food` (macros per 100 g) and `MacroTargets` (grams). Plus `targets_from_calories`. |
| `solver.py`      | the engine: `solve_lsq` (default) and `solve_lp` (comparison).    |
| `foods.py`       | a small hand-entered food table — stand-in for the real DB.       |
| `demo.py`        | runnable proof, 5 scenarios.                                       |
| `test_solver.py` | assertions that pin the behaviour down.                           |

## Two design decisions baked in

**1. Calories are derived, not an independent target.** Protein/carb/fat carry
4/4/9 kcal per gram, so once macro grams are set, calories are *determined*. A
"calories + split" UI is just a different way to enter the same thing —
`targets_from_calories` converts it, and the solver only ever sees macro grams.
This stops the calorie slider and the split sliders from silently contradicting
each other.

**2. The system is under-determined, and choosing *which* solution to return is
the real work.** With N foods and only 3 macro targets (N > 3), infinitely many
gram-combinations hit the macros. Two strategies, both provided:

- **`solve_lsq` — bounded least-squares (recommended).** Minimises weighted
  macro error plus a small ridge term that keeps portions near "a normal number
  of servings". Spreads food across the plate instead of dumping 400 g on one
  item, and — crucially — when a target is unreachable it returns the *closest*
  plan instead of failing. This is the right default for a planner UX.
- **`solve_lp` — linear program (for contrast).** Hit every macro within a
  tolerance band; among all such plans, minimise total grams (most compact
  meal). Tends to use few foods and reports *infeasible* when the band can't be
  met. Useful to compare against.

Both honour per-food lower/upper gram bounds (force a food in, cap the oil, set
a realistic veg ceiling, etc).

## Proven by the demo / tests

- Feasible targets land within **~0.1–0.4%** of every macro.
- Per-food bounds are respected exactly (floors and caps).
- The recommender path (app-picked foods) uses the identical engine and lands
  the same target.
- Infeasible targets **degrade gracefully**: `solve_lsq` returns the closest
  plan and never raises; `solve_lp` reports `feasible == False`.
- `feasible` means the same thing for both engines — *every macro hit within
  `FEASIBLE_TOL`* (default 2%) — so callers can gate on it uniformly. When it's
  `False`, `status` says how far off (and flags any food pinned at its gram cap).
- A **zero macro target** (keto carb=0, set via a 0% split) is handled: that
  macro is weighted like a typical one, so it can't crowd protein/fat out, and
  any unavoidable overshoot lands there and is reported as a finite percentage.
- Bad inputs fail fast: empty food list, bounds/priority of the wrong length,
  `typical_serving <= 0`, negative macros, or a negative split percentage all
  raise a clear `ValueError` instead of a deep numpy/scipy error.

## Tuning knobs (in `solve_lsq`)

- `macro_priority=[p, c, f]` — weight hitting one macro over the others (e.g.
  bump protein for a bodybuilder who cares most about hitting it).
- `reg` — strength of the realism/ridge term. Small by default; it's a
  tie-breaker, not meant to fight the target.
- `anchor` — grams each food is pulled toward (default 0 → smallest sensible
  portions). Penalty is measured in *servings*, so high-volume foods (veg)
  aren't unfairly suppressed.

## Known edges / next steps for this engine

- **Realistic rounding** (e.g. eggs in whole units, scoops of whey) — currently
  continuous grams. A mixed-integer pass or post-rounding would handle it.
- **Per-meal split** — this solves one bucket of macros; the planner's
  "meals/day" slider means solving per meal (or splitting targets across meals).
- **Food selection for the recommender** — `demo.py` ships a deliberately dumb
  picker (densest protein/carb/fat + a veg). A real recommender (variety,
  preferences, the on/off toggles from the spec) sits *on top of* this solver,
  not inside it.
