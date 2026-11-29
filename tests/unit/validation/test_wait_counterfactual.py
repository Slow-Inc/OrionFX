"""v3 item 0's research script (#132): the quartile split, the kept mean, the causal
hour-prior rule and the two refusals are pinned on a tiny synthetic input."""

import json
import runpy
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[3] / "docs" / "research" / "m04-v2-runs" / "wait_counterfactual.py"
HOUR = 3600


def _write(tmp_path: Path, trades: list[dict], scored: list[dict]) -> tuple[str, str]:
    result = tmp_path / "result.json"
    result.write_text(json.dumps({"ev_proxy": {"trade_list": trades}}), encoding="utf-8")
    rows = tmp_path / "scored.jsonl"
    rows.write_text("".join(json.dumps(r) + "\n" for r in scored), encoding="utf-8")
    return str(result), str(rows)


def _run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    monkeypatch.setattr("sys.argv", [str(SCRIPT), *argv])
    runpy.run_path(str(SCRIPT), run_name="__main__")
    return capsys.readouterr().out


def _fixture() -> tuple[list[dict], list[dict]]:
    """Fold 0 has no earlier window. Fold 1 (hour 0) sees fold 0's labels: 3 FLAT of 4."""
    scored = [{"as_of": float(i * HOUR * 24), "model_fold": 0, "label": 2 if i < 3 else 0,
               "probs": [0.2, 0.2, 0.6]} for i in range(4)]  # fmt: skip
    trades = []
    for i, (p_flat, pnl) in enumerate([(0.1, -1.0), (0.2, -2.0), (0.3, 1.0), (0.4, 4.0)]):
        t = float((10 + i) * HOUR * 24)
        scored.append(
            {"as_of": t, "model_fold": 1, "label": 0, "probs": [0.5, 0.5 - p_flat, p_flat]}
        )
        trades.append({"entry": t, "pnl": pnl})
    return trades, scored


def test_the_quartiles_kept_mean_and_causal_prior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _run(monkeypatch, capsys, *_write(tmp_path, *_fixture()))
    assert "B0 P(FLAT): trades 4 mean pnl +0.500" in out
    assert "Q1: n 1 P(FLAT) 0.1000-0.1000 mean pnl -1.000 win 0.00" in out
    assert "Q4: n 1 P(FLAT) 0.4000-0.4000 mean pnl +4.000 win 1.00" in out
    assert "skip Q4: kept mean -0.667" in out
    # the causal prior for fold 1 at hour 0 is fold 0's FLAT share, 3 of 4
    assert "causal hour prior: 0 trades have no earlier window (by fold: {})" in out
    assert "causal hour prior P(FLAT): trades 4" in out and "P(FLAT) 0.7500-0.7500" in out


def test_trades_with_no_earlier_window_are_counted_by_fold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    trades, scored = _fixture()
    for r in scored:
        r["model_fold"] = 0  # every trade is in the first window
    with pytest.raises(SystemExit, match="fewer than 4 trades"):  # the arm is then empty
        _run(monkeypatch, capsys, *_write(tmp_path, trades, scored))
    out = capsys.readouterr().out
    assert "causal hour prior: 4 trades have no earlier window (by fold: {0: 4})" in out


def test_a_duplicate_time_or_an_unmatched_trade_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    trades, scored = _fixture()
    with pytest.raises(SystemExit, match="share an as_of"):
        _run(monkeypatch, capsys, *_write(tmp_path, trades, [*scored, scored[-1]]))
    with pytest.raises(SystemExit, match="match no scored row"):
        _run(monkeypatch, capsys, *_write(tmp_path, [*trades, {"entry": 1.5, "pnl": 0.0}], scored))


def test_the_prior_is_causal_a_first_window_trade_never_sees_later_folds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A fold-0 trade has fold-1 rows at its hour; a leave-one-window-out prior would use
    them. The causal prior must count it as having no earlier window and leave it out."""
    trades, scored = _fixture()
    t0 = float(20 * HOUR * 24)  # hour 0, fold 0, while fold 1 holds hour-0 rows
    scored.append({"as_of": t0, "model_fold": 0, "label": 0, "probs": [0.5, 0.45, 0.05]})
    trades.append({"entry": t0, "pnl": -3.0})
    out = _run(monkeypatch, capsys, *_write(tmp_path, trades, scored))
    assert "causal hour prior: 1 trades have no earlier window (by fold: {0: 1})" in out
    assert "causal hour prior P(FLAT): trades 4" in out


def test_an_uneven_count_puts_the_remainder_in_q4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    trades, scored = _fixture()
    t = float(30 * HOUR * 24)
    scored.append({"as_of": t, "model_fold": 1, "label": 0, "probs": [0.2, 0.3, 0.5]})
    trades.append({"entry": t, "pnl": 2.0})
    out = _run(monkeypatch, capsys, *_write(tmp_path, trades, scored))
    assert "Q4: n 2 P(FLAT) 0.4000-0.5000 mean pnl +3.000 win 1.00" in out
    assert "skip Q4: kept mean -0.667" in out


def test_a_trimmed_result_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    trades, scored = _fixture()
    result, rows = _write(tmp_path, trades, scored)
    Path(result).write_text(json.dumps({"ev_proxy": {"trade_list_omitted": "4 trades"}}))
    with pytest.raises(SystemExit, match="no trade_list"):
        _run(monkeypatch, capsys, result, rows)
