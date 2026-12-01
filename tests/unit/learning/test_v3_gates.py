"""Protocol v3's win rule as code (`docs/research/2026-11-30-m04-protocol-v3-draft.md` §4)."""

import copy
import json
import math
import tomllib
from pathlib import Path
from typing import Any

import pytest

from app.learning.trainer import LightGBMConfig
from app.learning.v3_gates import (
    AA_SEEDS,
    B0S_SEEDS,
    LIGHTGBM_VERSION,
    MIN_FLOOR,
    RUN_SEED,
    TWINS,
    check_counted,
    seed_free_hash,
    stops,
    wins,
)
from app.prediction.adapters.lightgbm_native import config_hash
from app.prediction.cross_market import cross_keys
from app.validation.claimstats import aa_noise_floor

B0_FEATURES = ["M15.log_return", "H1.log_return", "M15.rsi"]
ROWS = "a" * 64


def _result(features: list[str], seeds: list[int], *, trades: int = 1000,
            expectancy: float | None = 0.10, daily_lower: float = -0.5,
            direction_lower: float = 0.01) -> dict[str, Any]:  # fmt: skip
    return {
        "config": {
            "features": list(features),
            "seeds": list(seeds),
            "num_leaves": 15,
            "label_version": "m07.labels.tb.v2.k550",
        },
        "rows_sha256": ROWS,
        "run": {
            "debug": False,
            "seed": 132,
            "resamples": 10000,
            "floor_resamples": 1000,
            "lightgbm": "4.7.0",
        },
        "direction_skill": {"lower": direction_lower},
        "ev_proxy": {
            "trades": trades,
            "expectancy": expectancy,
            "daily_pnl_mean": {"lower": daily_lower},
        },
    }


def _arms(**x1: Any) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    b0s = _result(B0_FEATURES, [1, 2, 3, 4, 5], expectancy=0.10)
    aa = [_result(B0_FEATURES, s, expectancy=e)
          for s, e in zip(AA_SEEDS, (0.11, 0.09, 0.10), strict=True)]  # fmt: skip
    cand = _result(B0_FEATURES + cross_keys(), [1, 2, 3, 4, 5], **x1)
    return cand, b0s, aa


def _wins(cand: dict[str, Any], b0s: dict[str, Any], aa: list[dict[str, Any]]) -> dict[str, Any]:
    return wins(cand, b0s, aa, comparator_hash=seed_free_hash(_arms()[1]), rows_sha256=ROWS)


def test_x1_wins_only_beyond_the_aa_floor() -> None:
    cand, b0s, aa = _arms(expectancy=0.10)
    floor = max(aa_noise_floor([0.10, 0.11, 0.09, 0.10]), MIN_FLOOR)
    cand["ev_proxy"]["expectancy"] = 0.10 + floor + 1e-9
    got = _wins(cand, b0s, aa)
    assert got["wins"] and got["branch"] == "floor" and got["floor"] == pytest.approx(floor)
    cand["ev_proxy"]["expectancy"] = 0.10 + floor - 1e-9  # within the floor is not a win
    assert not _wins(cand, b0s, aa)["wins"]


def test_the_floor_is_never_below_v2s_gap() -> None:
    cand, b0s, aa = _arms(expectancy=0.115)
    for r in [b0s, *aa]:
        r["ev_proxy"]["expectancy"] = 0.10  # identical seed sets: stdev 0
    got = _wins(cand, b0s, aa)
    assert got["floor"] == MIN_FLOOR and not got["wins"]


def test_a_twin_below_300_trades_leaves_the_floor_not_the_comparison() -> None:
    """A thin twin drops out of the floor; X1 must still beat B0s (review M1)."""
    cand, b0s, aa = _arms(expectancy=0.05, daily_lower=1.0)
    aa[2]["ev_proxy"]["trades"] = 298
    got = _wins(cand, b0s, aa)
    assert got["branch"] == "floor" and got["floor_sets"] == 3 and not got["wins"]


def test_a_single_qualifying_set_uses_the_minimum_floor() -> None:
    cand, b0s, aa = _arms(expectancy=0.125)
    for r in aa:
        r["ev_proxy"]["trades"] = 10
    got = _wins(cand, b0s, aa)
    assert got["floor"] == MIN_FLOOR and got["floor_sets"] == 1 and got["wins"]


