"""The portion solver — the one engine the whole nutrition pillar rides on.

Given a set of foods and macro-gram targets, find how many grams of each food
to eat. "Build-your-own" and "Recommender" are the SAME call with the inputs
swapped: in build-your-own the caller picks the foods; in recommender the app
picks them first, then hands the same list here.

The hard part is not "call a library". With N foods and only 3 macro targets,
the system is under-determined (N > 3) — infinitely many gram-combinations hit
the macros. So the real design question is *which* of those solutions to return.
We answer it two ways and let you compare:

  solve_lsq  (default, recommended)
      Bounded least-squares. Minimise weighted macro error, plus a small ridge
      term that keeps portions near "a normal number of servings". This degrades
      gracefully when the target is unreachable (it returns the closest hit
      instead of failing) and spreads food across the plate instead of dumping
      400 g onto one item. This is the UX you want for a planner.

  solve_lp   (alternative, for comparison)
      Linear program: hit every macro within a tolerance band, and among all
      such plans minimise total grams (the most "compact" meal). Vertex
      solutions tend to be sparse — it'll happily use only 2-3 foods and zero
      the rest, and it reports infeasible (rather than "closest") when the band
      can't be met. Useful to see the contrast.

Both honour per-food lower/upper gram bounds (force a food in, cap the oil, etc).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from typing import Sequence

import numpy as np
from scipy.optimize import linprog, lsq_linear

from .model import KCAL, Food, MacroTargets

MACRO_NAMES = ("protein", "carb", "fat")

# A plan counts as having "hit" the target if its worst macro is within this
# fraction of target. Used to give solve_lsq a meaningful `feasible` flag.
FEASIBLE_TOL = 0.02


def _macro_matrix(foods: Sequence[Food]) -> np.ndarray:
    """3 x N matrix A where A[m, i] = grams of macro m per 1 g of food i."""
    return np.array([f.per_gram() for f in foods]).T


def _error_denom(target_grams: np.ndarray) -> np.ndarray:
    """Per-macro denominator for measuring relative macro error (and weighting).

    Macro errors are scored *relatively* — as a fraction of that macro's target —
    so all three matter equally regardless of magnitude. That's undefined when a
    target is zero (e.g. a keto carb=0) and, naively patched with denom=1, makes
    the zero macro's weight explode (~b^2 too large) and crowd protein/fat out of
    the plan.

    The fix touches only zero targets: a nonzero target keeps its own value (true
    relative error, unchanged for every normal plan), and a zero target borrows
    the *mean of the nonzero targets* — so it's respected like a typical macro but
    can never dominate or produce an undefined percentage. Used for both the
    solver weighting and the reported error, so the two always agree.
    """
    b = np.abs(np.asarray(target_grams, dtype=float))
    zero = b <= 1e-9
    nonzero = b[~zero]
    denom = b.copy()
    # A zero target has no relative scale, so lend it the mean of the nonzero
    # targets — weighted like a typical macro. Only if *every* target is zero is
    # there no scale to borrow; fall back to 1 g there (the sole constant case).
    denom[zero] = nonzero.mean() if nonzero.size else 1.0
    return denom


@dataclass
class Solution:
    """Result of a solve: grams per food, plus what those grams actually deliver."""

    foods: list[Food]
    grams: np.ndarray
    targets: MacroTargets
    method: str
    feasible: bool          # did the plan hit every macro within tolerance?
    status: str             # solver's own status message

    @cached_property
    def achieved(self) -> np.ndarray:
        """[protein, carb, fat] grams actually delivered by this plan.

        Cached: the foods/grams are fixed once a Solution is built, so the 3xN
        matrix is built only once instead of on every property/report access.
        """
        return _macro_matrix(self.foods) @ self.grams

    @property
    def achieved_kcal(self) -> float:
        return float(KCAL @ self.achieved)

    @property
    def macro_error(self) -> np.ndarray:
        """Signed grams over/under target for each macro (achieved - target)."""
        return self.achieved - self.targets.grams

    @property
    def max_pct_error(self) -> float:
        """Worst per-macro error as a percent of target (0 = perfect).

        Divides by _error_denom rather than the raw target so a zero macro target
        can't be silently dropped — an overshoot against a 0 target shows up as a
        large, finite percentage instead of NaN.
        """
        tgt = self.targets.grams
        denom = _error_denom(tgt)
        return float(np.max(np.abs(self.macro_error) / denom) * 100.0)

    def report(self, hide_below: float = 0.5) -> str:
        lines: list[str] = []
        lines.append(f"  method: {self.method}   ({self.status})")
        lines.append("  portions:")
        order = np.argsort(-self.grams)
        for i in order:
            g = self.grams[i]
            if g < hide_below:
                continue
            f = self.foods[i]
            lines.append(
                f"    {f.name:<28} {g:6.0f} g   "
                f"(P {f.protein * g / 100:5.1f}  "
                f"C {f.carb * g / 100:5.1f}  "
                f"F {f.fat * g / 100:5.1f})"
            )
        skipped = int(np.sum(self.grams < hide_below))
        if skipped:
            lines.append(f"    ... {skipped} food(s) at ~0 g (not used)")

        ach, tgt = self.achieved, self.targets.grams
        denom = _error_denom(tgt)
        lines.append("  macros (achieved / target):")
        for m, name in enumerate(MACRO_NAMES):
            err = ach[m] - tgt[m]
            pct = err / denom[m] * 100
            lines.append(
                f"    {name:<8} {ach[m]:6.1f} / {tgt[m]:6.1f} g   "
                f"({err:+5.1f} g, {pct:+5.1f}%)"
            )
        lines.append(
            f"    kcal     {self.achieved_kcal:6.0f} / {self.targets.kcal:6.0f}"
        )
        lines.append(f"  worst macro error: {self.max_pct_error:.2f}%")
        return "\n".join(lines)


def _check_inputs(
    foods: Sequence[Food],
    lower: Sequence[float] | None,
    upper: Sequence[float] | None,
    anchor: Sequence[float] | None = None,
) -> None:
    """Fail loudly and early on shapes that would otherwise blow up deep inside
    numpy/scipy with an unreadable message."""
    n = len(foods)
    if n == 0:
        raise ValueError("need at least one food to solve")
    for name, seq in (("lower", lower), ("upper", upper), ("anchor", anchor)):
        if seq is not None and len(seq) != n:
            raise ValueError(
                f"{name} has {len(seq)} entries but there are {n} foods"
            )


def _bounds(
    foods: Sequence[Food],
    lower: Sequence[float] | None,
    upper: Sequence[float] | None,
    max_grams: float,
) -> tuple[np.ndarray, np.ndarray]:
    n = len(foods)
    lb = np.zeros(n) if lower is None else np.asarray(lower, float)
    ub = np.full(n, max_grams) if upper is None else np.asarray(upper, float)
    if np.any(lb > ub):
        bad = [int(i) for i in np.where(lb > ub)[0]]
        raise ValueError(
            f"lower bound exceeds upper bound for food index(es) {bad}"
        )
    return lb, ub


def _bound_note(grams: np.ndarray, lb: np.ndarray, ub: np.ndarray) -> str:
    """If foods are pinned at their upper bound, the cap (default max_grams or a
    caller's limit) — not the food set — may be what's blocking the target. Say
    so, so a missed plan isn't a mystery.

    Only counts caps that are actually *binding*: a food sitting at a positive
    ceiling the solver chose to push against. Excludes foods toggled off
    (ub == 0) and foods the caller pinned to a fixed amount (lb == ub) — neither
    is the solver hitting a limit, so neither should look like a blocker."""
    binding = (grams >= ub - 1e-6) & (ub > 1e-6) & (ub > lb + 1e-9)
    pinned = int(np.sum(binding))
    return f"; {pinned} food(s) at their gram cap" if pinned else ""


def solve_lsq(
    foods: Sequence[Food],
    targets: MacroTargets,
    *,
    lower: Sequence[float] | None = None,
    upper: Sequence[float] | None = None,
    macro_priority: Sequence[float] | None = None,
    reg: float = 1e-6,
    anchor: Sequence[float] | None = None,
    max_grams: float = 1000.0,
) -> Solution:
    """Bounded least-squares portion solve. The recommended engine.

    macro_priority : relative weight on hitting each macro (default equal). Bump
        protein if you care about hitting it exactly more than carbs/fat.
    reg : strength of the realism/ridge term — a tie-breaker among equally-good
        plans, kept tiny so it never fights the target. Higher = portions hug the
        anchor harder (more "normal serving" shaping) at the cost of macro
        accuracy; too high and demanding targets visibly undershoot.
    anchor : grams each food is pulled toward (default 0 -> smallest sensible
        portions). Penalty is measured in *servings*, so high-volume foods
        aren't unfairly suppressed.
    """
    _check_inputs(foods, lower, upper, anchor)
    if macro_priority is not None and len(macro_priority) != 3:
        raise ValueError(
            f"macro_priority must have 3 entries (P/C/F), got {len(macro_priority)}"
        )

    n = len(foods)
    A = _macro_matrix(foods)                 # 3 x N, per gram
    b = targets.grams                        # 3, grams

    # Weight macro errors *relatively* (as a fraction of each target) so all
    # three macros matter equally regardless of magnitude, scaled by priority.
    # _error_denom keeps a zero target (keto carb=0) from blowing up its weight.
    prio = np.ones(3) if macro_priority is None else np.asarray(macro_priority, float)
    denom = _error_denom(b)
    w = prio / denom**2
    sw = np.sqrt(w)
    C_macro = A * sw[:, None]
    d_macro = b * sw

    # Ridge toward the anchor, measured in servings (penalty ~ (Δg / serving)^2).
    serving = np.array([f.typical_serving for f in foods])
    anchor_vec = np.zeros(n) if anchor is None else np.asarray(anchor, float)
    rw = np.sqrt(reg) / serving
    C_reg = np.diag(rw)
    d_reg = rw * anchor_vec

    C = np.vstack([C_macro, C_reg])
    d = np.concatenate([d_macro, d_reg])

    lb, ub = _bounds(foods, lower, upper, max_grams)
    res = lsq_linear(C, d, bounds=(lb, ub), method="bvls")
    grams = np.where(res.x < 1e-6, 0.0, res.x)

    sol = Solution(
        foods=list(foods),
        grams=grams,
        targets=targets,
        method="bounded least-squares",
        feasible=False,                      # set below from the actual fit
        status="",
    )
    hit = sol.max_pct_error <= FEASIBLE_TOL * 100.0
    sol.feasible = bool(hit)
    sol.status = (
        "target hit"
        if hit
        else f"closest plan; worst macro {sol.max_pct_error:.1f}% off"
             + _bound_note(grams, lb, ub)
    )
    return sol


def solve_lp(
    foods: Sequence[Food],
    targets: MacroTargets,
    *,
    lower: Sequence[float] | None = None,
    upper: Sequence[float] | None = None,
    tol: float = 0.05,
    max_grams: float = 1000.0,
) -> Solution:
    """Linear-program portion solve: hit macros within ±tol, minimise total grams.

    Returns a compact (often sparse) plan. If the tolerance band can't be met
    the solution is marked infeasible — contrast with solve_lsq, which always
    returns the closest plan it can.
    """
    _check_inputs(foods, lower, upper)

    A = _macro_matrix(foods)
    b = targets.grams

    # |A x - b| <= tol * b   ->   A x <= b(1+tol) and -A x <= -b(1-tol)
    A_ub = np.vstack([A, -A])
    b_ub = np.concatenate([b * (1 + tol), -b * (1 - tol)])

    lb, ub = _bounds(foods, lower, upper, max_grams)
    c = np.ones(len(foods))                  # minimise total grams = compactness

    res = linprog(c, A_ub=A_ub, b_ub=b_ub, bounds=list(zip(lb, ub)), method="highs")
    x = res.x if res.x is not None else np.zeros(len(foods))
    grams = np.where(x < 1e-6, 0.0, x)

    status = res.message.strip()
    if not res.success:
        status += _bound_note(grams, lb, ub)

    return Solution(
        foods=list(foods),
        grams=grams,
        targets=targets,
        method="linear program (min total grams)",
        feasible=bool(res.success),
        status=status,
    )
