"""Walk-forward out-of-sample scoring of one config (#132, protocol v2; PRD #120).

**Layout.** The export's walk-forward folds (#128) roll forward by the test length. Fold
k's model is trained on fold k's train window and temperature-calibrated on fold k's test
window (`trainer.train`), so that window is in-sample for it. Its out-of-sample rows are
fold k+1's test window: it starts where fold k's ends, and model k never read it (each
window keeps only rows whose label ends inside it). So each model is scored one test
length after its calibration slice, as a model kept in service that long would be. Only
consecutive folds are paired. Days are UTC days, not the backtest's session days (#131).

**Model statistics** (protocol v2 G1/G2):
- Brier skill against the scoring model's train-split class prior, pooled (one-sided day
  block bootstrap LB) and per scored window;
- **direction skill**: on rows that resolved UP or DOWN, the binary Brier skill of
  p_up / (p_up + p_down) against the train prior's UP share. A model that only knows when
  FLAT is likely (session, volatility) has none;
- class-wise ECE_sweep on the thinned sample (one row per label window, advanced by the
  label's `ends_at`) against its consistency noise floor, pooled and per window.

**Ranking proxy** (protocol §5): the EV of the tb label at stressed cost, EV_side = d *
(p_side - p_opp) - cost. Enter the better side when EV > 0, hold one position at a time,
exit at the label's resolution with P&L side * move - cost (move: +d, -d or the FLAT drift).
The daily P&L series covers every UTC day that has a scored row, zero on days without an
exit, so its mean and its block-bootstrap bound are not inflated by idle days dropping out.
A proxy only: the real exits are replayed by the system backtest (#131).

Development data only: holdout rows are in no fold, so nothing here reads them.
"""

import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np
from numpy.typing import NDArray

from app.learning.evaluation import brier, class_prior
from app.learning.trainer import LightGBMConfig, TrainingRefused, examples, train
from app.prediction.adapters import lightgbm_native as adapter
from app.validation.claimstats import (
    Interval,
    bootstrap_ci,
    brier_skill_ci,
    ece_noise_floor_consistency,
    ece_sweep,
    mean_ci,
)

UP, DOWN = adapter.CLASSES.index("UP"), adapter.CLASSES.index("DOWN")
BLOCK_DAYS = 5
DAY = 86400


@dataclass(frozen=True, slots=True)
class Scored:
    model_fold: int
    as_of: float
    """Epoch seconds."""
    exit: float
    """The label's available_at, epoch seconds."""
    window_end: float
    """The label's ends_at, epoch seconds."""
    probs: tuple[float, float, float]
    prior: tuple[float, float, float]
    label: int
    distance: float
    move: float
    refused: bool = False
    """Its fold's training was refused: scored with the prior, never traded."""


@dataclass(frozen=True, slots=True)
class Trade:
    entry: float
    exit: float
    side: int
    """+1 long, -1 short."""
    move: float
    distance: float
    pnl: float


def _test_folds(rows: list[dict[str, Any]]) -> list[int]:
    return sorted({k for r in rows if r["split"] == "development" for k in r["folds"]["test"]})


@dataclass(frozen=True, slots=True)
class Scoring:
    scored: list[Scored]
    refused: dict[int, str]
    """Folds whose training was refused (`trainer.TrainingRefused`), with the reason. Their
    window is scored with the train-split class prior: no skill and no trade, never
    dropped."""
    skipped: dict[int, str]
    """Model folds with no scored window, with the reason: no next consecutive fold, no
    labelled row in the next window, or no labelled train row. Recorded, never silent: a
    protocol counts them as windows not covered."""


