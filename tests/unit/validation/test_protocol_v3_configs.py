"""v3's committed configs against the pinned decision code (draft §4, §6 step 3): the real
configs, not synthetic ones, must pass `v3_gates`' identity checks, or every counted X1
would be refused after the runs are spent."""

import json
from pathlib import Path
from typing import Any

from app.learning.trainer import LightGBMConfig
from app.learning.v3_gates import B0S_SEEDS, LIGHTGBM_VERSION, TWINS, seed_free_hash, stops, wins
from app.prediction.adapters.lightgbm_native import config_hash
from app.prediction.cross_market import cross_keys

ROOT = Path(__file__).parents[3]
V3 = ROOT / "docs" / "research" / "m04-protocol-v3"
ROWS = "b" * 64
B0S_HASH = "sha256:42dca4d198d22a2a217d3ca335a66267ee25a40885990a2e6d12c53ae0ad3ca0"
"""Pinned as a literal, so a change to `canonical_json` or `config_hash` cannot pass by
changing both sides of the comparison."""


def _config(name: str) -> dict[str, Any]:
    raw = json.loads((V3 / name).read_text(encoding="utf-8"))
    return LightGBMConfig.model_validate(raw).as_json


def _result(config: dict[str, Any], expectancy: float, direction: float) -> dict[str, Any]:
    """A result dict carrying a real config, as `scripts/walkforward.py evaluate` writes it."""
    return {
        "config": config,
        "rows_sha256": ROWS,
        "run": {
            "debug": False,
            "seed": 132,
            "resamples": 10000,
            "floor_resamples": 1000,
            "lightgbm": LIGHTGBM_VERSION,
        },
        "direction_skill": {"lower": direction},
        "ev_proxy": {"trades": 1000, "expectancy": expectancy, "daily_pnl_mean": {"lower": -1.0}},
    }


def _comparator_hash() -> str:
    return config_hash({k: v for k, v in _config("b0s.json").items() if k != "seeds"})


def test_b0s_is_v2s_b0_and_its_hash_matches_v2s_real_result() -> None:
    v2 = ROOT / "docs" / "research"
    assert (V3 / "b0s.json").read_bytes() == (v2 / "m04-protocol-v2" / "b0.json").read_bytes()
    b0_result = json.loads((v2 / "m04-v2-runs" / "b0.result.json").read_text(encoding="utf-8"))
    assert seed_free_hash(b0_result) == _comparator_hash() == B0S_HASH


def test_x1_is_b0s_plus_the_cross_keys_and_nothing_else() -> None:
    b0s, x1 = _config("b0s.json"), _config("x1.json")
    assert x1["features"] == [*b0s["features"], *cross_keys()]
    assert {k: v for k, v in x1.items() if k != "features"} == {
        k: v for k, v in b0s.items() if k != "features"
    }


def test_the_seeds_are_the_pinned_sets() -> None:
    assert tuple(_config("b0s.json")["seeds"]) == B0S_SEEDS
    assert tuple(_config("x1.json")["seeds"]) == B0S_SEEDS
    for name, seeds in TWINS.items():
        twin = _config(f"{name}.json")
        assert tuple(twin["seeds"]) == seeds
        assert {k: v for k, v in twin.items() if k != "seeds"} == {
            k: v for k, v in _config("b0s.json").items() if k != "seeds"
        }


def test_the_debug_config_is_x1_on_smoke_settings_only() -> None:
    debug, x1 = _config("x1_debug.json"), _config("x1.json")
    smoke = {"seeds": [1, 2], "min_data_in_leaf": 50, "num_boost_round": 300}
    assert {k: debug[k] for k in smoke} == smoke
    assert {k: v for k, v in debug.items() if k not in smoke} == {
        k: v for k, v in x1.items() if k not in smoke
    }


def test_the_real_configs_pass_stops_and_wins() -> None:
    b0s = _result(_config("b0s.json"), 0.10, 0.01)
    twins = [
        _result(_config(f"{n}.json"), e, 0.01)
        for n, e in zip(TWINS, (0.11, 0.09, 0.10), strict=True)
    ]
    x1 = _result(_config("x1.json"), 0.50, 0.02)
    h = _comparator_hash()
    assert not stops(x1, b0s, comparator_hash=h, rows_sha256=ROWS)
    assert wins(x1, b0s, twins, comparator_hash=h, rows_sha256=ROWS)["wins"]
    weak = _result(_config("x1.json"), -0.10, -0.01)
    assert stops(weak, b0s, comparator_hash=h, rows_sha256=ROWS)


def test_a_weak_direction_with_money_does_not_stop() -> None:
    """`stops` is v2's `no_edge`: both a weak direction and no money are needed."""
    b0s = _result(_config("b0s.json"), 0.10, 0.01)
    x1 = _result(_config("x1.json"), 0.30, -0.01)
    assert not stops(x1, b0s, comparator_hash=_comparator_hash(), rows_sha256=ROWS)
