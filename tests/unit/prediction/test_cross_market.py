"""Cross-market data-only features (#216; PRD #214 amendment 1). Point in time: a cross bar
is read only if available by `t`, a symbol whose latest M15 bar is over 30 minutes old
gives no features, a timeframe whose next bar should already have closed gives none, and
returns run over the cross symbol's own schedule slots."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from tests.support.cross_market import SCHEDULES, cross_bars

from app.core.contracts import FeatureSnapshot
from app.core.enums import Timeframe
from app.prediction.cross_market import (
    CROSS_FEATURE_SET,
    CROSS_SCHEMA,
    CROSS_SYMBOLS,
    MAX_STALE,
    RETURN_SLOTS,
    cross_features,
    cross_keys,
    cross_snapshot,
    missing_cross_keys,
    missing_cross_symbols,
)

D = Decimal
M15, H1 = Timeframe.M15, Timeframe.H1


def _ln(a: Decimal, b: Decimal) -> Decimal:
    return (a / b).ln()


WED = datetime(2026, 1, 7, 15, 0, tzinfo=UTC)  # Wednesday, both markets open (winter)


def test_the_six_pre_declared_keys() -> None:
    assert CROSS_SYMBOLS == ("XAGUSD", "EURUSD")
    assert timedelta(minutes=30) == MAX_STALE and RETURN_SLOTS == 12
    names = ("M15.log_return", "H1.log_return", "H1.log_return_12")
    assert cross_keys() == [f"X.{s}.{k}" for s in ("XAGUSD", "EURUSD") for k in names]


@pytest.mark.parametrize("minute", [0, 15, 30, 45])
def test_every_m15_decision_minute_gets_every_feature_from_bars_closed_by_t(minute: int) -> None:
    t = WED + timedelta(minutes=minute)
    bars = cross_bars(t)
    out = cross_features(t, bars, SCHEDULES)
    assert list(out) == cross_keys()
    for sym in CROSS_SYMBOLS:
        m15, h1 = bars[sym][M15], bars[sym][H1]
        assert m15[-1].close_time == t and h1[-1].close_time == WED  # the latest closed H1
        assert out[f"X.{sym}.M15.log_return"] == _ln(m15[-1].close, m15[-2].close).quantize(
            D("1e-12")
        )
        assert out[f"X.{sym}.H1.log_return"] == _ln(h1[-1].close, h1[-2].close).quantize(D("1e-12"))
        assert out[f"X.{sym}.H1.log_return_12"] == _ln(h1[-1].close, h1[-13].close).quantize(
            D("1e-12")
        )


def test_a_bar_not_yet_available_at_t_is_not_read() -> None:
    """A bar whose close_time is t but which arrives a second later is the future."""
    t = WED + timedelta(minutes=30)
    bars = cross_bars(t)
    late = bars["EURUSD"][M15][-1]
    bars["EURUSD"][M15][-1] = late.model_copy(update={"available_at": t + timedelta(seconds=1)})
    out = cross_features(t, bars, SCHEDULES)
    m15 = bars["EURUSD"][M15]
    # The latest readable M15 bar closed 15 minutes before t: its successor should have
    # closed by t, so the M15 return is not current and is None (never the stale one).
    assert out["X.EURUSD.M15.log_return"] is None
    assert m15[-2].close_time == t - timedelta(minutes=15)
    assert out["X.EURUSD.H1.log_return"] is not None  # H1 unaffected
    assert out["X.XAGUSD.M15.log_return"] is not None


def test_a_symbol_whose_latest_m15_bar_is_over_30_minutes_old_gives_nothing() -> None:
    t = WED + timedelta(minutes=45)
    bars = cross_bars(t)
    bars["EURUSD"] = {tf: [b for b in s if b.close_time <= t - timedelta(minutes=31)]
                      for tf, s in bars["EURUSD"].items()}  # fmt: skip
    out = cross_features(t, bars, SCHEDULES)
    assert all(out[k] is None for k in cross_keys() if k.startswith("X.EURUSD."))
    assert all(out[k] is not None for k in cross_keys() if k.startswith("X.XAGUSD."))


def test_a_missing_h1_bar_that_should_have_closed_by_t_makes_h1_features_none() -> None:
    t = WED + timedelta(minutes=15)
    bars = cross_bars(t)
    bars["XAGUSD"][H1] = bars["XAGUSD"][H1][:-1]  # the 14:00-15:00 bar never arrived
    out = cross_features(t, bars, SCHEDULES)
    assert out["X.XAGUSD.H1.log_return"] is None and out["X.XAGUSD.H1.log_return_12"] is None
    assert out["X.XAGUSD.M15.log_return"] is not None


def test_a_gap_before_the_latest_bar_makes_its_return_none() -> None:
    t = WED
    bars = cross_bars(t)
    del bars["XAGUSD"][M15][-2]  # the previous slot is missing: no one-bar return
    out = cross_features(t, bars, SCHEDULES)
    assert out["X.XAGUSD.M15.log_return"] is None
    assert out["X.XAGUSD.H1.log_return"] is not None


def test_a_symbol_with_no_bars_gives_none() -> None:
    bars = cross_bars(WED)
    del bars["EURUSD"]
    out = cross_features(WED, bars, SCHEDULES)
    assert all(out[k] is None for k in cross_keys() if k.startswith("X.EURUSD."))


def test_returns_over_12_slots_follow_each_symbols_own_schedule() -> None:
    """At 00:15 UTC (19:15 New York, winter) silver's first H1 bar after its daily break
    (22:00-23:00 UTC) has closed and EURUSD has had no break: silver's 12 slots skip the
    break hour, so its oldest bar is 13 wall hours earlier; EURUSD's is 12."""
    t = datetime(2026, 1, 8, 0, 15, tzinfo=UTC)
    bars = cross_bars(t)
    out = cross_features(t, bars, SCHEDULES)
    xag, eur = bars["XAGUSD"][H1], bars["EURUSD"][H1]
    xag_last = xag[-1]
    assert xag_last.close_time == datetime(2026, 1, 8, 0, tzinfo=UTC)
    assert xag_last.open_time - xag[-13].open_time == timedelta(hours=13)
    assert eur[-1].open_time - eur[-13].open_time == timedelta(hours=12)
    assert out["X.XAGUSD.H1.log_return_12"] == _ln(xag[-1].close, xag[-13].close).quantize(
        D("1e-12")
    )
    assert out["X.EURUSD.H1.log_return_12"] == _ln(eur[-1].close, eur[-13].close).quantize(
        D("1e-12")
    )


