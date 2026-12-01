"""The store ordering check (#225; v3 draft section 6 step 2): within a (version, symbol,
timeframe) series, `available_at` must rise strictly with `open_time`, or the readers that
pick bars by availability and by open time can disagree."""

import runpy
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.core.contracts import CandleClosed
from app.core.enums import Timeframe
from app.core.time import utc_iso
from app.market_data.store import CandleStore

SCRIPT = str(Path(__file__).parents[2] / "scripts" / "store_order_check.py")
T0 = datetime(2023, 1, 2, tzinfo=UTC)


def _check() -> Any:
    return runpy.run_path(SCRIPT)["ordering_violations"]


def _bar(conn: sqlite3.Connection, version: str, symbol: str, tf: str, i: int,
         avail_min: float) -> None:  # fmt: skip
    conn.execute(
        "INSERT INTO candles VALUES (?, ?, ?, ?, ?, ?)",
        (version, symbol, tf, utc_iso(T0 + timedelta(minutes=15 * i)),
         utc_iso(T0 + timedelta(minutes=avail_min)), "{}"),
    )  # fmt: skip


def _series(conn: sqlite3.Connection, version: str, symbol: str, avails: list[float]) -> None:
    for i, a in enumerate(avails):
        _bar(conn, version, symbol, "M15", i, a)


def test_a_strictly_rising_series_has_no_violation(conn: sqlite3.Connection) -> None:
    _series(conn, "v1", "XAUUSD", [15, 30, 45, 60])
    _series(conn, "x1", "XAGUSD", [15, 30, 45, 60])
    assert _check()(conn, ["v1", "x1"]) == {}


def test_a_tie_in_the_middle_of_the_history_counts(conn: sqlite3.Connection) -> None:
    _series(conn, "v1", "XAUUSD", [15, 30, 30, 60, 75])
    assert _check()(conn, ["v1"]) == {("v1", "XAUUSD", "M15"): 1}


def test_a_late_bar_is_measured_against_every_earlier_bar(conn: sqlite3.Connection) -> None:
    """A bar available after the next two counts both of them, not only its neighbour."""
    _series(conn, "v1", "XAUUSD", [15, 90, 45, 60, 120])
    assert _check()(conn, ["v1"]) == {("v1", "XAUUSD", "M15"): 2}


def test_series_are_checked_separately_and_other_versions_are_ignored(
    conn: sqlite3.Connection,
) -> None:
    _series(conn, "v1", "XAUUSD", [15, 30, 45])
    for i, a in enumerate([10, 20, 30]):  # H1 interleaves M15's availability: not a violation
        _bar(conn, "v1", "XAUUSD", "H1", i, a)
    _series(conn, "other", "XAUUSD", [60, 30])
    assert _check()(conn, ["v1"]) == {}
    assert _check()(conn, ["other"]) == {("other", "XAUUSD", "M15"): 1}


