"""Protocol v2's walk-forward gates as code (#132): the pass/fail rules are fixed before any
counted run, so B0's result is judged by a function, never by a reading of it."""

from pathlib import Path
from typing import Any

import pytest

from app.learning import trainer
from app.learning.v2_gates import (
    DATA_REFUSALS,
    THIN_SHARE,
    k_f,
    no_edge,
    walk_forward_verdict,
)

MODEL_REFUSAL = "the temperature fit hit its search edge (T = 20)"


def _result(n_windows: int = 20, skill: float = 0.01, *, trades: int = 400,
            direction_lb: float = 0.002, daily_lb: float = 0.05, ece: float = 0.03,
            floor: float = 0.025, net_lb: float = 0.01, **over: Any) -> dict[str, Any]:  # fmt: skip
    windows = {str(k): {"rows": 2000, "skill": skill, "direction_skill": 0.01,
                        "ece": {"n_eff": 160, "ece_sweep": ece, "noise_q50": floor}}
               for k in range(n_windows)}  # fmt: skip
    out: dict[str, Any] = {
        "brier_skill": {"point": 0.01, "lower": 0.002},
        "direction_skill": {"rows": 1600, "point": 0.01, "lower": direction_lb},
        "per_window": windows,
        "ece": {"n_eff": 3200, "ece_sweep": ece, "noise_q50": floor},
        "ev_proxy": {"trades": trades, "expectancy": 0.4,
                     "daily_pnl_mean": {"point": 0.1, "lower": daily_lb},
                     "net_edge_in_d": {"point": 0.03, "lower": net_lb}},
        "refused_folds": {}, "skipped_folds": {},
        "run": {"resamples": 10000, "floor_resamples": 1000, "debug": False},
    }  # fmt: skip
    out.update(over)
    return out


def test_k_f_is_the_smallest_count_with_a_one_sided_sign_test_below_five_percent() -> None:
    assert k_f(20) == 15 and k_f(10) == 9 and k_f(15) == 12
    with pytest.raises(ValueError):
        k_f(4)  # no count can reach p < 0.05 with 4 windows


def test_a_config_that_clears_every_walk_forward_gate_passes() -> None:
    v = walk_forward_verdict(_result())
    assert v["pass"] and all(g["pass"] for g in v["gates"].values())


@pytest.mark.parametrize(
    ("path", "value", "gate"),
    [(("brier_skill", "lower"), -0.001, "G1a"),
     (("direction_skill", "lower"), -0.001, "G1b"),
     (("ev_proxy", "trades"), 299, "G2c"),
     (("ece", "ece_sweep"), 0.046, "G2a")],  # above 0.025 + 0.02
)  # fmt: skip
def test_each_gate_fails_on_its_own_condition(path: tuple[str, str], value: float,
                                              gate: str) -> None:  # fmt: skip
    r = _result()
    r[path[0]][path[1]] = value
    v = walk_forward_verdict(r)
    assert not v["pass"] and not v["gates"][gate]["pass"]


def test_one_window_below_the_floor_fails_g1a() -> None:
    r = _result()
    r["per_window"]["7"]["skill"] = -0.031
    assert not walk_forward_verdict(r)["gates"]["G1a"]["pass"]


def test_a_model_refusal_is_a_failed_window_and_fails_g1a() -> None:
    r = _result(refused_folds={"3": MODEL_REFUSAL})
    r["per_window"]["3"]["skill"] = 0.0  # scored with the prior
    g = walk_forward_verdict(r)["gates"]["G1a"]
    assert not g["pass"] and not g["floor_ok"] and g["model_refused"] == ["3"]


def test_an_unknown_refusal_message_fails_closed_as_a_model_refusal() -> None:
    r = _result(refused_folds={"3": "a refusal message added later"})
    assert not walk_forward_verdict(r)["gates"]["G1a"]["pass"]


