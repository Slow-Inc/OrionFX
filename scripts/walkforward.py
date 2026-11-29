"""The M04 walk-forward pipeline on imported bars (#132 protocol v2; PRD #120).

    uv run python scripts/walkforward.py backfill --db hd.db --version hd-xau-v3 \\
        --start 2009-01-01 --end 2023-11-28
    uv run python scripts/walkforward.py export --db hd.db --version hd-xau-v3 \\
        --start 2010-01-01 --end 2023-11-28 --horizon-bars 12 --k 5.5 --out ds.jsonl
    uv run python scripts/walkforward.py evaluate --rows ds.jsonl --config b0.json \\
        --commit <sha> --out b0.result.json

- `backfill` records one feature snapshot per closed M15 bar (BACKFILL provenance) with
  the techniques the M04 transforms read, on M5/M15/H1 only. It ticks the recorder with a
  clock stepped `--step-days` at a time, so each pass commits on its own and a rerun
  resumes after the last recorded bar. The clock never passes the seal.
- `export` writes the transform dataset with tb labels at the protocol's k and horizon, on
  the walk-forward fold plan (rolling `--train-days`, `--test-days`, purge by label end,
  embargo = the horizon). A one-day tail is the export's required sealed holdout; it lies
  in development data and is never read.
- `evaluate` scores one `LightGBMConfig` (JSON) with `app.learning.walkforward` and writes
  its statistics as JSON.

Development data only: every window must end by `SEALED_FROM` (refused otherwise).
"""

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import lightgbm as lgb

from app.core.bet import STRESSED_COST
from app.core.enums import Timeframe
from app.learning.bars import Horizon, Provenance
from app.learning.export import export_dataset
from app.learning.trainer import LightGBMConfig
from app.learning.walkforward import evaluate, score
from app.market_data.features import DEFAULT_TECHNIQUES
from app.market_data.sources import SourceRegistry, require_unsealed
from app.market_data.store import CandleStore
from app.runtime.market_recorder import MarketRecorder
from app.storage.db import connect, migrate

SYMBOL = "XAUUSD"
STEP = timedelta(minutes=15)
TRANSFORM_CATALOG = {"CAT-T01-01", "CAT-T01-04", "CAT-T01-05", "CAT-T01-06", "CAT-T01-07",
                     "CAT-T01-08", "CAT-T01-09"}  # fmt: skip
"""What `app.prediction.transforms` reads: SMA, RSI, MACD, ATR, ADX, DI, Bollinger."""
TECHNIQUES = tuple(t for t in DEFAULT_TECHNIQUES if t.catalog_id in TRANSFORM_CATALOG)


def _utc(text: str) -> datetime:
    d = date.fromisoformat(text)
    return datetime(d.year, d.month, d.day, tzinfo=UTC)


