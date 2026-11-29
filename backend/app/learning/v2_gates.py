"""Protocol v2's walk-forward gates as code (#132; `docs/research/2026-11-29-m04-protocol-v2.md`
section 4). Every rule is fixed here before the first counted run, so a config's verdict
comes from this function applied to `scripts/walkforward.py evaluate`'s JSON, never from a
reading of the result after it is seen.

Windows:
- A **model refusal** (`TrainingRefused` because the temperature fit hit its search edge,
  or any message not listed in `DATA_REFUSALS`) is a failed window: not positive in the
  sign test, below the per-window floor, and still judged by G2(b) unless it is thin.
  G1a reports it in both of its branches.
- A **data refusal** (a message in `DATA_REFUSALS`), a skipped window, or a window with
  fewer thinned rows than `THIN_SHARE` of the scored windows' median is **not covered**:
  it leaves the window tests and G2(b), and k_F is recomputed on the covered windows.
  With too few covered windows G1a is "not covered". A model refusal fails G1a even on a
  thin window.

Gates evaluated here (walk-forward tier only; G3, G4 and G6 need the system tier):
- G1a: pooled 3-class Brier-skill LB > 0, at least k_F covered windows positive, no covered
  window below `FLOOR`, and every model-refused window counts as failing;
- G1b: pooled direction-skill LB > 0;
- G2a: pooled ECE_sweep <= its floor q50 + 0.02;
- G2b: each covered window's ECE_sweep <= its floor q50 + 0.04;
A result whose run settings are not the protocol's (`RUN_SETTINGS`) is "not counted".
- G2c: net edge per trade in units of d, LB > 0, with at least `MIN_TRADES` trades;
- economic: zero-filled daily P&L mean LB > 0, with at least `MIN_TRADES` trades.
"""

from statistics import median
from typing import Any

from app.validation.claimstats import sign_test

FLOOR = -0.03
"""No covered scored window's 3-class Brier skill may be below this."""
MIN_TRADES = 300
"""Below this a config has no testable edge (v1's coverage floor)."""
ALPHA = 0.05
POOLED_ECE_MARGIN = 0.02
WINDOW_ECE_MARGIN = 0.04
MIN_COVERED = 15
"""Fewer covered windows than this and G1a is "not covered" (protocol v2 section 4)."""
THIN_SHARE = 0.5
"""A scored window whose thinned row count (`ece.n_eff`) is below this share of the
median over the not-data-refused scored windows is not covered: it is thin overall (a
data gap, such as 2023 H1), and the per-window skill floor and the fixed +0.04 G2b margin
are size-blind. The bound is relative, so it needs no assumed design size. A model refusal
still fails G1a even on a thin window, because the refusal is the fit's and not the
window's data. Fixed from row counts before any model result.

A relative bound cannot flag a run whose n_eff is low in every window (at least one window
is always at or above the median, so never "thin"). That case is left to the
data, not to this rule: the counted export is pinned by content hash with its per-window
n_eff in the protocol record (on the hd-xau-v5 export: median 226.5, smallest non-thin
window 206; https://github.com/Slow-Inc/OrionFX/issues/132#issuecomment-7253733228), and the
pooled bounds and every ECE noise floor are computed at the run's own size."""
DATA_REFUSALS = (
    "too few train rows for a purged early-stopping slice",
    "training needs labelled train and validation rows",
)
"""The `TrainingRefused` messages that mean the data cannot support a fit (trainer.py).
Any other refusal, including a temperature fit at its edge or a message added later,
counts as a model refusal: the classification fails closed."""
RUN_SETTINGS = {"resamples": 10000, "floor_resamples": 1000, "debug": False}
"""What a counted run must have used (protocol v2 section 4, estimator settings)."""


def k_f(n: int) -> int:
    """The smallest count of positive windows whose one-sided sign test has p < ALPHA."""
    for k in range(n + 1):
        if sign_test(k, n) < ALPHA:
            return k
    raise ValueError(f"no count of {n} windows reaches p < {ALPHA}")


def _gate(ok: bool, **detail: Any) -> dict[str, Any]:
    return {"pass": ok, "status": "pass" if ok else "fail", **detail}


def walk_forward_verdict(result: dict[str, Any]) -> dict[str, Any]:
    """Each walk-forward gate's pass/fail with its inputs, and the overall verdict."""
    refused = result.get("refused_folds", {})
    data_refused = {k for k, why in refused.items() if why.startswith(DATA_REFUSALS)}
    model_refused = set(refused) - data_refused
    windows = result["per_window"]
    if set(result.get("skipped_folds", {})) & set(windows):
        raise ValueError("a skipped window has scores: the result is inconsistent")
    kept = {k: w for k, w in windows.items() if k not in data_refused}
    bound = THIN_SHARE * median(w["ece"]["n_eff"] for w in kept.values()) if kept else 0.0
    thin = sorted(k for k, w in kept.items() if w["ece"]["n_eff"] < bound)
    covered = {k: w for k, w in kept.items() if k not in thin}
    gates: dict[str, dict[str, Any]] = {}

    n = len(covered)
    detail = {"covered": n, "thin": thin, "thin_bound": bound,
              "model_refused": sorted(model_refused)}  # fmt: skip
    if n < MIN_COVERED:
        gates["G1a"] = {"pass": False, "status": "not covered", **detail}
    else:
        need = k_f(n)
        positive = sum(1 for k, w in covered.items() if k not in model_refused and w["skill"] > 0)
        floor_ok = not model_refused and all(w["skill"] >= FLOOR for w in covered.values())
        ok = result["brier_skill"]["lower"] > 0 and positive >= need and floor_ok
        gates["G1a"] = _gate(ok, k_f=need, positive=positive, floor_ok=floor_ok, **detail)
    gates["G1b"] = _gate(result["direction_skill"]["lower"] > 0)
    ece = result["ece"]
    gates["G2a"] = _gate(ece["ece_sweep"] <= ece["noise_q50"] + POOLED_ECE_MARGIN)
    bad = sorted(k for k, w in covered.items()
                 if w["ece"]["ece_sweep"] > w["ece"]["noise_q50"] + WINDOW_ECE_MARGIN)  # fmt: skip
    gates["G2b"] = _gate(not bad, failing_windows=bad)
    ev = result["ev_proxy"]
    enough = ev["trades"] >= MIN_TRADES
    net = ev.get("net_edge_in_d")
    gates["G2c"] = _gate(enough and net is not None and net["lower"] > 0, trades=ev["trades"])
    gates["economic"] = _gate(enough and ev["daily_pnl_mean"]["lower"] > 0, trades=ev["trades"])
    run = result.get("run")
    settings_ok = run is not None and all(run.get(k) == v for k, v in RUN_SETTINGS.items())
    if not settings_ok:
        status = "not counted"  # a debug run or other estimator settings: never a verdict
    elif gates["G1a"]["status"] == "not covered":
        status = "not covered"
    else:
        status = "pass" if all(g["pass"] for g in gates.values()) else "fail"
    return {"pass": status == "pass", "status": status, "gates": gates, "run": run}


def no_edge(result: dict[str, Any]) -> bool:
    """The early stop's per-config condition: a direction-skill CI including 0 and no
    economic edge (expectancy <= 0, none, or fewer than MIN_TRADES trades)."""
    ev = result["ev_proxy"]
    weak_direction = not result["direction_skill"]["lower"] > 0  # NaN counts as weak
    expectancy = ev.get("expectancy")
    no_money = ev["trades"] < MIN_TRADES or expectancy is None or expectancy <= 0
    return bool(weak_direction and no_money)
