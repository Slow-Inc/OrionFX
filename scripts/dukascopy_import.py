"""Fetch Dukascopy M1 candles into the local cache, then import them (#128, #212).

Owner decision 2026-11-28: Dukascopy is the spread source and gap fill (HistData is the bulk
corpus). Two steps, so the slow,
polite download can run in any order while the import stays in time order:

    uv run python scripts/dukascopy_import.py fetch --start 2022-01-01 --end 2026-11-28
    uv run python scripts/dukascopy_import.py fetch --start 2008-01-01 --end 2009-01-01
    uv run python scripts/dukascopy_import.py import --db <scratch.db> --start 2008-01-01 \\
        --end 2023-11-28 --version duka-xau-v1

  An import `--end` past the seal (`SEALED_FROM`) is refused (#178).

- `fetch` checks the price scale and the 0-based month on a reference day first, then
  downloads day files one at a time (`DukascopyFetcher`: pause, backoff, cache under
  `data/historical/dukascopy/`, gitignored). It stops if free disk would fall below
  `--min-free-gb`.
- `import` reads only the cache (no network), imports into the given SQLite file (never
  `data/orionfx.db` by default), and prints the report: rows, audit, filled runs, issues,
  timings, and the measured spread per era beside STRESSED_COST (information only).
"""

import argparse
import shutil
import sys
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.core.bet import STRESSED_COST
from app.core.enums import Timeframe
from app.learning.cost_log import era_costs
from app.market_data.dukascopy import (
    SIDES,
    DukascopyFetcher,
    DukascopyM1Source,
    check_day,
    decode_candles,
    price_divisor,
)
from app.market_data.history import import_history
from app.market_data.session import MAX_CLOSED, SATURDAY
from app.market_data.sources import NO_TRADE_FILL, SEALED_FROM
from app.market_data.store import CandleStore
from app.storage.db import connect, migrate

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "historical" / "dukascopy"
SOURCES = {"XAUUSD": "dukascopy-xauusd", "XAGUSD": "dukascopy-xagusd", "EURUSD": "dukascopy-eurusd"}
"""The source key each `--symbol` imports under (`SOURCE_SYMBOLS`). XAGUSD and EURUSD are
data-only cross-market symbols (#207, #209)."""
SOURCE = SOURCES["XAUUSD"]
LEAD = MAX_CLOSED + max(NO_TRADE_FILL[k] for k in SOURCES.values()) + timedelta(days=1)
"""The importer reads MAX_CLOSED + the no-tick fill limit before a range (`import_history`);
fetch that too, plus a day for whole-day files."""
REFERENCES: dict[str, tuple[date, tuple[Decimal, Decimal]]] = {
    "XAUUSD": (date(2020, 8, 6), (Decimal(1990), Decimal(2100))),
    "XAGUSD": (date(2022, 6, 15), (Decimal("20.5"), Decimal("22.5"))),
    "EURUSD": (date(2022, 6, 15), (Decimal("1.03"), Decimal("1.06"))),
}
"""Per symbol, a reference day and a price range that a wrong scale or month fails.
- XAUUSD: gold's record near $2,070 on 2020-08-06 [from memory, not a cited source]; July
  (~$1,780), September (~$1,930) and a x10 divisor fall outside it.
- XAGUSD and EURUSD: measured on Dukascopy BID 2022-06-15 (2026-11-30, #212): XAGUSD
  21.032..21.841, EURUSD 1.0359..1.05077. A x10 divisor and the July file (XAGUSD ~18.7,
  EURUSD ~1.00-1.01 [from memory]) fall outside."""


def _utc(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=UTC)


def check_reference(fetcher: DukascopyFetcher, symbol: str = "XAUUSD") -> None:
    """Refuse the fetch unless the symbol's reference day decodes as expected: every bid and
    ask candle well formed and inside its range, and ask >= bid (`check_day`)."""
    day, (low, high) = REFERENCES[symbol]
    sides = [
        [c for c in decode_candles(fetcher.day_file(symbol, s, day), day,
                                  divisor=price_divisor(symbol))
         if c.volume > 0]
        for s in SIDES
    ]  # fmt: skip
    problems = check_day(*sides, low, high)
    if problems:
        sys.exit(f"{symbol} reference day {day} fails ({len(problems)} problems, first:"
                 f" {problems[0]}): check PRICE_DIVISORS, field order, month")  # fmt: skip
    closes = [c.close for c in sides[0]]
    print(f"{symbol} reference {day}: bid close {min(closes)}..{max(closes)}, checks pass")