def test_the_cli_exits_nonzero_on_a_violation_and_names_the_series(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    db = conn.execute("PRAGMA database_list").fetchone()[2]
    _series(conn, "v1", "XAUUSD", [15, 30, 45])
    _series(conn, "x1", "XAGUSD", [15, 15])
    conn.commit()
    monkeypatch.setattr("sys.argv", ["store_order_check.py", "--db", db, "v1"])
    runpy.run_path(SCRIPT, run_name="__main__")
    assert capsys.readouterr().out.splitlines() == [
        "v1 XAUUSD M15 rows=3 violations=0", "ordering violations: 0"]  # fmt: skip
    monkeypatch.setattr("sys.argv", ["store_order_check.py", "--db", db, "v1", "x1"])
    with pytest.raises(SystemExit, match="1 ordering violation"):
        runpy.run_path(SCRIPT, run_name="__main__")
    assert "x1 XAGUSD M15 rows=2 violations=1" in capsys.readouterr().out


def test_the_cli_refuses_a_version_with_no_bars(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mistyped version would otherwise pass with zero rows checked."""
    db = conn.execute("PRAGMA database_list").fetchone()[2]
    _series(conn, "v1", "XAUUSD", [15, 30])
    conn.commit()
    monkeypatch.setattr("sys.argv", ["store_order_check.py", "--db", db, "v1", "nope"])
    with pytest.raises(SystemExit, match="no bars for version nope"):
        runpy.run_path(SCRIPT, run_name="__main__")


def test_a_fractional_second_sorts_after_the_whole_second(conn: sqlite3.Connection) -> None:
    """The text comparison relies on `utc_iso`'s format: 12:00:00 before 12:00:00.5."""
    _series(conn, "v1", "XAUUSD", [15, 15 + 0.5 / 60, 30])
    assert _check()(conn, ["v1"]) == {}


def test_the_cli_refuses_a_missing_store_without_creating_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "nope.db"
    monkeypatch.setattr("sys.argv", ["store_order_check.py", "--db", str(db), "v1"])
    with pytest.raises(SystemExit, match="no store"):
        runpy.run_path(SCRIPT, run_name="__main__")
    assert not db.exists()


def test_bars_inserted_out_of_open_time_order_are_ordered_by_open_time(
    conn: sqlite3.Connection,
) -> None:
    """The window orders by `open_time`, not by insertion (rowid) order."""
    for i, a in [(2, 45), (0, 15), (3, 60), (1, 30)]:
        _bar(conn, "v1", "XAUUSD", "M15", i, a)
    assert _check()(conn, ["v1"]) == {}


def _candle(i: int, avail_min: float) -> CandleClosed:
    t = T0 + timedelta(minutes=15 * i)
    c = Decimal("2000") + i
    return CandleClosed(symbol="XAUUSD", timeframe=Timeframe.M15, open_time=t,
                        close_time=t + timedelta(minutes=15), open=c, high=c, low=c, close=c,
                        volume=None, available_at=T0 + timedelta(minutes=avail_min))  # fmt: skip


@pytest.mark.parametrize(("avails", "violations"), [
    ([15, 30, 45, 60, 75, 90], 0), ([15, 45, 45, 60, 75, 90], 1), ([15, 30, 120, 60, 75, 90], 3),
])  # fmt: skip
def test_zero_violations_means_both_readers_pick_the_same_bars(
    conn: sqlite3.Connection, avails: list[float], violations: int
) -> None:
    """The premise v3 rests on, end to end through `CandleStore`: with 0 violations the
    newest-by-availability and newest-by-open readers agree at every as-of and limit."""
    store = CandleStore(conn, dataset_version="v1")
    for i, a in reversed(list(enumerate(avails))):
        store.save(_candle(i, a))
    assert sum(_check()(conn, ["v1"]).values()) == violations
    agree = all(
        [b.open_time for b in store.bars("XAUUSD", Timeframe.M15, as_of=T0 + timedelta(minutes=m),
                                         limit=n)]
        == [b.open_time for b in store.newest_by_open("XAUUSD", Timeframe.M15,
                                                      as_of=T0 + timedelta(minutes=m), limit=n)]
        for m in range(0, 130, 5) for n in (1, 2, 3)
    )  # fmt: skip
    if violations == 0:
        assert agree
    elif avails[2] == 120:  # an inversion: the readers disagree at some as-of
        assert not agree
    # a tie may or may not split the readers (SQLite's order among ties is arbitrary);
    # the check counts it either way, which is the point


def test_the_cli_reads_a_store_whose_path_has_a_space_and_a_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The read-only URI is percent-encoded (`Path.as_uri`), as `storage.backup` does."""
    from app.storage.db import connect, migrate

    db = tmp_path / "my store #1.db"
    c = connect(db)
    migrate(c)
    _series(c, "v1", "XAUUSD", [15, 30])
    c.commit()
    c.close()
    monkeypatch.setattr("sys.argv", ["store_order_check.py", "--db", str(db), "v1"])
    runpy.run_path(SCRIPT, run_name="__main__")
    assert capsys.readouterr().out.splitlines()[-1] == "ordering violations: 0"