def test_the_data_refusal_messages_are_the_trainers_own() -> None:
    """Ties the classification to trainer.py's text, so a reworded message cannot turn a
    data refusal into a failed window unnoticed (or the reverse)."""
    source = Path(trainer.__file__).read_text(encoding="utf-8")
    for message in (*DATA_REFUSALS, MODEL_REFUSAL.split(" (")[0]):
        assert f'TrainingRefused("{message}' in source or f'TrainingRefused(f"{message}' in source


def test_a_debug_run_or_other_settings_is_not_counted() -> None:
    r = _result()
    r["run"]["debug"] = True
    v = walk_forward_verdict(r)
    assert v["status"] == "not counted" and not v["pass"]
    r = _result()
    r["run"]["floor_resamples"] = 300
    assert walk_forward_verdict(r)["status"] == "not counted"


def test_a_skipped_window_with_scores_is_refused() -> None:
    with pytest.raises(ValueError, match="skipped"):
        walk_forward_verdict(_result(skipped_folds={"3": "no next fold"}))


def test_the_economic_leg_and_g2c_fail_on_their_own() -> None:
    r = _result(daily_lb=0.0)
    v = walk_forward_verdict(r)
    assert not v["gates"]["economic"]["pass"] and v["gates"]["G2c"]["pass"]
    r = _result(net_lb=-0.001)
    v = walk_forward_verdict(r)
    assert not v["gates"]["G2c"]["pass"] and v["gates"]["economic"]["pass"]


def test_a_nan_window_fails_the_floor_and_a_nan_direction_bound_is_weak() -> None:
    r = _result()
    r["per_window"]["2"]["skill"] = float("nan")
    assert not walk_forward_verdict(r)["gates"]["G1a"]["pass"]
    assert no_edge(_result(direction_lb=float("nan"), trades=10))


def test_a_data_refusal_is_not_covered_and_k_f_is_recomputed() -> None:
    """Two data-refused windows leave 18 covered: k_F(18) = 13. Thirteen positive passes;
    with fewer than 15 covered windows, G1a cannot pass at all."""
    data = {"0": "too few train rows for a purged early-stopping slice",
            "1": "training needs labelled train and validation rows"}  # fmt: skip
    r = _result(refused_folds=data)
    for k in range(2, 7):
        r["per_window"][str(k)]["skill"] = -0.001  # 5 of the 18 covered are not positive
    v = walk_forward_verdict(r)
    assert v["gates"]["G1a"]["covered"] == 18 and v["gates"]["G1a"]["k_f"] == 13
    assert v["gates"]["G1a"]["pass"]
    thin = _result(n_windows=16, refused_folds=data)  # 14 covered
    assert walk_forward_verdict(thin)["gates"]["G1a"]["status"] == "not covered"
    assert walk_forward_verdict(thin)["status"] == "not covered"


def test_a_window_thinner_than_half_the_median_n_eff_is_not_covered() -> None:
    """The fixture's windows have n_eff 160, so the bound is 80. A window below it (a data
    gap, e.g. 2023 H1) is not covered: it leaves the window tests and G2b like a data
    refusal, and k_F is recomputed."""
    bound = THIN_SHARE * 160
    r = _result()
    r["per_window"]["19"]["ece"]["n_eff"] = bound - 1
    r["per_window"]["19"]["skill"] = -0.2  # below the floor, but not covered
    r["per_window"]["19"]["ece"]["ece_sweep"] = 0.5  # would fail G2b if judged
    v = walk_forward_verdict(r)
    g = v["gates"]["G1a"]
    assert g["covered"] == 19 and g["k_f"] == k_f(19) and g["thin"] == ["19"]
    assert g["thin_bound"] == bound
    assert g["pass"] and v["gates"]["G2b"]["pass"] and v["status"] == "pass"
    r["per_window"]["19"]["ece"]["n_eff"] = bound  # at the bound: covered and judged
    v = walk_forward_verdict(r)
    assert not v["gates"]["G1a"]["pass"] and not v["gates"]["G2b"]["pass"]