def test_the_fallback_applies_only_when_b0s_is_below_300_trades() -> None:
    cand, b0s, aa = _arms(daily_lower=0.01)
    b0s["ev_proxy"]["trades"] = 120
    got = _wins(cand, b0s, aa)
    assert got["branch"] == "fallback" and got["wins"]
    cand["ev_proxy"]["daily_pnl_mean"]["lower"] = 0.0
    assert not _wins(cand, b0s, aa)["wins"]


def test_x1_needs_300_trades_and_a_positive_direction_lower_bound() -> None:
    cand, b0s, aa = _arms(expectancy=1.0, trades=299)
    assert not _wins(cand, b0s, aa)["wins"]
    cand, b0s, aa = _arms(expectancy=1.0, direction_lower=0.0)
    assert not _wins(cand, b0s, aa)["wins"]


@pytest.mark.parametrize(
    "breaks",
    [
        "b0s_as_candidate", "extra_feature", "other_hyperparameter", "wrong_comparator",
        "twin_other_config", "twin_seeds", "rows_differ", "rows_not_subset", "debug_run",
        "two_twins", "no_expectancy", "twin_as_comparator", "x1_other_seeds",
        "x1_reordered", "x1_duplicate_feature", "x1_missing_cross_key", "other_run_seed",
        "fallback_twin_no_expectancy", "nan_expectancy", "prefixed_rows",
        "prefixed_rows_everywhere", "exactly_300_no_expectancy", "fallback_daily_none",
        "comparator_other_config", "comparator_rows", "comparator_debug", "direction_inf",
        "direction_none", "resamples", "floor_resamples", "no_run", "bool_expectancy",
        "no_ev_proxy", "no_config", "both_reseeded", "fallback_x1_nan_expectancy",
        "ev_proxy_none", "run_not_a_dict", "inf_trades", "bool_trades",
    ],
)  # fmt: skip
def test_wins_refuses_wrong_inputs(breaks: str) -> None:
    cand, b0s, aa = _arms()
    comparator_hash, rows = seed_free_hash(b0s), ROWS
    if breaks == "b0s_as_candidate":
        cand = copy.deepcopy(b0s)
    elif breaks == "extra_feature":
        cand["config"]["features"].append("H1.rsi")
    elif breaks == "other_hyperparameter":
        cand["config"]["num_leaves"] = 31
    elif breaks == "wrong_comparator":
        comparator_hash = "sha256:" + "0" * 64
    elif breaks == "twin_other_config":
        aa[1]["config"]["num_leaves"] = 31
    elif breaks == "twin_seeds":
        aa[0]["config"]["seeds"] = [11, 12, 13, 14, 15]
    elif breaks == "rows_differ":
        aa[2]["rows_sha256"] = "b" * 64
    elif breaks == "rows_not_subset":
        rows = "c" * 64
    elif breaks == "debug_run":
        aa[0]["run"]["debug"] = True
    elif breaks == "two_twins":
        aa = aa[:2]
    elif breaks == "twin_as_comparator":  # same seed-free hash, wrong seeds
        b0s = copy.deepcopy(aa[0])
    elif breaks == "x1_other_seeds":
        cand["config"]["seeds"] = [99, 98, 97, 96, 95]
    elif breaks == "x1_reordered":
        cand["config"]["features"].reverse()
    elif breaks == "x1_duplicate_feature":
        cand["config"]["features"][-1] = cand["config"]["features"][0]
    elif breaks == "x1_missing_cross_key":
        cand["config"]["features"].pop()
    elif breaks == "other_run_seed":
        cand["run"]["seed"] = 7
    elif breaks == "fallback_twin_no_expectancy":  # B0s thin: only the refusal catches it
        b0s["ev_proxy"]["trades"] = 10
        aa[1]["ev_proxy"]["expectancy"] = None
    elif breaks == "nan_expectancy":
        aa[2]["ev_proxy"]["expectancy"] = math.nan
    elif breaks == "prefixed_rows":
        rows = "sha256:" + ROWS
    elif breaks == "prefixed_rows_everywhere":  # agreeing, but not bare hex
        rows = "sha256:" + ROWS
        for r in (cand, b0s, *aa):
            r["rows_sha256"] = rows
    elif breaks == "exactly_300_no_expectancy":
        aa[0]["ev_proxy"]["trades"] = 300
        aa[0]["ev_proxy"]["expectancy"] = None
    elif breaks == "comparator_other_config":  # only the comparator-hash check can refuse
        b0s["config"]["num_leaves"] = 31
        cand["config"]["num_leaves"] = 31
    elif breaks == "comparator_rows":
        b0s["rows_sha256"] = "b" * 64
    elif breaks == "comparator_debug":
        b0s["run"]["debug"] = True
    elif breaks == "direction_inf":
        cand["direction_skill"]["lower"] = math.inf
    elif breaks == "direction_none":
        cand["direction_skill"]["lower"] = None
    elif breaks == "resamples":
        aa[0]["run"]["resamples"] = 1
    elif breaks == "floor_resamples":
        cand["run"]["floor_resamples"] = 1
    elif breaks == "no_run":
        del aa[1]["run"]
    elif breaks == "bool_expectancy":
        aa[2]["ev_proxy"]["expectancy"] = True
    elif breaks == "no_ev_proxy":
        del aa[2]["ev_proxy"]
    elif breaks == "both_reseeded":  # X1 and B0s re-drawn together: only B0s's seed pin refuses
        for r in (cand, b0s):
            r["config"]["seeds"] = [6, 7, 8, 9, 10]
    elif breaks == "fallback_x1_nan_expectancy":
        b0s["ev_proxy"]["trades"] = 10
        cand["ev_proxy"]["expectancy"] = math.nan
    elif breaks == "ev_proxy_none":
        cand["ev_proxy"] = None
    elif breaks == "run_not_a_dict":
        cand["run"] = []
    elif breaks == "inf_trades":
        cand["ev_proxy"]["trades"] = math.inf
    elif breaks == "bool_trades":
        aa[0]["ev_proxy"]["trades"] = True
    elif breaks == "no_config":
        del cand["config"]
    elif breaks == "fallback_daily_none":
        b0s["ev_proxy"]["trades"] = 10
        cand["ev_proxy"]["daily_pnl_mean"]["lower"] = None
    elif breaks == "no_expectancy":
        b0s["ev_proxy"]["expectancy"] = None
        comparator_hash = seed_free_hash(b0s)
    with pytest.raises(ValueError):
        wins(cand, b0s, aa, comparator_hash=comparator_hash, rows_sha256=rows)


