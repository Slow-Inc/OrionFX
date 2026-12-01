"""Cross-market data-only features for M04 (#216; PRD #214 and its amendment 1; arm #141).

Silver (XAGUSD) and a USD proxy (EURUSD) are read as **features only**: they are never
traded (the Risk Veto refuses any symbol but the configured one) and a model reading them
cannot be a candidate before they have a live source (#17). Six pre-declared features,
`X.<SYMBOL>.<TF>.<name>`: per symbol `M15.log_return`, `H1.log_return` and
`H1.log_return_12` (the label's horizon). No more without a new declaration on #132.

The join, at `t` (the gold snapshot's `available_at`):
- a cross bar is read only if `available_at <= t`;
- if the symbol's latest readable M15 bar closed more than MAX_STALE before `t`, or it has
  none, every feature of that symbol is None;
- the latest readable bar of a timeframe is used only if no later bar of that timeframe
  should have closed by `t` on the **cross symbol's own schedule**; else that timeframe's
  features are None;
- a return runs over the cross symbol's own schedule slots: one slot for `log_return`,
  RETURN_SLOTS for `log_return_12`, and is None unless those slots are all present.
EURUSD has no daily break, so its 12 slots are 12 hours; silver shares gold's break.

`cross_features` is pure; `cross_from_store` is the one reader that export and live are to
call, so offline and online cannot drift. `export_dataset(cross_versions=...)` calls
`cross_snapshot` (#217); live does not yet (no live source before #17).
Values are quantised like the transforms, so exported bytes are deterministic.
"""

import itertools
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal

from app.core.contracts import CandleClosed, FeatureSnapshot
from app.core.enums import Timeframe
from app.core.time import TIMEFRAME_DURATION
from app.market_data.session import SessionSchedule, next_slot
from app.market_data.store import CandleStore
from app.prediction.transforms import TRANSFORM_SCHEMA, Q

__all__ = [
    "CROSS_FEATURE_SET",
    "CROSS_SCHEMA",
    "CROSS_SYMBOLS",
    "MAX_STALE",
    "RETURN_SLOTS",
    "cross_features",
    "cross_from_store",
    "cross_keys",
    "cross_snapshot",
    "cross_symbol",
    "is_cross_key",
    "missing_cross_keys",
    "missing_cross_symbols",
]

CROSS_SYMBOLS = ("XAGUSD", "EURUSD")
CROSS_FEATURE_SET = "m04.cross.v1"
"""The identity of the six features and their join rule: a change to either is a new set."""
CROSS_SCHEMA = "m04.transforms.v2"
"""A snapshot's schema when it holds the v1 transforms plus CROSS_FEATURE_SET (PRD #214)."""
MAX_STALE = timedelta(minutes=30)
"""[PROPOSED] Two M15 slots: a symbol whose newest M15 bar is older has stopped quoting
(closed, or a feed gap), so its features would describe an earlier market (PRD #214)."""
RETURN_SLOTS = 12
_FEATURES = ((Timeframe.M15, "log_return", 1), (Timeframe.H1, "log_return", 1),
             (Timeframe.H1, "log_return_12", RETURN_SLOTS))  # fmt: skip
_DEPTH = {Timeframe.M15: 2, Timeframe.H1: RETURN_SLOTS + 1}
"""Bars per timeframe the features need: the latest and as many slots back as the longest."""

Values = dict[str, Decimal | None]
PerSymbol = dict[tuple[Timeframe, str], Decimal | None]


def cross_keys() -> list[str]:
    return [f"X.{s}.{tf}.{name}" for s in CROSS_SYMBOLS for tf, name, _ in _FEATURES]


def is_cross_key(name: str) -> bool:
    """Whether a feature name is in the cross-market namespace (`X.*`): one rule for the
    trainer's schema and the tools."""
    return name.startswith("X.")


def missing_cross_keys(features: Mapping[str, object]) -> list[str]:
    """The cross features absent or None in `features`, in `cross_keys()` order."""
    return [k for k in cross_keys() if features.get(k) is None]


def cross_symbol(key: str) -> str:
    """The symbol a cross key belongs to (`X.<SYMBOL>.<TF>.<name>`)."""
    return key.split(".")[1]


def missing_cross_symbols(features: Mapping[str, object]) -> set[str]:
    """The cross symbols with any of their features absent or None in `features`."""
    return {cross_symbol(k) for k in missing_cross_keys(features)}


def _slots_back(bars: Sequence[CandleClosed], slots: int, schedule: SessionSchedule | None,
                size: timedelta) -> CandleClosed | None:  # fmt: skip
    """The bar `slots` schedule slots before the last one, if every slot between is held."""
    if len(bars) <= slots:
        return None
    window = bars[-slots - 1 :]
    for a, b in itertools.pairwise(window):
        if next_slot(schedule, a.open_time, size) != b.open_time:
            return None
    return window[0]


def _symbol(t: datetime, by_tf: Mapping[Timeframe, Sequence[CandleClosed]],
            schedule: SessionSchedule | None) -> PerSymbol:  # fmt: skip
    known = {tf: sorted((b for b in by_tf.get(tf, ()) if b.available_at <= t),
                        key=lambda b: b.open_time) for tf in _DEPTH}  # fmt: skip
    m15 = known[Timeframe.M15]
    if not m15 or t - m15[-1].close_time > MAX_STALE:
        return {(tf, name): None for tf, name, _ in _FEATURES}
    out: PerSymbol = {}
    for tf, name, slots in _FEATURES:
        bars, size = known[tf], TIMEFRAME_DURATION[tf]
        current = bool(bars) and next_slot(schedule, bars[-1].open_time, size) + size > t
        base = _slots_back(bars, slots, schedule, size) if current else None
        out[tf, name] = None if base is None else (bars[-1].close / base.close).ln().quantize(Q)
    return out


def cross_features(
    t: datetime,
    bars: Mapping[str, Mapping[Timeframe, Sequence[CandleClosed]]],
    schedules: Mapping[str, SessionSchedule | None],
) -> Values:
    """The six cross features at `t` from each cross symbol's bars (point in time)."""
    values: Values = {}
    for s in CROSS_SYMBOLS:
        got = _symbol(t, bars.get(s, {}), schedules.get(s))
        values.update({f"X.{s}.{tf}.{name}": got[tf, name] for tf, name, _ in _FEATURES})
    return values


def cross_from_store(
    t: datetime,
    stores: Mapping[str, CandleStore],
    schedules: Mapping[str, SessionSchedule | None],
) -> Values:
    """`cross_features` over the bars each cross symbol's store held at `t` (its own
    dataset version); a symbol with no store gives None features."""
    bars = {s: {tf: store.newest_by_open(s, tf, as_of=t, limit=n) for tf, n in _DEPTH.items()}
            for s, store in stores.items()}  # fmt: skip
    return cross_features(t, bars, schedules)


def cross_snapshot(
    transformed: FeatureSnapshot,
    stores: Mapping[str, CandleStore],
    schedules: Mapping[str, SessionSchedule | None],
) -> FeatureSnapshot:
    """A TRANSFORM_SCHEMA snapshot with the cross features added, read at its
    `available_at`: schema CROSS_SCHEMA. Its own values are kept as they are."""
    if transformed.feature_schema != TRANSFORM_SCHEMA:
        raise ValueError(f"cross features extend {TRANSFORM_SCHEMA}, not "
                         f"{transformed.feature_schema}")  # fmt: skip
    cross = cross_from_store(transformed.available_at, stores, schedules)
    return transformed.model_copy(update={"feature_schema": CROSS_SCHEMA,
                                          "values": {**transformed.values, **cross}})  # fmt: skip
