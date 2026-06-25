"""bbapp — the living nutrition core for the bodybuilding app.

Step 1 proved the portion solver in isolation (see prototypes/macro_solver).
This package is where that validated engine now lives and grows. Layers:

    macros/   the portion solver + macro model (the engine everything rides on)
    foods/    canonical food schema + per-source adapters + the pantry repository
    planner/  build-your-own meal planning (uses the solver) + food logging

Nothing here commits to an app/UI stack — it's the headless core a web or mobile
front-end will sit on top of later.
"""
