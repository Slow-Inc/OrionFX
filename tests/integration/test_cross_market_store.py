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
