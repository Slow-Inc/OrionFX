"""The walk-forward pipeline CLI end to end (#132): backfill the recorder over imported
bars, export the transform dataset at a protocol k and horizon, then score a config fold
by fold. Tracer fixture bars (`tests/support/tracer.py`) on the unsealed generic
`dukascopy` source; they prove the plumbing, never an edge."""

import json
import runpy
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tests.support import tracer
from tests.support.tracer import H1, M15

from app.market_data.session import XAUUSD_NY_1700
from app.market_data.sources import SourceRegistry
from app.market_data.store import CandleStore
from app.storage.db import connect, migrate, transaction

ROOT = Path(__file__).resolve().parents[2]
START, END = datetime(2026, 1, 5, tzinfo=UTC), datetime(2026, 3, 2, tzinfo=UTC)


def _cli(monkeypatch: pytest.MonkeyPatch, *argv: str) -> None:
    monkeypatch.setattr(sys, "argv", ["walkforward.py", *argv])
    runpy.run_path(str(ROOT / "scripts" / "walkforward.py"), run_name="__main__")


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "wf.db"
    conn: sqlite3.Connection = connect(path)
    migrate(conn)
    SourceRegistry(conn).register("tr", "dukascopy")
    store = CandleStore(conn, dataset_version="tr")
    m5 = tracer.m5_bars(XAUUSD_NY_1700, start=START, end=END)
    with transaction(conn):
        for b in [*m5, *tracer.resample(m5, M15), *tracer.resample(m5, H1)]:
            store.save(b)
    conn.close()
    return path


def test_backfill_export_and_evaluate_run_end_to_end(
    db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    common = ["--db", str(db), "--version", "tr", "--start", "2026-01-05", "--end", "2026-03-02",
              "--horizon-bars", "1"]  # fmt: skip
    _cli(monkeypatch, "backfill", *common, "--step-days", "10")
    out = tmp_path / "ds.jsonl"
    _cli(monkeypatch, "export", *common, "--k", "1.0", "--train-days", "14", "--test-days", "7",
         "--out", str(out))  # fmt: skip
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert rows and {r["feature_schema"] for r in rows} == {"m04.transforms.v1"}
    assert len({k for r in rows for k in r["folds"]["test"]}) >= 3
    config = tmp_path / "cfg.json"
    config.write_text(json.dumps({
        "features": ["H1.close_sma_atr", "M15.close_sma_atr"], "horizon": "H1",
        "horizon_bars": 1, "seeds": [1], "num_leaves": 4, "max_depth": 3,
        "min_data_in_leaf": 20, "learning_rate": 0.1, "num_boost_round": 50,
        "early_stopping_rounds": 5, "lambda_l2": 1.0}), encoding="utf-8")  # fmt: skip
    result_path = tmp_path / "res.json"
    _cli(monkeypatch, "evaluate", "--rows", str(out), "--config", str(config), "--out",
         str(result_path), "--resamples", "50", "--debug")  # fmt: skip
    result = json.loads(result_path.read_text(encoding="utf-8"))
    assert result["n_rows"] > 0 and len(result["per_window"]) >= 2
    assert result["ev_proxy"]["cost"] == pytest.approx(1.07)
    assert len(result["rows_sha256"]) == 64


def test_a_backfill_past_the_seal_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "s.db"
    conn = connect(path)
    migrate(conn)
    SourceRegistry(conn).register("hd", "histdata-xauusd")
    conn.close()
    with pytest.raises(Exception, match="sealed"):
        _cli(monkeypatch, "backfill", "--db", str(path), "--version", "hd", "--start",
             "2023-11-01", "--end", "2023-12-31")  # fmt: skip
