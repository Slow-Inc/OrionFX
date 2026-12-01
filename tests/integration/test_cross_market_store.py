"""`cross_from_store` (#216): the one reader export and live are to call. It reads each
cross symbol from its own dataset version, point in time, and matches the pure function."""

import sqlite3
from datetime import UTC, datetime, timedelta

from tests.support.cross_market import SCHEDULES, cross_bars

from app.core.enums import Timeframe
from app.market_data.store import CandleStore
from app.prediction.cross_market import cross_features, cross_from_store, cross_keys

T = datetime(2026, 1, 7, 15, 30, tzinfo=UTC)


def test_the_store_reader_matches_the_pure_function_and_reads_nothing_after_t(
    conn: sqlite3.Connection,
) -> None:
    later = T + timedelta(hours=6)
    full = cross_bars(later)  # the stores also hold six hours of bars after t
    stores = {"XAGUSD": CandleStore(conn, dataset_version="hd-xag-t"),
              "EURUSD": CandleStore(conn, dataset_version="hd-eur-t")}  # fmt: skip
    for sym, store in stores.items():
        for series in full[sym].values():
            for bar in series:
                store.save(bar)
    got = cross_from_store(T, stores, SCHEDULES)
    assert got == cross_features(T, cross_bars(T), SCHEDULES)
    assert all(got[k] is not None for k in cross_keys())


def test_a_symbol_without_a_store_or_in_another_version_gives_none(
    conn: sqlite3.Connection,
) -> None:
    bars = cross_bars(T)
    store = CandleStore(conn, dataset_version="hd-xag-t")
    for bar in bars["XAGUSD"][Timeframe.M15] + bars["XAGUSD"][Timeframe.H1]:
        store.save(bar)
    other = CandleStore(conn, dataset_version="hd-eur-t")  # EURUSD's version, empty
    got = cross_from_store(T, {"XAGUSD": store, "EURUSD": other}, SCHEDULES)
    assert all(got[k] is None for k in cross_keys() if k.startswith("X.EURUSD."))
    assert all(got[k] is not None for k in cross_keys() if k.startswith("X.XAGUSD."))
    assert cross_from_store(T, {"XAGUSD": store}, SCHEDULES)["X.EURUSD.H1.log_return"] is None


def test_bars_of_another_version_never_leak_in(conn: sqlite3.Connection) -> None:
    bars = cross_bars(T)
    other = CandleStore(conn, dataset_version="eur-other")
    for series in bars["EURUSD"].values():
        for bar in series:
            other.save(bar)
    read = {
        "XAGUSD": CandleStore(conn, dataset_version="hd-xag-t"),
        "EURUSD": CandleStore(conn, dataset_version="hd-eur-t"),
    }  # both empty
    got = cross_from_store(T, read, SCHEDULES)
    assert all(v is None for v in got.values())


def test_regression_225_the_newest_bars_by_open_time_are_read_even_if_one_arrived_late(
    conn: sqlite3.Connection,
) -> None:
    """An old bar backfilled late ties the newest bar's `available_at`: taking the newest by
    availability could skip the bar before the newest, so the reader orders by open time."""
    bars = cross_bars(T)
    m15 = bars["EURUSD"][Timeframe.M15]
    late = m15[-3].model_copy(update={"available_at": T})
    stored = {**bars["EURUSD"], Timeframe.M15: [*m15[:-3], late, *m15[-2:]]}
    store = CandleStore(conn, dataset_version="hd-eur-t")
    for series in stored.values():
        for bar in series:
            store.save(bar)
    got = cross_from_store(T, {"EURUSD": store}, SCHEDULES)
    want = cross_features(T, {"EURUSD": stored}, SCHEDULES)
    assert {k: v for k, v in got.items() if "EURUSD" in k} == {
        k: v for k, v in want.items() if "EURUSD" in k}  # fmt: skip
    assert got["X.EURUSD.M15.log_return"] is not None
    newest = store.newest_by_open("EURUSD", Timeframe.M15, as_of=T, limit=2)
    assert [b.open_time for b in newest] == [m15[-2].open_time, m15[-1].open_time]


def _plan_of_newest_by_open(conn: sqlite3.Connection, store: CandleStore) -> str:
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    try:
        store.newest_by_open("EURUSD", Timeframe.M15, as_of=T, limit=2)
    finally:
        conn.set_trace_callback(None)
    (sql,) = [s for s in seen if s.lstrip().upper().startswith("SELECT")]
    return " | ".join(str(r[3]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql))


def test_newest_by_open_walks_the_primary_key_back_from_as_of(conn: sqlite3.Connection) -> None:
    """Regression: ordering by open time over the `available_at` index sorted every bar
    before t on each call, so a 2009-2023 export grew quadratically (#141, v3 step 4)."""
    plan = _plan_of_newest_by_open(conn, CandleStore(conn, dataset_version="hd-eur-t"))
    assert "TEMP B-TREE" not in plan, plan
    assert "PRIMARY KEY" in plan or "sqlite_autoindex_candles" in plan, plan


def test_newest_by_open_equals_a_brute_force_read_at_every_as_of(
    conn: sqlite3.Connection,
) -> None:
    """Every stored bar has open_time < close_time <= available_at (CandleClosed), so the
    open-time bound drops nothing; a late bar (#225) is still found."""
    bars = cross_bars(T + timedelta(hours=6))["EURUSD"][Timeframe.M15]
    late = bars[-30].model_copy(update={"available_at": T})
    stored = [*bars[:-30], late, *bars[-29:]]
    store = CandleStore(conn, dataset_version="hd-eur-t")
    for bar in stored:
        store.save(bar)
    for i in range(0, 8 * 60, 5):
        t = T - timedelta(hours=2) + timedelta(minutes=i)
        for limit in (1, 2, 13):
            want = sorted((b for b in stored if b.available_at <= t),
                          key=lambda b: b.open_time)[-limit:]  # fmt: skip
            got = store.newest_by_open("EURUSD", Timeframe.M15, as_of=t, limit=limit)
            assert got == want, (t, limit)
    first = min(b.open_time for b in stored)
    assert store.newest_by_open("EURUSD", Timeframe.M15, as_of=first, limit=2) == []
    everything = store.newest_by_open("EURUSD", Timeframe.M15, as_of=T + timedelta(days=9),
                                      limit=len(stored) + 5)  # fmt: skip
    assert everything == sorted(stored, key=lambda b: b.open_time)
