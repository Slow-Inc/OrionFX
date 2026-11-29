"""Walk-forward out-of-sample scoring of one config (#132, protocol v2; PRD #120).

**Layout.** The export's walk-forward folds (#128) roll forward by the test length. Fold
k's model is trained on fold k's train window and temperature-calibrated on fold k's test
window (`trainer.train`), so that window is in-sample for it. Its out-of-sample rows are
fold k+1's test window: it starts where fold k's ends, and model k never read it (each
window keeps only rows whose label ends inside it). So each model is scored one test
length after its calibration slice, as a model kept in service that long would be. F
folds give F-1 scored windows; the last fold's model has no next window. Days are UTC
days, not the backtest's session days (#131), for the bootstrap blocks and daily P&L.

**Model metrics** (protocol G1/G2), on the pooled scored rows:
- Brier skill against the scoring model's train-split class prior, with a one-sided day
  block bootstrap lower bound (`claimstats.brier_skill_ci`), and per scored window;
- class-wise ECE_sweep on the non-overlapping thinned sample (one row per label horizon
  from each window's first row) against its consistency-resampling noise floor.

**Ranking proxy** (the pre-registered EV rule, protocol §8.2): the M05 EV of the tb label
at stressed cost, EV_side = d * (p_side - p_opp) - cost. Enter the better side when its EV
is positive, hold at most one position, exit when the label resolves (its `available_at`)
with P&L side * move - cost, move being +d, -d or the FLAT drift. Daily P&L is summed by
exit day. A proxy only: the real exits are replayed by the system backtest (#131).

Offline evaluation of development data: it never reads the holdout (`split` "holdout"
rows are in no fold).
"""

import itertools
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from app.learning.evaluation import brier
from app.learning.trainer import LightGBMConfig, examples, train
from app.prediction.adapters import lightgbm_native as adapter
from app.validation.claimstats import (
    brier_skill_ci,
    ece_noise_floor_consistency,
    ece_sweep,
    mean_ci,
)

UP, DOWN = adapter.CLASSES.index("UP"), adapter.CLASSES.index("DOWN")
BLOCK_DAYS = 5


@dataclass(frozen=True, slots=True)
class Scored:
    model_fold: int
    as_of: float
    """Epoch seconds."""
    exit: float
    """The label's available_at, epoch seconds."""
    probs: tuple[float, float, float]
    prior: tuple[float, float, float]
    label: int
    distance: float
    move: float


@dataclass(frozen=True, slots=True)
class Trade:
    entry: float
    exit: float
    side: int
    """+1 long, -1 short."""
    move: float
    pnl: float


def _test_folds(rows: list[dict[str, Any]]) -> list[int]:
    return sorted({k for r in rows if r["split"] == "development" for k in r["folds"]["test"]})


def score(
    rows: list[dict[str, Any]], config: LightGBMConfig, *, dataset_ref: str, code_commit: str
) -> list[Scored]:
    """Train fold k, score it on fold k+1's test window, for every consecutive pair."""
    out: list[Scored] = []
    folds = _test_folds(rows)
    for k, nxt in itertools.pairwise(folds):
        model = train(rows, config, fold=k, dataset_ref=dataset_ref, code_commit=code_commit)
        ex = examples(rows, config, "validation", fold=nxt)
        if not len(ex):
            continue
        probs = model.predict_proba(ex.x)
        p0, p1, p2 = (float(v) for v in model.train_prior)
        for i in range(len(ex)):
            row = (float(probs[i, 0]), float(probs[i, 1]), float(probs[i, 2]))
            out.append(Scored(k, float(ex.start[i]), float(ex.end[i]), row, (p0, p1, p2),
                              int(ex.y[i]), float(ex.distance[i]), float(ex.move[i])))  # fmt: skip
    return out


