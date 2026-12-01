"""Store ordering check (#225; v3 draft section 6 step 2). Model-free: it reads only the
`open_time` and `available_at` columns, never prices, and opens the store read-only.

    uv run python scripts/store_order_check.py --db <store.db> <version> [<version> ...]

Within each (version, symbol, timeframe) series, `available_at` must rise strictly with
`open_time`. A bar whose `available_at` is at or before that of any bar with an earlier
open time is a violation: a tie anywhere can straddle a `LIMIT` boundary in
`CandleStore.bars(limit=...)`, and an inversion makes the newest-by-availability reader and
`newest_by_open` pick different bars. With 0 violations they pick the same bars, which is
what lets v3 expect its export hashes exactly.

Prints every series checked as `<version> <symbol> <timeframe> rows=<n> violations=<k>`, so
the record shows what was covered, then `ordering violations: 0` and exits 0; or exits 1
with the total. A missing store or a version with no bars is refused, so a typo cannot pass
with nothing checked.
"""

import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

_QUERY = """
SELECT dataset_version, symbol, timeframe, COUNT(*),
       SUM(earlier IS NOT NULL AND available_at <= earlier) FROM (
    SELECT dataset_version, symbol, timeframe, available_at,
           MAX(available_at) OVER (
               PARTITION BY dataset_version, symbol, timeframe ORDER BY open_time
               ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
           ) AS earlier
    FROM candles WHERE dataset_version IN ({versions})
)
GROUP BY dataset_version, symbol, timeframe
ORDER BY dataset_version, symbol, timeframe
"""

Series = tuple[str, str, str]


def series_report(conn: sqlite3.Connection, versions: list[str]) -> dict[Series, tuple[int, int]]:
    """(version, symbol, timeframe) -> (rows checked, violations), for every stored series.
    Timestamps are compared as stored text (`utc_iso`), the same text both readers order
    by, so text order is exactly the order the equivalence needs."""
    rows = conn.execute(_QUERY.format(versions=",".join("?" * len(versions))), versions)
    return {(v, s, tf): (n, bad) for v, s, tf, n, bad in rows}


def ordering_violations(conn: sqlite3.Connection, versions: list[str]) -> dict[Series, int]:
    """The series with violations and their counts; empty when every series is ordered."""
    return {k: bad for k, (_, bad) in series_report(conn, versions).items() if bad}


def main() -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("--db", type=Path, required=True)
    p.add_argument("versions", nargs="+")
    args = p.parse_args()
    if not args.db.is_file():
        sys.exit(f"no store at {args.db}")
    # as_uri() percent-encodes spaces, '#' and '?', as `app.storage.backup` does.
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        report = series_report(conn, args.versions)
    missing = sorted(set(args.versions) - {v for v, _, _ in report})
    if missing:
        sys.exit(f"no bars for version {', '.join(missing)}")
    for (v, s, tf), (n, bad) in report.items():
        print(f"{v} {s} {tf} rows={n} violations={bad}")
    total = sum(bad for _, bad in report.values())
    if total:
        sys.exit(f"{total} ordering violation(s)")
    print("ordering violations: 0")


if __name__ == "__main__":
    main()