def test_the_seed_free_hash_ignores_seeds_only() -> None:
    a = _result(B0_FEATURES, [1, 2, 3, 4, 5])
    b = _result(B0_FEATURES, [6, 7, 8, 9, 10])
    assert seed_free_hash(a) == seed_free_hash(b)
    b["config"]["num_leaves"] = 31
    assert seed_free_hash(a) != seed_free_hash(b)


def test_exactly_300_trades_qualifies_everywhere() -> None:
    cand, b0s, aa = _arms(trades=300, expectancy=0.2)
    b0s["ev_proxy"]["trades"] = 300
    aa[2]["ev_proxy"]["trades"] = 300
    got = _wins(cand, b0s, aa)
    assert got["wins"] and got["branch"] == "floor" and got["floor_sets"] == 4
    assert set(got["floor_values"]) == {"b0s", "aa", "aa2", "aa3"}


def test_two_qualifying_sets_use_the_noise_floor() -> None:
    cand, b0s, aa = _arms(expectancy=0.5)
    aa[0]["ev_proxy"]["expectancy"] = 0.30
    for r in aa[1:]:
        r["ev_proxy"]["trades"] = 299
    got = _wins(cand, b0s, aa)
    assert got["floor_sets"] == 2 and got["floor_values"] == {"b0s": 0.10, "aa": 0.30}
    assert got["floor"] == pytest.approx(aa_noise_floor([0.10, 0.30])) and got["floor"] > MIN_FLOOR


