"""Protocol v2's walk-forward gates as code (#132): the pass/fail rules are fixed before any
counted run, so B0's result is judged by a function, never by a reading of it."""

from typing import Any

import pytest

from app.learning.v2_gates import k_f, no_edge, walk_forward_verdict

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
    assert not walk_forward_verdict(r)["gates"]["G1a"]["pass"]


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


def test_g2b_ignores_refused_windows_and_checks_each_covered_window() -> None:
    r = _result(refused_folds={"4": MODEL_REFUSAL})
    r["per_window"]["4"]["ece"]["ece_sweep"] = 0.5  # a refused window: not judged on ECE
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
