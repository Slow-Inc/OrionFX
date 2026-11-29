"""Walk-forward out-of-sample scoring of one config (#132 protocol v2): fold k's model
(trained on fold k's train window, calibrated on fold k's test window) is scored on fold
k+1's test window, which it never read; the EV-rule ranking proxy trades one position at a
time at stressed cost. Synthetic rows only: `x1` drives P(UP) - P(DOWN)."""

import itertools
import math
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.bet import LABEL_VERSION
from app.core.enums import Timeframe
from app.learning.trainer import LightGBMConfig, TrainingRefused
from app.learning.walkforward import Scored, ev_trades, evaluate, score
from app.prediction.transforms import TRANSFORM_SCHEMA

T0 = datetime(2026, 2, 2, tzinfo=UTC)
FEATURES = ["H1.close_sma_atr", "M15.close_sma_atr"]
BLOCK = 800
CFG = LightGBMConfig(features=FEATURES, horizon=Timeframe.H1, horizon_bars=1, seeds=[1, 2],
                     num_leaves=4, max_depth=3, min_data_in_leaf=20, learning_rate=0.1,
                     num_boost_round=150, early_stopping_rounds=10, lambda_l2=1.0)  # fmt: skip
D_BARRIER = 10.0


def _membership(block: int) -> dict[str, list[int]]:
    """Fold k trains on blocks k and k+1 and tests on block k+2 (k = 0, 1, 2)."""
    return {"train": [k for k in range(3) if block in (k, k + 1)],
            "test": [k for k in range(3) if block == k + 2]}  # fmt: skip


