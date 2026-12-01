"""v3 §6 step 5: viability on the same-rows subset's rows (model-free). Label shares, the
direction-row share and the median stressed cost/d, per year and per scored test window."""

import json
import runpy
from pathlib import Path
from typing import Any

import pytest

from app.core.bet import STRESSED_COST

SCRIPT = str(Path(__file__).parents[3] / "docs" / "research" / "m04-protocol-v3"
             / "subset_viability.py")  # fmt: skip


def _row(as_of: str, outcome: str | None, distance: str, tests: list[int]) -> dict[str, Any]:
    label = None if outcome is None else {"outcome": outcome, "distance": distance}
    return {"as_of": as_of, "barrier_labels": {"H1x12": label}, "split": "development",
            "folds": {"train": [], "test": tests}}  # fmt: skip


ROWS = [
    _row("2021-03-01T10:00:00+00:00", "UP", "10.7", [1]),
    _row("2021-03-01T11:00:00+00:00", "DOWN", "21.4", [1]),
    _row("2021-03-02T10:00:00+00:00", "FLAT", "10.7", [1]),
    _row("2022-05-02T10:00:00+00:00", "UP", "5.35", [2]),
    _row("2022-05-02T11:00:00+00:00", None, "5.35", [2]),
    _row("2022-05-03T10:00:00+00:00", "UP", "10.7", [0]),  # test fold 0 is never scored
    {**_row("2022-06-01T10:00:00+00:00", "DOWN", "10.7", []), "split": "holdout"},  # never read
]


def _summary() -> Any:
    return runpy.run_path(SCRIPT)["summarise"]


def test_label_shares_direction_share_and_cost_per_year() -> None:
    got = _summary()(ROWS, label="H1x12")
    y21 = got["years"]["2021"]
    assert y21["labelled"] == 3 and y21["shares"] == pytest.approx(
        {"UP": 1 / 3, "DOWN": 1 / 3, "FLAT": 1 / 3})  # fmt: skip
    assert y21["direction_share"] == pytest.approx(2 / 3)
    cost = float(STRESSED_COST.total)
    assert y21["median_cost_d"] == pytest.approx(cost / 10.7)  # median of 1/10.7, 1/21.4, 1/10.7
    y22 = got["years"]["2022"]
    assert y22["rows"] == 3 and y22["labelled"] == 2 and y22["shares"]["UP"] == pytest.approx(1)
    assert y22["no_label_rate"] == pytest.approx(1 / 3) and y22["bad_distance"] == 0
    assert got["all"]["rows"] == 6  # the holdout row is never read


def test_scored_windows_skip_test_fold_0_and_pool_the_rest() -> None:
    got = _summary()(ROWS, label="H1x12")
    assert set(got["windows"]) == {"0", "1"}  # keyed by model fold: k scores test fold k+1
    assert got["windows"]["0"]["labelled"] == 3
    assert got["scored"]["labelled"] == 4 and got["scored"]["direction_share"] == pytest.approx(
        3 / 4
    )


def test_the_cli_writes_json_and_states_it_is_not_gated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "subset.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in ROWS), encoding="utf-8")
    out = tmp_path / "viability.json"
    monkeypatch.setattr("sys.argv", ["subset_viability.py", str(src), str(out)])
    runpy.run_path(SCRIPT, run_name="__main__")
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["rows_sha256"] and data["gated"] is False
    assert "reported, not gated" in capsys.readouterr().out


def _neff() -> Any:
    return runpy.run_path(str(Path(SCRIPT).parent / "measure_neff.py"))


def test_one_neff_measurement_covers_both_arms_or_refuses() -> None:
    same = {"n_eff": {"1": 200, "2": 210}, "scored": {"1": 900, "2": 950}}
    assert _neff()["same_rows"](same, dict(same)) == same
    other = {"n_eff": {"1": 200, "2": 190}, "scored": {"1": 900, "2": 880}}
    with pytest.raises(ValueError, match=r"windows \['2'\]"):
        _neff()["same_rows"](same, other)


def test_same_rows_refuses_when_only_n_eff_differs() -> None:
    same = {"n_eff": {"1": 200, "2": 210}, "scored": {"1": 900, "2": 950}}
    n_only = {"n_eff": {"1": 200, "2": 205}, "scored": {"1": 900, "2": 950}}
    with pytest.raises(ValueError, match=r"windows \['2'\]"):
        _neff()["same_rows"](same, n_only)


def test_a_bad_distance_is_counted_and_kept_out_of_cost() -> None:
    rows = [_row("2021-03-01T10:00:00+00:00", "UP", "10.7", [1]),
            _row("2021-03-01T11:00:00+00:00", "UP", "0", [1])]  # fmt: skip
    got = _summary()(rows, label="H1x12")["years"]["2021"]
    assert got["bad_distance"] == 1 and got["labelled"] == 2
    assert got["median_cost_d"] == pytest.approx(float(STRESSED_COST.total) / 10.7)


def test_same_rows_refuses_when_only_scored_differs() -> None:
    same = {"n_eff": {"1": 200, "2": 210}, "scored": {"1": 900, "2": 950}}
    scored_only = {"n_eff": {"1": 200, "2": 210}, "scored": {"1": 900, "2": 940}}
    with pytest.raises(ValueError, match=r"windows \['2'\]"):
        _neff()["same_rows"](same, scored_only)


def test_a_group_with_no_labels_reports_nones_not_errors() -> None:
    rows = [_row("2021-03-01T10:00:00+00:00", None, "10.7", [1]),
            _row("2022-03-01T10:00:00+00:00", "UP", "10.7", [1])]  # fmt: skip
    y21 = _summary()(rows, label="H1x12")["years"]["2021"]
    assert y21["labelled"] == 0 and y21["no_label_rate"] == 1.0
    assert y21["shares"] == {} and y21["direction_share"] is None and y21["median_cost_d"] is None


def test_a_file_without_the_label_key_is_refused() -> None:
    """A wrong-horizon export would otherwise look like 100% unlabelled rows."""
    rows = [
        {**_row("2021-03-01T10:00:00+00:00", "UP", "10.7", [1]), "barrier_labels": {"H1x6": None}}
    ]
    with pytest.raises(ValueError, match="H1x12"):
        _summary()(rows, label="H1x12")


def test_cost_d_is_v2s_decimal_definition() -> None:
    """Pins the value to v2's `cost_over_atr` (an equivalence check: at TARGET_ATR = 1 the
    old float formula gave the same number, so this guards against drift, not a past bug)."""
    from decimal import Decimal

    from app.core.bet import TARGET_ATR, cost_over_atr

    got = _summary()(ROWS, label="H1x12")["years"]["2022"]["median_cost_d"]
    v2 = [cost_over_atr(STRESSED_COST, Decimal(d) / TARGET_ATR) for d in ("5.35", "10.7")]
    assert got == pytest.approx(float((v2[0] + v2[1]) / 2))  # the median of two labels


def test_a_row_without_barrier_labels_is_refused_cleanly() -> None:
    with pytest.raises(ValueError, match="H1x12"):
        _summary()([{"as_of": "2021-01-04T10:00:00+00:00", "split": "development",
                     "folds": {"train": [], "test": [1]}}], label="H1x12")  # fmt: skip
