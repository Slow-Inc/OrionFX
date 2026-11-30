"""Deterministic, leak-free dataset export for training M04 (#110, #128; PRD #107, #120;
LRN-04, LRN-06, VAL-02; AT-15). Nothing here trains.

`export_dataset` turns the recorded bars of one or more candle dataset versions into
sorted JSONL, one row per bar, and registers it as an M07 `DatasetManifest` (window, fold
plan, data sources, SHA-256 of the exact bytes). Each row is point in time:
- features: the bar's recorded snapshot (as of the bar's close);
- labels: the bar's outcome per horizon, only if known by `window_end` (else null);
- news: the newest news assessment already available at the bar's close (`as_of`), and
  only if still live then; an expired newest one gives no news, never an older one (the
  same refusal-first rule as `journal_evidence`). Joining at the close, not at when the
  snapshot was taken, keeps news that arrived after the close (e.g. over a weekend) out
  of a row whose label is measured from that close.
- `labelled`: true only if every horizon has a raw `move` label (a trainer must not read
  a missing label as zero). `barrier_labelled` is the same for `barrier_labels`: a
  three-class trainer filters on it, never on `labelled`.
- `barrier_labels`: the bar's triple-barrier label per horizon (#129; `label_version`,
  UP/DOWN/FLAT, its bid move, the timeframe it was read on and `ends_at`), measured from
  bars known by `window_end` on the version's session schedule, else null. A row with an
  AMBIGUOUS (dual-touch) label is left out; the manifest's `label_stats` count them per
  era (each split, and "all"). The raw `move` labels are unchanged beside them.
- `data_source`: the feed the bar came from (`SourceRegistry`). A dataset version with
  no registered source is refused (`UnknownSource`, fail-closed). `import_history`
  registers its versions. A version recorded otherwise must be bound with
  `SourceRegistry.register` before it can be exported. That covers versions recorded
  before #128 and the live recorder's versions, which are not registered yet (#17).
Only one feature schema is exported. With `transforms`, `features` are the M04 transforms
of the recorded snapshot (`transform_from_store`, the function the live recorder feeds a
transform model with), under TRANSFORM_SCHEMA; with `cross_versions` (#217) the six
cross-market features are added and the schema is CROSS_SCHEMA (`m04.transforms.v2`).

Each version is read on its source's session schedule (`SourceRegistry.resolve_schedule`,
the one the recorder uses); the manifest records each schedule as `session:<id>`.

Folds come from X02 `walk_forward` over [window_start, window_end). The last `holdout` is
sealed, and each fold trains, waits an embargo, then tests. A row belongs to a window (a
fold's train or test, or the holdout) only if `start <= as_of`, its labels end by the
window's end, and its snapshot was available by then (`available_at <= end`). A label
ends at `as_of + longest` for the raw moves and at its `ends_at` for a barrier label
(the close of its last slot, which a scheduled closure pushes later): the purge by label
end. Each row is written once, with the folds it trains and tests in. Development rows in
no fold (embargo gaps, purged edges) are left out. The PR #147 review constraints hold:
- (a) every fold, train and test, is purged by label end, and the embargo must also be
  at least the longest horizon;
- (b) raw labels are wall-clock horizons, so `as_of + longest` is the end bar's close.
  A session-aware barrier label, which counts bars across a break, is purged on its
  real end (`ends_at`) instead;
- (c) no fold trains on or after its test (the manifest refuses such a plan);
- (d) holdout rows are purged too, and the embargo separates the last test window from
  the holdout.
One fold plan on one time axis serves every data source, so each test (validation)
window comes after the training data of every source.

The manifest is validated and registered before any byte is written, and the file is
written to a temporary name and moved into place, so a refused export never overwrites a
registered file. The database is append-only, so re-exporting an old window can differ
if rows were added since; the content hash detects that and `DatasetStore` refuses to
reuse a (dataset_id, version) for different content.
"""