def _positive(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


class _Clock:
    def __init__(self, t: datetime) -> None:
        self.t = t

    def __call__(self) -> datetime:
        return self.t


def _newest(conn: sqlite3.Connection, version: str, now: datetime) -> tuple[str | None, str | None]:
    """The newest M15 bar's close known by `now`, and the newest recorded snapshot's as_of
    (both on the tables' primary-key order, so neither scans the table)."""
    key = (version, SYMBOL, Timeframe.M15.value, now.isoformat())
    bar = conn.execute(
        "SELECT MAX(open_time) FROM candles WHERE dataset_version = ? AND"
        " symbol = ? AND timeframe = ? AND available_at <= ?",
        key,
    ).fetchone()[0]
    snap = conn.execute("SELECT MAX(as_of) FROM learning_snapshots WHERE symbol = ? AND"
                        " timeframe = ? AND dataset_version = ?",
                        (SYMBOL, Timeframe.M15.value, version)).fetchone()[0]  # fmt: skip
    close = None if bar is None else (datetime.fromisoformat(bar) + STEP).isoformat()
    return close, snap


def backfill(args: argparse.Namespace) -> None:
    conn = connect(args.db)
    migrate(conn)
    # refuse a window past the seal up front, before any pass commits (#178)
    require_unsealed(SourceRegistry(conn).source_of(args.version), args.end, start=args.start)
    clock = _Clock(min(args.start + timedelta(days=args.step_days), args.end))
    recorder = MarketRecorder(
        conn, candles=CandleStore(conn, dataset_version=args.version), symbol=SYMBOL,
        timeframe=Timeframe.M15, context_timeframes=[Timeframe.M5, Timeframe.H1],
        horizons=[Horizon(Timeframe.H1, args.horizon_bars)], provenance=Provenance.BACKFILL,
        clock=clock, session=None, techniques=TECHNIQUES,
    )  # fmt: skip
    t0 = time.perf_counter()
    while True:
        recorder.tick()  # never raises: a failed pass leaves the snapshots behind the bars
        newest_bar, newest_snap = _newest(conn, args.version, clock.t)
        if newest_bar is not None and (newest_snap is None or newest_snap < newest_bar):
            sys.exit(f"recorder pass failed at {clock.t}: bars to {newest_bar}, snapshots"
                     f" to {newest_snap}; see the log")  # fmt: skip
        print(f"{clock.t:%Y-%m-%d}: snapshots to {newest_snap}"
              f" {time.perf_counter() - t0:.0f}s", flush=True)  # fmt: skip
        if clock.t >= args.end:
            break
        clock.t = min(clock.t + timedelta(days=args.step_days), args.end)


def export(args: argparse.Namespace) -> None:
    conn = connect(args.db)
    horizon = Horizon(Timeframe.H1, args.horizon_bars)
    m = export_dataset(
        conn, symbol=SYMBOL, timeframe=Timeframe.M15, horizons=[horizon],
        dataset_versions=[args.version], window_start=args.start, window_end=args.end,
        train=timedelta(days=args.train_days), test=timedelta(days=args.test_days),
        embargo=horizon.length, holdout=timedelta(days=1), dataset_id=args.dataset_id,
        version=args.dataset_version, out=args.out, transforms=True, session=None,
        barrier_k=Decimal(args.k),
    )  # fmt: skip
    print(json.dumps({"content_hash": m.content_hash, "folds": len(m.folds),
                      "label_stats": [s.model_dump(mode="json") for s in m.label_stats]},
                     indent=1))  # fmt: skip


def run_evaluate(args: argparse.Namespace) -> None:
    if args.out.resolve() in (args.rows.resolve(), args.config.resolve()):
        sys.exit("--out would overwrite an input")
    if not args.debug and args.commit == "unpinned":
        sys.exit("a counted run pins --commit (or pass --debug)")
    config = LightGBMConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
    data = args.rows.read_bytes()
    rows_ref = f"sha256:{hashlib.sha256(data).hexdigest()}"
    if args.dataset_ref is None:
        args.dataset_ref = rows_ref
    elif args.dataset_ref.startswith("sha256:") and args.dataset_ref != rows_ref:
        sys.exit(f"--dataset-ref {args.dataset_ref} is not the rows file ({rows_ref})")
    rows = [json.loads(line) for line in data.decode("utf-8").splitlines()]
    t0 = time.perf_counter()
    scoring = score(rows, config, dataset_ref=args.dataset_ref, code_commit=args.commit)
    scored = scoring.scored
    result = evaluate(scored, cost=float(STRESSED_COST.total), resamples=args.resamples,
                      seed=args.seed, floor_resamples=args.floor_resamples)  # fmt: skip
    result["config"] = config.as_json
    result["refused_folds"] = {str(k): v for k, v in scoring.refused.items()}
    result["skipped_folds"] = {str(k): v for k, v in scoring.skipped.items()}
    result["rows_sha256"] = hashlib.sha256(data).hexdigest()
    result["dataset_ref"], result["commit"] = args.dataset_ref, args.commit
    result["run"] = {
        "debug": args.debug,
        "seed": args.seed,
        "resamples": args.resamples,
        "floor_resamples": args.floor_resamples,
        "lightgbm": lgb.__version__,
    }
    result["seconds"] = round(time.perf_counter() - t0, 1)
    args.out.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    scored_path = args.out.with_suffix(".scored.jsonl")
    lines = (json.dumps(asdict(s)) + "\n" for s in scored)  # every gate's inputs
    scored_path.write_text("".join(lines), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("n_rows", "brier_skill", "ece", "ev_proxy")},
                     indent=1, default=str))  # fmt: skip


def main() -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    parsers: dict[str, argparse.ArgumentParser] = {}
    for name, fn in (("backfill", backfill), ("export", export)):
        s = parsers[name] = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--db", type=Path, required=True)
        s.add_argument("--version", required=True)
        s.add_argument("--start", type=_utc, required=True)
        s.add_argument("--end", type=_utc, required=True)
        s.add_argument("--horizon-bars", type=_positive, default=12)
    parsers["backfill"].add_argument("--step-days", type=_positive, default=30)
    e = parsers["export"]
    e.add_argument("--k", default="5.5")
    e.add_argument("--train-days", type=_positive, default=3 * 365)
    e.add_argument("--test-days", type=_positive, default=182)
    e.add_argument("--dataset-id", default="xau-m15-wf")
    e.add_argument("--dataset-version", default="1")
    e.add_argument("--out", type=Path, required=True)
    v = sub.add_parser("evaluate")
    v.set_defaults(fn=run_evaluate)
    v.add_argument("--rows", type=Path, required=True)
    v.add_argument("--config", type=Path, required=True)
    v.add_argument("--out", type=Path, required=True)
    v.add_argument("--dataset-ref", default=None, help="default: the rows file sha256")
    v.add_argument("--commit", default="unpinned")
    v.add_argument("--resamples", type=_positive, default=10000)
    v.add_argument("--floor-resamples", type=_positive, default=300)
    v.add_argument("--seed", type=int, default=132)
    v.add_argument("--debug", action="store_true", help="allow unpinned provenance")
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
