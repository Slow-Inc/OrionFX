"""Walk-forward out-of-sample scoring of one config (#132 protocol v2): fold k's model
(trained on fold k's train window, calibrated on fold k's test window) is scored on fold
k+1's test window, which it never read; the EV-rule ranking proxy trades one position at a
time at stressed cost. Synthetic rows only: `x1` drives P(UP) - P(DOWN)."""

import itertools
import math
import random
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.bet import LABEL_VERSION
from app.core.enums import Timeframe
from app.learning.trainer import LightGBMConfig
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
    return score(_rows(), CFG, dataset_ref="synthetic@wf", code_commit="test")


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
    result = evaluate(scored, cost=1.07, horizon=timedelta(hours=1), resamples=300, seed=1)
    assert result["brier_skill"]["point"] > 0.05
    assert result["brier_skill"]["lower"] > 0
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
    free = ev_trades(scored, cost=0.0)
    assert len(free) >= len(trades)  # a cost only removes trades
    assert ev_trades(scored, cost=100.0) == []  # cost above any d * edge: no trade