import bisect
import hashlib
import json
import os
import sqlite3
from collections.abc import Collection, Iterable, Mapping
from dataclasses import asdict
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.core.bet import TARGET_ATR
from app.core.contracts import FeatureSnapshot, NewsAssessment
from app.core.enums import Timeframe
from app.core.time import live
from app.learning.bars import BarLog, BarOutcome, Horizon, Provenance, SnapshotRow
from app.learning.labels import (
    LabelStats,
    TripleBarrierLabel,
    barrier_label_version,
    label_at,
)
from app.learning.lifecycle import (
    RATE_Q,
    DatasetManifest,
    DatasetStore,
    FoldWindow,
    LabelEraStats,
    Split,
)
from app.market_data.features import ATR_M15, FEATURE_SCHEMA
from app.market_data.session import SessionSchedule
from app.market_data.sources import (
    DATA_ONLY_SOURCES,
    SOURCE_SYMBOLS,
    HoldoutToken,
    SourceRegistry,
    require_unsealed,
)
from app.market_data.store import CandleStore
from app.prediction.cross_market import (
    CROSS_FEATURE_SET,
    CROSS_SCHEMA,
    CROSS_SYMBOLS,
    cross_snapshot,
)
from app.prediction.transforms import TRANSFORM_SCHEMA, transform_from_store
from app.storage.journal import Journal, payload_as
from app.validation.splits import WalkForward, walk_forward

__all__ = ["export_dataset", "horizon_key"]


def horizon_key(h: Horizon) -> str:
    return f"{h.timeframe.value}x{h.bars}"


def _num(v: object) -> str | None:
    return None if v is None else str(v)


class _News:
    """Point-in-time lookup over every journaled news assessment."""

    def __init__(self, conn: sqlite3.Connection, *, before: datetime) -> None:
        items = [payload_as(e, NewsAssessment)
                 for e in Journal(conn).recent(["news.assessment"], limit=-1)]  # fmt: skip
        self._items = sorted((a for a in items if a.available_at < before),
                             key=lambda a: (a.available_at, a.assessment_id))  # fmt: skip
        self._times = [a.available_at for a in self._items]

    def at(self, t: datetime) -> NewsAssessment | None:
        i = bisect.bisect_right(self._times, t)
        if i == 0:
            return None
        newest = self._items[i - 1]
        return newest if live(newest.available_at, newest.valid_until, t) else None


def _barrier(lab: TripleBarrierLabel | None) -> dict[str, object] | None:
    if lab is None:
        return None
    return {
        "label_version": lab.label_version,
        "outcome": lab.outcome.value,
        "distance": _num(lab.distance),
        "move": _num(lab.move),
        "timeframe": lab.timeframe.value,
        "available_at": lab.available_at.isoformat(),
        "ends_at": lab.ends_at.isoformat(),
    }


def _era(era: str, labels: list[TripleBarrierLabel | None]) -> LabelEraStats:
    s = LabelStats.of(labels)

    def q(x: Decimal | None) -> Decimal | None:
        return None if x is None else x.quantize(RATE_Q)

    return LabelEraStats(era=era, rows=s.rows, missing=s.missing,
                         dual_touch_count=s.ambiguous, dual_touch_rate=q(s.dual_touch_rate),
                         flat_share=q(s.flat_share))  # fmt: skip


def _row(
    snap: SnapshotRow,
    split: str,
    labels: dict[str, BarOutcome | None],
    barriers: dict[str, TripleBarrierLabel | None],
    news: NewsAssessment | None,
    features: FeatureSnapshot,
) -> dict[str, object]:
    s = snap.snapshot
    return {
        "split": split,
        "symbol": s.symbol,
        "timeframe": snap.timeframe.value,
        "as_of": s.as_of.isoformat(),
        "available_at": s.available_at.isoformat(),
        "provenance": snap.provenance.value,
        "mode": None if snap.mode is None else snap.mode.value,
        "dataset_version": snap.dataset_version,
        "feature_schema": features.feature_schema,
        "quality": features.quality.value,
        "features": {k: _num(v) for k, v in sorted(features.values.items())},
        "labelled": all(o is not None for o in labels.values()),
        "labels": {
            k: None
            if o is None
            else {
                "move": _num(o.move),
                "spread": _num(o.spread),
                "available_at": o.available_at.isoformat(),
            }
            for k, o in sorted(labels.items())
        },
        "barrier_labels": {k: _barrier(b) for k, b in sorted(barriers.items())},
        "barrier_labelled": all(b is not None for b in barriers.values()),
        "news": None
        if news is None
        else {
            "assessment_id": news.assessment_id,
            "direction": news.direction.value,
            "impact": _num(news.impact),
            "score": _num(news.score.value),
            "available_at": news.available_at.isoformat(),
        },
    }