def test_across_the_weekend_returns_reach_back_to_friday_and_a_short_history_is_none() -> None:
    """Gold reopens Sunday 18:00 New York (23:00 UTC in winter); EURUSD has traded since
    17:00. At 00:00 UTC Monday EURUSD's 12 slots reach back into Friday; with history
    starting at the Sunday reopen there are too few, so the 12-slot return is None."""
    t = datetime(2026, 1, 12, 0, 0, tzinfo=UTC)  # Monday 00:00 UTC = Sunday 19:00 New York
    bars = cross_bars(t)
    out = cross_features(t, bars, SCHEDULES)
    eur = bars["EURUSD"][H1]
    assert eur[-13].open_time.weekday() == 4  # Friday
    assert out["X.EURUSD.H1.log_return_12"] == _ln(eur[-1].close, eur[-13].close).quantize(
        D("1e-12")
    )
    short = cross_bars(t, start=datetime(2026, 1, 11, 22, tzinfo=UTC))  # from the EURUSD reopen
    assert cross_features(t, short, SCHEDULES)["X.EURUSD.H1.log_return_12"] is None
    assert cross_features(t, short, SCHEDULES)["X.EURUSD.H1.log_return"] is not None


def test_the_last_bars_before_the_friday_close_are_read() -> None:
    t = datetime(2026, 1, 9, 21, 45, tzinfo=UTC)  # Friday 16:45 New York, 15 min to close
    out = cross_features(t, cross_bars(t), SCHEDULES)
    assert all(out[k] is not None for k in cross_keys())


def test_the_schema_and_feature_set_ids_are_pinned() -> None:
    assert (CROSS_SCHEMA, CROSS_FEATURE_SET) == ("m04.transforms.v2", "m04.cross.v1")


def test_cross_snapshot_refuses_anything_but_a_v1_transforms_snapshot() -> None:
    snap = FeatureSnapshot.model_construct(feature_schema="m02.features.v1")
    with pytest.raises(ValueError, match=r"m04.transforms.v1"):
        cross_snapshot(snap, {}, SCHEDULES)


# --- boundaries (#225) ------------------------------------------------------------------------


def test_staleness_is_inclusive_at_exactly_30_minutes() -> None:
    t = WED + timedelta(minutes=45)
    for gap, present in ((30, True), (31, False)):
        bars = cross_bars(t)
        bars["EURUSD"] = {tf: [b for b in s if b.close_time <= t - timedelta(minutes=gap)]
                          for tf, s in bars["EURUSD"].items()}  # fmt: skip
        last = bars["EURUSD"][M15][-1].close_time
        out = cross_features(t, bars, SCHEDULES)
        assert (t - last <= MAX_STALE) is present
        assert any(out[k] is not None for k in cross_keys() if "EURUSD" in k) is present


def test_exactly_twelve_h1_bars_are_one_short_of_a_twelve_slot_return() -> None:
    bars = cross_bars(WED)
    bars["EURUSD"][H1] = bars["EURUSD"][H1][-12:]
    out = cross_features(WED, bars, SCHEDULES)
    assert out["X.EURUSD.H1.log_return_12"] is None and out["X.EURUSD.H1.log_return"] is not None
    bars["EURUSD"][H1] = cross_bars(WED)["EURUSD"][H1][-13:]
    assert cross_features(WED, bars, SCHEDULES)["X.EURUSD.H1.log_return_12"] is not None


def test_a_symbol_with_no_schedule_is_read_as_24_7() -> None:
    """`None` is a 24/7 market (`next_slot`): EURUSD's midweek bars are contiguous on both
    readings, so its features match."""
    bars = cross_bars(WED)
    assert cross_features(WED, bars, {**SCHEDULES, "EURUSD": None}) == cross_features(
        WED, bars, SCHEDULES
    )


def test_missing_cross_keys_lists_absent_and_none_keys_in_key_order() -> None:
    """#225 item 8: one predicate for the None rule; a key absent from the row counts too."""
    full = dict.fromkeys(cross_keys(), Decimal(1))
    full["X.XAGUSD.H1.log_return"] = Decimal(0)  # a flat return is present, not missing
    assert missing_cross_keys(full) == [] and missing_cross_symbols(full) == set()
    row = {**full, "X.EURUSD.H1.log_return": None}
    del row["X.XAGUSD.M15.log_return"]
    assert missing_cross_keys(row) == ["X.XAGUSD.M15.log_return", "X.EURUSD.H1.log_return"]
    assert missing_cross_symbols(row) == {"XAGUSD", "EURUSD"}