def score(
    rows: list[dict[str, Any]], config: LightGBMConfig, *, dataset_ref: str, code_commit: str
) -> Scoring:
    """Train fold k, score it on fold k+1's test window, for every consecutive pair. A leak
    or a schema mismatch aborts the whole config; any other refusal of one fold's training
    (the temperature fit at its edge, too few rows) is recorded, and that window is scored
    with the prior so a refused fold can only lower the result."""
    out: list[Scored] = []
    refused: dict[int, str] = {}
    skipped: dict[int, str] = {}
    folds = _test_folds(rows)
    for k in folds:
        nxt = k + 1
        if nxt not in folds:  # never score a model two windows ahead
            skipped[k] = "no next fold" if k == folds[-1] else f"fold {nxt} is missing"
            continue
        ex = examples(rows, config, "validation", fold=nxt)
        if not len(ex):
            skipped[k] = f"no labelled row in fold {nxt}'s test window"
            continue
        try:
            model = train(rows, config, fold=k, dataset_ref=dataset_ref, code_commit=code_commit)
        except TrainingRefused as exc:  # anything else (a leak, a bad row) aborts the config
            train_y = examples(rows, config, "train", fold=k).y
            if not len(train_y):
                skipped[k] = f"no labelled train row ({exc})"
                continue
            refused[k] = str(exc)
            prior = class_prior(train_y)
            probs = np.tile(prior, (len(ex), 1))
        else:
            probs, prior = model.predict_proba(ex.x), model.train_prior
        p0, p1, p2 = (float(v) for v in prior)
        for i in range(len(ex)):
            row = (float(probs[i, 0]), float(probs[i, 1]), float(probs[i, 2]))
            out.append(Scored(k, float(ex.start[i]), float(ex.end[i]), float(ex.window_end[i]),
                              row, (p0, p1, p2), int(ex.y[i]), float(ex.distance[i]),
                              float(ex.move[i]), k in refused))  # fmt: skip
    return Scoring(out, refused, skipped)


def ev_trades(scored: list[Scored], *, cost: float) -> list[Trade]:
    """The EV-rule proxy: one position at a time, in time order."""
    trades: list[Trade] = []
    free_at = -np.inf
    for s in sorted(scored, key=lambda s: s.as_of):
        if s.refused or s.as_of < free_at or not np.isfinite(s.distance) or not np.isfinite(s.move):
            continue
        edge = s.probs[UP] - s.probs[DOWN]
        side = 1 if edge > 0 else -1
        if s.distance * abs(edge) - cost <= 0:
            continue
        trades.append(Trade(s.as_of, s.exit, side, s.move, s.distance, side * s.move - cost))
        free_at = s.exit
    return trades


def _thinned(scored: list[Scored]) -> list[Scored]:
    """Non-overlapping rows: from each window's first row, the next row starting at or
    after the kept row's label window end."""
    keep: list[Scored] = []
    by_window: dict[int, list[Scored]] = defaultdict(list)
    for s in scored:
        by_window[s.model_fold].append(s)
    for rows in by_window.values():
        nxt = -np.inf
        for s in sorted(rows, key=lambda s: s.as_of):
            if s.as_of >= nxt:
                keep.append(s)
                nxt = s.window_end
    return keep


def _bound(i: Interval) -> dict[str, float]:
    return {"point": i.point, "lower": i.low}


def _skill_ci(model: NDArray[np.float64], ref: NDArray[np.float64], day: NDArray[np.float64],
              *, resamples: int, seed: int) -> Interval:  # fmt: skip
    units = [(float(model[day == d].sum()), float(ref[day == d].sum())) for d in np.unique(day)]
    return brier_skill_ci(units, block=BLOCK_DAYS, resamples=resamples, seed=seed,
                          one_sided=True)  # fmt: skip


def _ece(rows: list[Scored], *, floor_resamples: int, seed: int) -> dict[str, float | int]:
    probs = [list(s.probs) for s in rows]
    floor = ece_noise_floor_consistency(probs, n_resamples=floor_resamples, seed=seed)
    return {"n_eff": len(rows), "ece_sweep": ece_sweep(probs, [s.label for s in rows]),
            "noise_q50": floor.q50}  # fmt: skip