def fetch(args: argparse.Namespace) -> None:
    fetcher = DukascopyFetcher(args.cache, interval=args.interval)
    check_reference(fetcher, args.symbol)
    day, t0 = args.start - LEAD, time.perf_counter()  # the importer reads LEAD back
    while day < args.end:
        free_gb = shutil.disk_usage(args.cache).free / 1e9
        if free_gb < args.min_free_gb:
            sys.exit(f"stopped at {day}: {free_gb:.1f} GB free < {args.min_free_gb} GB")
        if day.weekday() != SATURDAY:
            for side in SIDES:
                fetcher.day_file(args.symbol, side, day)
        if day.day == 1:
            print(f"{day} requests={fetcher.requests} {time.perf_counter() - t0:.0f}s "
                  f"free={free_gb:.1f}GB", flush=True)  # fmt: skip
        day += timedelta(days=1)
    print(f"done {args.start}..{args.end} requests={fetcher.requests}")


def _offline(url: str, user_agent: str, timeout: float) -> tuple[int, bytes]:
    raise RuntimeError(f"import reads the cache only; {url} is not cached")


def run_import(args: argparse.Namespace) -> None:
    fetcher = DukascopyFetcher(args.cache, transport=_offline)
    source = DukascopyM1Source(fetcher, symbol=args.symbol)
    key = SOURCES[args.symbol]
    conn = connect(args.db)
    migrate(conn)
    t0 = time.perf_counter()
    report = import_history(conn, source, data_source=key, symbol=args.symbol,
                            dataset_version=args.version, start=_utc(args.start),
                            end=_utc(args.end))  # fmt: skip
    elapsed = time.perf_counter() - t0
    print(f"import {args.start}..{args.end}: {elapsed:.1f}s, {len(report.chunks)} chunks")
    store = CandleStore(conn, dataset_version=args.version)
    for tf in Timeframe:
        n = conn.execute("SELECT COUNT(*) FROM candles WHERE dataset_version = ? AND"
                         " timeframe = ?", (args.version, tf.value)).fetchone()[0]  # fmt: skip
        print(f"  {tf.value}: rows={n} in_closed={report.in_closed(tf)}"
              f" unexpected_gaps={report.unexpected_gaps(tf)}")  # fmt: skip
    print(f"  filled runs={len(report.filled_runs)} minutes={report.filled_minutes}"
          f" issues={dict(report.issues)} fits={report.fits}")  # fmt: skip
    if args.symbol != "XAUUSD":
        return  # the spread-per-era log is priced against XAUUSD's STRESSED_COST only
    sealed = SEALED_FROM[SOURCE]
    m15 = store.bars("XAUUSD", Timeframe.M15, as_of=sealed, after=_utc(args.start) - timedelta(1))
    rows = era_costs(source.m1_bars(_utc(args.start), min(_utc(args.end), sealed)), m15,
                     sealed_from=sealed)  # fmt: skip
    print(f"spread per era (before {sealed.date()}), STRESSED_COST spread"
          f" {STRESSED_COST.spread}, total {STRESSED_COST.total}:")  # fmt: skip
    for r in rows:
        print(f"  {r.era}: minutes={r.minutes} median_spread={r.median_spread}"
              f" median_spread/ATR_M15={r.median_spread_over_atr}")  # fmt: skip


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    i = sub.add_parser("import")
    for s in (f, i):
        s.add_argument("--start", type=date.fromisoformat, required=True)
        s.add_argument("--end", type=date.fromisoformat, required=True)
        s.add_argument("--cache", type=Path, default=CACHE)
        s.add_argument("--symbol", choices=sorted(SOURCES), default="XAUUSD")
    f.add_argument("--interval", type=float, default=1.0)
    f.add_argument("--min-free-gb", type=float, default=3.0)
    i.add_argument("--db", type=Path, required=True)
    i.add_argument("--version", required=True)
    args = p.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    if args.cmd == "fetch":
        fetch(args)
    else:
        run_import(args)


if __name__ == "__main__":
    main()