def test_the_pinned_seeds_and_bootstrap_seed() -> None:
    assert B0S_SEEDS == (1, 2, 3, 4, 5) and RUN_SEED == 132
    assert all(not set(a) & set(b) for i, a in enumerate([B0S_SEEDS, *AA_SEEDS])
               for b in [B0S_SEEDS, *AA_SEEDS][i + 1 :])  # fmt: skip


def test_the_comparator_hash_is_the_validated_config_not_the_raw_file() -> None:
    """The real v2 B0: the raw file omits defaults, so its pin must go through
    `LightGBMConfig`, which is the form a result's `config` carries."""
    root = Path(__file__).parents[3] / "docs" / "research"
    raw = json.loads((root / "m04-protocol-v2" / "b0.json").read_text(encoding="utf-8"))
    result = json.loads((root / "m04-v2-runs" / "b0.result.json").read_text(encoding="utf-8"))
    pinned = config_hash({k: v for k, v in LightGBMConfig.model_validate(raw).as_json.items()
                          if k != "seeds"})  # fmt: skip
    assert pinned == seed_free_hash(result)
    assert config_hash({k: v for k, v in raw.items() if k != "seeds"}) != pinned


def test_a_thin_input_without_expectancy_is_accepted_and_left_out_of_the_floor() -> None:
    cand, b0s, aa = _arms(expectancy=0.2)
    aa[1]["ev_proxy"]["trades"] = 299
    aa[1]["ev_proxy"]["expectancy"] = None
    got = _wins(cand, b0s, aa)
    assert got["wins"] and set(got["floor_values"]) == {"b0s", "aa", "aa3"}


def test_the_fallback_still_needs_x1_at_300_trades() -> None:
    cand, b0s, aa = _arms(trades=299, daily_lower=1.0)
    b0s["ev_proxy"]["trades"] = 10
    got = _wins(cand, b0s, aa)
    assert got["branch"] == "fallback" and got["floor"] is None and not got["wins"]


def _stops(cand: dict[str, Any], b0s: dict[str, Any]) -> bool:
    return stops(cand, b0s, comparator_hash=seed_free_hash(_arms()[1]), rows_sha256=ROWS)


def test_outcome_1_stops_only_on_a_counted_pre_registered_x1() -> None:
    """`no_edge` checks no run settings, rows or config, so `stops` guards it as `wins` does."""
    cand, b0s, _ = _arms(expectancy=-0.1, direction_lower=-0.01)
    assert _stops(cand, b0s)
    assert not _stops(_arms(expectancy=0.2)[0], b0s)
    for bad in (
        "debug",
        "rows",
        "seed",
        "b0s_as_x1",
        "reseeded",
        "nan",
        "no_run",
        "no_rows",
        "both_reseeded",
    ):
        c = copy.deepcopy(cand)
        if bad == "debug":
            c["run"]["debug"] = True
        elif bad == "rows":
            c["rows_sha256"] = "b" * 64
        elif bad == "seed":
            c["run"]["seed"] = 7
        elif bad == "b0s_as_x1":
            c = copy.deepcopy(b0s)
        elif bad == "reseeded":
            c["config"]["seeds"] = [99, 98, 97, 96, 95]
        elif bad == "nan":  # no_edge alone would read NaN as "has money"
            c["ev_proxy"]["expectancy"] = math.nan
        elif bad == "no_run":
            del c["run"]
        elif bad == "both_reseeded":
            c["config"]["seeds"] = [6, 7, 8, 9, 10]
            b = copy.deepcopy(b0s)
            b["config"]["seeds"] = [6, 7, 8, 9, 10]
            with pytest.raises(ValueError):
                _stops(c, b)
            continue
        else:
            del c["rows_sha256"]
        with pytest.raises(ValueError):
            _stops(c, b0s)
    with pytest.raises(ValueError):
        check_counted(cand, rows_sha256="sha256:" + ROWS)