def evaluate(
    scored: list[Scored],
    *,
    cost: float,
    resamples: int,
    seed: int,
    floor_resamples: int = 300,
) -> dict[str, Any]:
    """The protocol's walk-forward statistics for one config, JSON-ready. `resamples` is
    for the bootstrap bounds; `floor_resamples` for each ECE noise floor (median only)."""
    if not scored:
        raise ValueError("nothing was scored")
    p = np.asarray([s.probs for s in scored])
    base = np.asarray([s.prior for s in scored])
    y = np.asarray([s.label for s in scored], dtype=np.int64)
    fold = np.asarray([s.model_fold for s in scored])
    day = np.asarray([s.as_of for s in scored]) // DAY
    onehot = np.eye(3)[y]
    per_row = ((p - onehot) ** 2).sum(axis=1)
    per_row_base = ((base - onehot) ** 2).sum(axis=1)
    hit = (y == UP) | (y == DOWN)
    q = p[:, UP] / np.maximum(p[:, UP] + p[:, DOWN], 1e-12)
    q0 = base[:, UP] / np.maximum(base[:, UP] + base[:, DOWN], 1e-12)
    up = (y == UP).astype(np.float64)
    dir_row, dir_base = (q - up) ** 2, (q0 - up) ** 2
    thin = _thinned(scored)
    per_window: dict[str, Any] = {}
    for k in np.unique(fold):
        m, mh = fold == k, (fold == k) & hit
        b, b0 = brier(p[m], y[m]), brier(base[m], y[m])
        d, d0 = float(dir_row[mh].mean()), float(dir_base[mh].mean())
        per_window[str(int(k))] = {
            "rows": int(m.sum()), "brier": b, "brier_prior": b0,
            "skill": 1 - b / b0 if b0 else float("nan"),
            "direction_rows": int(mh.sum()), "direction_skill": 1 - d / d0 if d0 else float("nan"),
            "ece": _ece([s for s in thin if s.model_fold == k], floor_resamples=floor_resamples,
                        seed=seed),
        }  # fmt: skip
    trades = ev_trades(scored, cost=cost)
    return {
        "n_rows": len(scored),
        "brier_skill": _bound(_skill_ci(per_row, per_row_base, day, resamples=resamples,
                                        seed=seed)),
        "direction_skill": {"rows": int(hit.sum()), **_bound(_skill_ci(
            dir_row[hit], dir_base[hit], day[hit], resamples=resamples, seed=seed))},
        "per_window": per_window,
        "ece": _ece(thin, floor_resamples=floor_resamples, seed=seed),
        "ev_proxy": _ev_proxy(trades, np.unique(day), cost=cost, resamples=resamples, seed=seed),
    }  # fmt: skip


def _ev_proxy(trades: list[Trade], days: NDArray[np.float64], *, cost: float, resamples: int,
              seed: int) -> dict[str, Any]:  # fmt: skip
    """Zero trades is no edge: expectancy and its bound are None, and the daily series is
    all zero."""
    pnl_by_day: dict[float, float] = defaultdict(float)
    for t in trades:
        pnl_by_day[t.exit // DAY] += t.pnl
    all_days = sorted({float(d) for d in days} | set(pnl_by_day))  # an exit day may hold no row
    series = [pnl_by_day.get(d, 0.0) for d in all_days]
    assert abs(sum(series) - sum(t.pnl for t in trades)) < 1e-6, "P&L left the daily series"
    keys = [datetime.fromtimestamp(d * DAY, tz=UTC).date().isoformat() for d in all_days]
    out: dict[str, Any] = {
        "cost": cost, "trades": len(trades), "days": len(series),
        "days_traded": sum(1 for x in series if x != 0.0),
        "daily_pnl": [[k, x] for k, x in zip(keys, series, strict=True)],
        "daily_pnl_mean": _bound(mean_ci(series, block=BLOCK_DAYS, resamples=resamples,
                                         seed=seed, one_sided=True)),
        "expectancy": None, "net_edge_in_d": None, "cost_in_d": None,
        "trades_per_year": _per_year(trades),
        "trade_list": [asdict(t) for t in trades],
    }  # fmt: skip
    if trades:
        out["expectancy"] = statistics.fmean(t.pnl for t in trades)
        # G2(c): the realised net edge per trade in units of d, (side * move - cost) / d,
        # bootstrapped by exit-day blocks like the daily P&L (trades are serially correlated)
        by_day: dict[float, list[float]] = defaultdict(list)
        for t in trades:
            by_day[t.exit // DAY].append(t.pnl / t.distance)
        units = [(sum(v), len(v)) for _, v in sorted(by_day.items())]
        out["net_edge_in_d"] = _bound(bootstrap_ci(
            units, lambda u: sum(a for a, _ in u) / sum(n for _, n in u), block=BLOCK_DAYS,
            resamples=resamples, seed=seed, one_sided=True))  # fmt: skip
        out["cost_in_d"] = statistics.fmean(cost / t.distance for t in trades)
    return out


def _per_year(trades: list[Trade]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for t in trades:
        out[str(datetime.fromtimestamp(t.entry, tz=UTC).year)] += 1
    return dict(sorted(out.items()))