def export_dataset(
    conn: sqlite3.Connection,
    *,
    symbol: str,
    timeframe: Timeframe,
    horizons: Iterable[Horizon],
    dataset_versions: Collection[str],
    window_start: datetime,
    window_end: datetime,
    train: timedelta,
    test: timedelta,
    embargo: timedelta,
    holdout: timedelta,
    dataset_id: str,
    version: str,
    out: Path,
    provenance: set[Provenance] | None = None,
    feature_schema: str = FEATURE_SCHEMA,
    transforms: bool = False,
    session: SessionSchedule | None,
    opening: HoldoutToken | None = None,
    barrier_k: Decimal = TARGET_ATR,
    cross_versions: Mapping[str, str] | None = None,
) -> DatasetManifest:
    """Write the dataset to `out`, register its manifest, and return it. `session` (no
    default, so a caller always states it): the schedule the caller expects the barrier
    labels and transforms to be read on. Each version is read on its registered source's
    schedule (as the recorder is); a different `session` is refused, and None accepts the
    source's.

    `cross_versions` (#217; PRD #214): cross symbol -> its candle dataset version. With it,
    each row's features are the transforms plus the cross features (`cross_snapshot`, schema
    CROSS_SCHEMA), read at the snapshot's `available_at` on the schedule each cross
    version's source is bound to. Every cross symbol must be given, each bound to a
    data-only source of that symbol, and sealed like the gold versions."""
    label_version = barrier_label_version(barrier_k)
    hs = sorted(horizons, key=horizon_key)
    longest = max(h.length for h in hs)
    if embargo < longest:
        raise ValueError(f"embargo {embargo} is shorter than the longest horizon {longest}")
    if holdout <= timedelta(0):
        raise ValueError("a dataset needs a sealed holdout")
    registry = SourceRegistry(conn)
    sources = {v: registry.require(v)[0] for v in sorted(dataset_versions)}
    for source in sorted(set(sources.values())):
        require_unsealed(source, window_end, start=window_start, opening=opening)
    schedules = {v: registry.resolve_schedule(v, session) for v in sources}
    cross = _cross_sources(registry, cross_versions, transforms)
    if set(cross) & set(sources):
        raise ValueError(f"a version is both gold and cross: {sorted(set(cross) & set(sources))}")
    for source in sorted(set(cross.values())):
        require_unsealed(source, window_end, start=window_start, opening=opening)
    cross_stores, cross_schedules = {}, {}
    for sym, v in (cross_versions or {}).items():
        cross_stores[sym] = CandleStore(conn, dataset_version=v)
        cross_schedules[sym] = registry.resolve_schedule(v, None)
    stores = {v: CandleStore(conn, dataset_version=v) for v in sources}
    plan = walk_forward(window_start, window_end, train=train, test=test, embargo=embargo,
                        holdout=holdout)  # fmt: skip
    log = BarLog(conn)
    outcomes = {
        horizon_key(h): {(o.as_of, o.dataset_version): o
                         for o in log.outcomes(symbol, h, start=window_start, end=window_end)}
        for h in hs
    }  # fmt: skip
    news = _News(conn, before=window_end)
    lines: list[str] = []
    kept: dict[str, list[TripleBarrierLabel | None]] = {"development": [], "holdout": []}
    for snap in log.snapshots(symbol, timeframe, start=window_start, end=window_end):
        s = snap.snapshot
        if snap.dataset_version not in sources or s.feature_schema != feature_schema:
            continue
        if provenance is not None and snap.provenance not in provenance:
            continue
        atr = s.values.get(ATR_M15)
        barriers = {horizon_key(h): label_at(stores[snap.dataset_version], symbol, s.as_of,
                                             atr, h, now=window_end,
                                             session=schedules[snap.dataset_version],
                                             k=barrier_k)
                    for h in hs}  # fmt: skip
        ends = [b.ends_at for b in barriers.values() if b is not None]
        member = _membership(s, plan, longest, ends)
        if member is None:
            continue  # purged, in an embargo gap, or outside every window
        split, folds = member
        kept[split].extend(barriers.values())
        if any(b is not None and not b.labelled for b in barriers.values()):
            continue  # a dual touch: no class label
        labels = {}
        for key, by_bar in outcomes.items():
            o = by_bar.get((s.as_of, snap.dataset_version))
            labels[key] = o if o is not None and o.available_at <= window_end else None
        features = (transform_from_store(stores[snap.dataset_version], s,
                                         session=schedules[snap.dataset_version])
                    if transforms else s)  # fmt: skip
        if cross:
            features = cross_snapshot(features, cross_stores, cross_schedules)
        row = _row(snap, split, labels, barriers, news.at(s.as_of), features)
        row["folds"] = folds
        row["data_source"] = sources[snap.dataset_version]
        lines.append(json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    data = "".join(line + "\n" for line in lines).encode("utf-8")
    tag = "all" if provenance is None else "+".join(sorted(p.value for p in provenance))
    manifest = DatasetManifest(
        dataset_id=dataset_id, version=version,
        source_refs=[*(f"learning_snapshots:{symbol}:{timeframe.value}:{v}:{feature_schema}:{tag}"
                       for v in sources),
                     *(f"learning_outcomes:{horizon_key(h)}" for h in hs),
                     f"labels:{label_version}",
                     *(f"session:{sid}" for sid in sorted({_schedule_id(x)
                                                          for x in [*schedules.values(),
                                                                    *cross_schedules.values()]})),
                     *([f"transforms:{CROSS_SCHEMA if cross else TRANSFORM_SCHEMA}"]
                       if transforms else []),
                     *([f"cross:{CROSS_FEATURE_SET}"] if cross else []),
                     *(f"cross:{s}:{v}" for s, v in sorted((cross_versions or {}).items())),
                     "journal:news.assessment"],
        window_start=window_start, window_end=window_end,
        splits=[Split(name="development", start=window_start, end=plan.holdout.start),
                Split(name="holdout", start=plan.holdout.start, end=plan.holdout.end)],
        folds=[FoldWindow(**asdict(f)) for f in plan.folds],
        embargo=embargo, data_sources={**sources, **cross},  # disjoint: checked above
        content_hash=f"sha256:{hashlib.sha256(data).hexdigest()}",
        label_stats=[_era("all", [lab for labs in kept.values() for lab in labs]),
                     *(_era(name, labs) for name, labs in kept.items())],
    )  # fmt: skip
    DatasetStore(conn).save(manifest)  # validated and registered before any write
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, out)
    return manifest