def test_a_thin_twin_leaves_the_floor_and_the_rest_still_blocks() -> None:
    """X1 beats B0s, but by less than the floor of the three qualifying sets."""
    cand, b0s, aa = _arms()
    aa[0]["ev_proxy"]["expectancy"] = 0.20  # widens the floor
    aa[2]["ev_proxy"]["trades"] = 299
    values = [0.10, 0.20, 0.09]
    floor = aa_noise_floor(values)
    cand["ev_proxy"]["expectancy"] = 0.10 + floor - 1e-6
    got = _wins(cand, b0s, aa)
    assert got["floor_sets"] == 3 and got["floor"] == pytest.approx(floor) and not got["wins"]
    cand["ev_proxy"]["expectancy"] = 0.10 + floor + 1e-6
    assert _wins(cand, b0s, aa)["wins"]


def test_the_pinned_values() -> None:
    assert TWINS == {"aa": (6, 7, 8, 9, 10), "aa2": (11, 12, 13, 14, 15),
                     "aa3": (16, 17, 18, 19, 20)}  # fmt: skip
    assert MIN_FLOOR == 0.020


def test_a_nan_direction_lb_is_weak_in_both_outcomes() -> None:
    """v2's `no_edge` reads a NaN direction LB as weak; `wins` reads it as not > 0, so a NaN
    X1 neither stops nor wins, which is outcome 3."""
    cand, b0s, aa = _arms(expectancy=1.0, direction_lower=math.nan)
    assert not _stops(cand, b0s)
    assert not _wins(cand, b0s, aa)["wins"]


def test_a_misused_call_stays_a_type_error() -> None:
    cand, _, _ = _arms()
    with pytest.raises(TypeError):
        stops(cand, rows_sha256=ROWS)  # type: ignore[call-arg]


def test_the_pinned_seeds_are_immutable() -> None:
    assert isinstance(B0S_SEEDS, tuple) and all(isinstance(s, tuple) for s in AA_SEEDS)


def test_stops_refuses_a_nan_expectancy_at_exactly_300_trades() -> None:
    """The `>=` boundary in the identity check, which the floor branch would otherwise mask."""
    cand, b0s, _ = _arms(trades=300, expectancy=math.nan, direction_lower=-0.01)
    with pytest.raises(ValueError):
        _stops(cand, b0s)


def test_a_non_dict_config_is_refused_as_malformed() -> None:
    cand, b0s, aa = _arms()
    cand["config"] = []
    with pytest.raises(ValueError, match="malformed"):
        _wins(cand, b0s, aa)


def test_an_integer_too_large_for_a_float_is_refused() -> None:
    cand, b0s, aa = _arms()
    aa[1]["ev_proxy"]["expectancy"] = 10**400
    with pytest.raises(ValueError):
        _wins(cand, b0s, aa)


def test_a_nan_direction_x1_with_no_money_stops() -> None:
    """NaN direction is weak, so with no economic edge `no_edge` holds: outcome 1."""
    cand, b0s, _ = _arms(expectancy=-0.5, direction_lower=math.nan)
    assert _stops(cand, b0s)


def test_a_truthy_non_dict_run_is_refused_as_malformed() -> None:
    """`result.get("run") or {}` keeps a truthy list, so `run.get` raises AttributeError."""
    cand, b0s, aa = _arms()
    cand["run"] = [1]
    with pytest.raises(ValueError, match="malformed"):
        _wins(cand, b0s, aa)


@pytest.mark.parametrize("version", ["4.6.0", None])
def test_an_off_version_lightgbm_is_refused(version: str | None) -> None:
    """LightGBM is the one unpinned dependency that changes results: the run must record the
    version the lock pins (`uv.lock`)."""
    cand, b0s, aa = _arms()
    if version is None:
        del cand["run"]["lightgbm"]
    else:
        cand["run"]["lightgbm"] = version
    with pytest.raises(ValueError, match="LightGBM"):
        _wins(cand, b0s, aa)


def test_the_pinned_lightgbm_is_the_locked_one() -> None:
    lock = tomllib.loads((Path(__file__).parents[3] / "uv.lock").read_text(encoding="utf-8"))
    versions = {p["version"] for p in lock["package"] if p["name"] == "lightgbm"}
    assert versions == {LIGHTGBM_VERSION}


def test_the_installed_lightgbm_is_the_one_the_gate_requires() -> None:
    """`scripts/walkforward.py` records `lgb.__version__` as `run.lightgbm`."""
    import lightgbm

    assert lightgbm.__version__ == LIGHTGBM_VERSION