def _rows(seed: int = 7) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    out = []
    for i in range(5 * BLOCK):
        as_of = T0 + timedelta(minutes=15 * i)
        x1, x2 = rng.gauss(0, 1), rng.gauss(0, 1)
        up = 1 / (1 + math.exp(-2.0 * x1))
        u = rng.random()
        outcome = "FLAT" if u < 0.2 else ("UP" if u < 0.2 + 0.8 * up else "DOWN")
        move = {"UP": D_BARRIER, "DOWN": -D_BARRIER, "FLAT": rng.uniform(-3, 3)}[outcome]
        out.append({
            "split": "development", "folds": _membership(i // BLOCK),
            "as_of": as_of.isoformat(), "feature_schema": TRANSFORM_SCHEMA,
            "features": {FEATURES[0]: f"{x1:.6f}", FEATURES[1]: f"{x2:.6f}"},
            "barrier_labels": {"H1x1": {
                "label_version": LABEL_VERSION, "outcome": outcome,
                "distance": f"{D_BARRIER}", "move": f"{move:.4f}",
                "available_at": (as_of + timedelta(minutes=45)).isoformat()}},
        })  # fmt: skip
    return out


@pytest.fixture(scope="module")
def scored() -> list[Scored]:
    result = score(_rows(), CFG, dataset_ref="synthetic@wf", code_commit="test")
    assert result.refused == {} and result.skipped == {2: "no next fold"}  # the last model
    return result.scored


def test_each_model_is_scored_only_on_the_next_folds_test_window(scored: list[Scored]) -> None:
    """Fold 0's model scores block 3 (fold 1's test window), fold 1's scores block 4; fold
    2 has no next window. No scored row lies in a window its model trained or calibrated
    on."""
    by_model = {s.model_fold for s in scored}
    assert by_model == {0, 1}
    for s in scored:
        block = int((s.as_of - T0.timestamp()) // (15 * 60)) // BLOCK
        assert block == s.model_fold + 3


def test_out_of_sample_skill_is_positive_on_a_learnable_signal(scored: list[Scored]) -> None:
    result = evaluate(scored, cost=1.07, resamples=300, seed=1)
    assert result["brier_skill"]["point"] > 0.05
    assert result["brier_skill"]["lower"] > 0
    assert result["direction_skill"]["lower"] > 0  # x1 drives the direction
    ev = result["ev_proxy"]
    assert ev["days"] >= ev["days_traded"] and len(ev["daily_pnl"]) == ev["days"]
    assert ev["daily_pnl"][0][0].startswith("2026-")  # day keys align series for PBO
    assert all("ece" in w for w in result["per_window"].values())
    assert set(result["per_window"]) == {"0", "1"}
    assert result["n_rows"] == len(scored) == 2 * BLOCK
    assert 0 < result["ece"]["n_eff"] < len(scored)  # one row per horizon


def test_the_ev_proxy_holds_one_position_and_pays_the_cost(scored: list[Scored]) -> None:
    trades = ev_trades(scored, cost=1.07)
    assert trades
    for a, b in itertools.pairwise(trades):
        assert b.entry >= a.exit  # never two positions at once
    for t in trades:
        assert t.pnl == pytest.approx(t.side * t.move - 1.07)
    assert ev_trades(scored, cost=100.0) == []  # cost above any d * edge: no trade


def test_a_model_that_only_knows_when_flat_is_likely_has_no_direction_skill() -> None:
    """Advisor (#132): a session/volatility model beats the 3-class prior on FLAT alone.
    With p_up = p_down on every row, its direction skill is exactly 0, while its 3-class
    Brier skill is positive."""
    rng = random.Random(3)
    rows = []
    for i in range(4000):
        flat = 0.8 if i % 2 else 0.2  # e.g. a quiet session vs an active one
        u = rng.random()
        label = 2 if u < flat else (0 if rng.random() < 0.5 else 1)
        side = (1 - flat) / 2
        rows.append(Scored(0, T0.timestamp() + 900 * i, T0.timestamp() + 900 * i + 600,
                           T0.timestamp() + 900 * i + 600, (side, side, flat), (0.25, 0.25, 0.5),
                           label, D_BARRIER, 0.0))  # fmt: skip
    result = evaluate(rows, cost=1.07, resamples=200, seed=2)
    assert result["brier_skill"]["point"] > 0.05
    assert result["direction_skill"]["point"] == pytest.approx(0.0, abs=1e-12)
    ev = result["ev_proxy"]
    assert ev["trades"] == 0 and ev["expectancy"] is None  # zero trades: no edge
    assert ev["days"] > 0 and {x for _, x in ev["daily_pnl"]} == {0.0}  # idle days stay


def test_a_refused_fold_is_recorded_and_scored_with_the_prior(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fold whose training is refused (e.g. the temperature fit at its edge) is never
    dropped: its window is scored with the train prior, so it can only lower the result."""
    import app.learning.walkforward as wf

    real = wf.train

    def flaky(rows: list[dict[str, Any]], config: LightGBMConfig, **kw: Any) -> Any:
        if kw["fold"] == 1:
            raise TrainingRefused("the temperature fit hit its search edge (T = 20)")
        return real(rows, config, **kw)

    monkeypatch.setattr(wf, "train", flaky)
    result = score(_rows(), CFG, dataset_ref="synthetic@wf", code_commit="test")
    assert set(result.refused) == {1}
    window = [s for s in result.scored if s.model_fold == 1]
    assert window and all(s.probs == s.prior for s in window)
    assert ev_trades(window, cost=1.07) == []


def test_refused_rows_never_trade_even_on_an_unbalanced_prior() -> None:
    """A refused fold is scored with its train prior. A trending prior (UP 0.30, DOWN 0.21)
    would clear cost/d on these rows if traded, so refused rows are skipped outright."""
    rows = [Scored(1, T0.timestamp() + 900 * i, T0.timestamp() + 900 * i + 600,
                   T0.timestamp() + 900 * i + 600, (0.30, 0.21, 0.49), (0.30, 0.21, 0.49), 0,
                   13.0, 13.0, True) for i in range(100)]  # fmt: skip
    assert ev_trades(rows, cost=1.07) == []
    assert ev_trades([replace(r, refused=False) for r in rows], cost=1.07)  # would trade


def test_a_leak_is_not_a_refused_fold(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.learning.walkforward as wf

    def leaky(rows: list[dict[str, Any]], config: LightGBMConfig, **kw: Any) -> Any:
        raise ValueError("a bad row, not a statistical refusal")

    monkeypatch.setattr(wf, "train", leaky)
    with pytest.raises(ValueError, match="bad row"):
        score(_rows(), CFG, dataset_ref="synthetic@wf", code_commit="test")


def test_a_window_with_nothing_to_score_is_recorded_as_skipped() -> None:
    """Fold 2's test window loses every label: model 1 has nothing to score. That is
    recorded, so a protocol can count it as a window not covered."""
    rows = _rows()
    for r in rows:
        if r["folds"]["test"] == [2]:
            r["barrier_labels"]["H1x1"] = None
    result = score(rows, CFG, dataset_ref="synthetic@wf", code_commit="test")
    assert set(result.skipped) == {1, 2} and "no labelled row" in result.skipped[1]
    assert {s.model_fold for s in result.scored} == {0}


def test_a_refused_fold_with_no_train_labels_is_skipped_not_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.learning.walkforward as wf

    rows = _rows()
    for r in rows:
        if 1 in r["folds"]["train"]:
            r["barrier_labels"]["H1x1"] = None  # fold 1 has no labelled train row

    real = wf.train

    def refuse(rows: list[dict[str, Any]], config: LightGBMConfig, **kw: Any) -> Any:
        if kw["fold"] == 1:
            raise TrainingRefused("training needs labelled train and validation rows")
        return real(rows, config, **kw)

    monkeypatch.setattr(wf, "train", refuse)
    result = score(rows, CFG, dataset_ref="synthetic@wf", code_commit="test")
    assert 1 in result.skipped and 1 not in result.refused
    assert all(s.model_fold != 1 for s in result.scored)


def test_a_gap_in_the_folds_is_skipped() -> None:
    rows = [r for r in _rows() if r["folds"]["test"] != [1]]
    for r in rows:
        r["folds"]["train"] = [k for k in r["folds"]["train"] if k != 1]
    result = score(rows, CFG, dataset_ref="synthetic@wf", code_commit="test")
    assert result.skipped == {0: "fold 1 is missing", 2: "no next fold"}