def _cross_sources(registry: SourceRegistry, cross_versions: Mapping[str, str] | None,
                   transforms: bool) -> dict[str, str]:  # fmt: skip
    """Each cross version's data source, or refused: every cross symbol is given, each
    version is bound to a data-only source of its symbol, and transforms are on."""
    if not cross_versions:
        return {}
    if not transforms:
        raise ValueError("cross features extend the transforms: pass transforms=True")
    if set(cross_versions) != set(CROSS_SYMBOLS):
        raise ValueError(f"every cross symbol needs a version: {sorted(CROSS_SYMBOLS)}, "
                         f"given {sorted(cross_versions)}")  # fmt: skip
    out = {}
    for symbol, version in sorted(cross_versions.items()):
        source = registry.require(version)[0]
        if source not in DATA_ONLY_SOURCES:
            raise ValueError(f"{symbol} version {version} is bound to {source}, not a "
                             "data-only source")  # fmt: skip
        if SOURCE_SYMBOLS.get(source) != symbol:
            raise ValueError(f"{symbol} version {version} is bound to {source}, a "
                             f"{SOURCE_SYMBOLS.get(source)} source")  # fmt: skip
        out[version] = source
    return out


def _schedule_id(schedule: SessionSchedule | None) -> str:
    return "24x7" if schedule is None else schedule.schedule_id


def _membership(
    s: FeatureSnapshot, plan: WalkForward, longest: timedelta, ends: Collection[datetime]
) -> tuple[str, dict[str, list[int]]] | None:
    """The row's split and the folds it trains and tests in (none for a holdout row), or
    None if it belongs to no window. A row is inside [start, end) only if its longest label ends and
    its snapshot was available by `end`: the purge by label end, per window."""

    # what must be known by a window's end: every label's end and the snapshot
    need = max(s.as_of + longest, s.available_at, *ends)

    def inside(start: datetime, end: datetime) -> bool:
        return start <= s.as_of and need <= end

    if inside(plan.holdout.start, plan.holdout.end):
        return "holdout", {"train": [], "test": []}
    folds = {
        "train": [k for k, f in enumerate(plan.folds) if inside(f.train_start, f.train_end)],
        "test": [k for k, f in enumerate(plan.folds) if inside(f.test_start, f.test_end)],
    }
    return ("development", folds) if folds["train"] or folds["test"] else None