def test_a_model_refusal_fails_g1a_even_on_a_thin_window() -> None:
    """Fail-closed: the refusal is the fit's, so thinness does not excuse it."""
    r = _result(refused_folds={"19": MODEL_REFUSAL})
    r["per_window"]["19"]["ece"]["n_eff"] = 10
    g = walk_forward_verdict(r)["gates"]["G1a"]
    assert g["thin"] == ["19"] and g["covered"] == 19 and not g["pass"]


def test_a_data_refused_window_is_not_reported_thin_nor_counted_in_the_median() -> None:
    r = _result(refused_folds={"4": "too few train rows for a purged early-stopping slice"})
    r["per_window"]["4"]["ece"]["n_eff"] = 1
    g = walk_forward_verdict(r)["gates"]["G1a"]
    assert g["thin"] == [] and g["covered"] == 19 and g["thin_bound"] == THIN_SHARE * 160


def test_thin_windows_can_leave_too_few_covered_and_are_still_reported() -> None:
    r = _result()
    for k in range(6):
        r["per_window"][str(k)]["ece"]["n_eff"] = 50
    v = walk_forward_verdict(r)
    assert v["status"] == "not covered" and v["gates"]["G1a"]["covered"] == 14
    assert v["gates"]["G1a"]["thin"] == ["0", "1", "2", "3", "4", "5"]
    assert v["gates"]["G1a"]["thin_bound"] == THIN_SHARE * 160


def test_a_model_refusal_is_reported_when_thin_windows_leave_too_few_covered() -> None:
    """The not-covered branch carries the same detail as the covered one, so a model
    refusal on a thin window is never hidden by the status."""
    r = _result(refused_folds={"0": MODEL_REFUSAL})
    for k in range(6):
        r["per_window"][str(k)]["ece"]["n_eff"] = 50
    g = walk_forward_verdict(r)["gates"]["G1a"]
    assert g["status"] == "not covered" and g["model_refused"] == ["0"]


def test_a_full_size_model_refusal_is_reported_when_data_refusals_leave_too_few() -> None:
    """Six data refusals leave 14 covered; the model-refused window is not thin, so its
    report cannot come from the thin list."""
    data = "too few train rows for a purged early-stopping slice"
    refused = {str(k): data for k in range(6)} | {"10": MODEL_REFUSAL}
    g = walk_forward_verdict(_result(refused_folds=refused))["gates"]["G1a"]
    assert g["status"] == "not covered" and g["covered"] == 14
    assert g["thin"] == [] and g["model_refused"] == ["10"]


def test_every_window_data_refused_is_not_covered_with_no_bound() -> None:
    data = "too few train rows for a purged early-stopping slice"
    r = _result(refused_folds={str(k): data for k in range(20)})
    v = walk_forward_verdict(r)
    g = v["gates"]["G1a"]
    assert v["status"] == "not covered" and g["covered"] == 0
    assert g["thin"] == [] and g["thin_bound"] == 0.0 and g["model_refused"] == []


def test_g2b_ignores_refused_windows_and_checks_each_covered_window() -> None:
    data = {"4": "too few train rows for a purged early-stopping slice"}
    r = _result(refused_folds=data)
    r["per_window"]["4"]["ece"]["ece_sweep"] = 0.5  # a data-refused window: not covered
    assert walk_forward_verdict(r)["gates"]["G2b"]["pass"]
    r["per_window"]["5"]["ece"]["ece_sweep"] = 0.066  # above 0.025 + 0.04
    assert not walk_forward_verdict(r)["gates"]["G2b"]["pass"]


def test_no_edge_needs_both_a_direction_ci_including_zero_and_no_economic_edge() -> None:
    weak = _result(direction_lb=-0.001, trades=120)
    assert no_edge(weak)
    assert not no_edge(_result(direction_lb=-0.001))  # an economic edge with >= 300 trades
    assert not no_edge(_result(trades=120))  # direction skill confirmed
    none = _result(direction_lb=-0.001)
    none["ev_proxy"]["expectancy"] = None
    none["ev_proxy"]["trades"] = 0
    assert no_edge(none)
    losing = _result(direction_lb=-0.001)
    losing["ev_proxy"]["expectancy"] = -0.1  # >= 300 trades but no money
    assert no_edge(losing)