def ev_trades(scored: list[Scored], *, cost: float) -> list[Trade]:
    """The EV-rule proxy: one position at a time, in time order."""
    trades: list[Trade] = []
    free_at = -np.inf
    for s in sorted(scored, key=lambda s: s.as_of):
        if s.as_of < free_at or not np.isfinite(s.distance) or not np.isfinite(s.move):
            continue
        edge = s.probs[UP] - s.probs[DOWN]
        side = 1 if edge > 0 else -1
        if s.distance * abs(edge) - cost <= 0:
            continue
        trades.append(Trade(s.as_of, s.exit, side, s.move, side * s.move - cost))
        free_at = s.exit
    return trades


def _day(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=UTC).date().isoformat()


def _thinned(scored: list[Scored], horizon: timedelta) -> list[Scored]:
    """One row per label horizon from each scored window's first row."""
    keep: list[Scored] = []
    step = horizon.total_seconds()
    by_window: dict[int, list[Scored]] = defaultdict(list)
    for s in scored:
        by_window[s.model_fold].append(s)
    for rows in by_window.values():
        nxt = -np.inf
        for s in sorted(rows, key=lambda s: s.as_of):
            if s.as_of >= nxt:
                keep.append(s)
                nxt = s.as_of + step
    return keep


def evaluate(
    scored: list[Scored],
    *,
    cost: float,
    horizon: timedelta,
    resamples: int,
    seed: int,
    floor_resamples: int = 300,
) -> dict[str, Any]:
    """The protocol's walk-forward statistics for one config, JSON-ready. `resamples` is
    for the bootstrap bounds; `floor_resamples` for the ECE noise floor, of which only the
    median is reported."""
    if not scored:
        raise ValueError("nothing was scored")
    p = np.asarray([s.probs for s in scored])
    base = np.asarray([s.prior for s in scored])
    y = np.asarray([s.label for s in scored], dtype=np.int64)
    fold = np.asarray([s.model_fold for s in scored])
    day = np.asarray([s.as_of for s in scored]) // 86400  # UTC days
    per_row = ((p - np.eye(3)[y]) ** 2).sum(axis=1)
    per_row_base = ((base - np.eye(3)[y]) ** 2).sum(axis=1)
    units = [(float(per_row[day == d].sum()), float(per_row_base[day == d].sum()))
             for d in np.unique(day)]  # fmt: skip
    skill = brier_skill_ci(units, block=BLOCK_DAYS, resamples=resamples, seed=seed,
                           one_sided=True)  # fmt: skip
    per_window = {}
    for k in np.unique(fold):
        mask = fold == k
        b, b0 = brier(p[mask], y[mask]), brier(base[mask], y[mask])
        per_window[str(int(k))] = {"rows": int(mask.sum()), "brier": b, "brier_prior": b0,
                                   "skill": 1 - b / b0 if b0 else float("nan")}  # fmt: skip
    thin = _thinned(scored, horizon)
    thin_p = [list(s.probs) for s in thin]
    floor = ece_noise_floor_consistency(thin_p, n_resamples=floor_resamples, seed=seed)
    trades = ev_trades(scored, cost=cost)
    daily: dict[str, float] = defaultdict(float)
    for t in trades:
        daily[_day(t.exit)] += t.pnl
    pnl = [daily[d] for d in sorted(daily)]
    expectancy = (
        mean_ci([t.pnl for t in trades], block=1, resamples=resamples, seed=seed, one_sided=True)
        if trades
        else None
    )
    return {
        "n_rows": len(scored),
        "brier_skill": {"point": skill.point, "lower": skill.low},
        "per_window": per_window,
        "ece": {
            "n_eff": len(thin),
            "ece_sweep": ece_sweep(thin_p, [s.label for s in thin]),
            "noise_q50": floor.q50,
        },
        "ev_proxy": {
            "cost": cost,
            "trades": len(trades),
            "days_traded": len(pnl),
            "expectancy": None if expectancy is None else expectancy.point,
            "expectancy_lower": None if expectancy is None else expectancy.low,
            "daily_pnl_mean": float(np.mean(pnl)) if pnl else None,
            "trades_per_year": _per_year(trades),
        },
    }


def _per_year(trades: list[Trade]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for t in trades:
        out[_day(t.entry)[:4]] += 1
    return dict(sorted(out.items()))
