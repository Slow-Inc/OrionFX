"""Synthetic cross-market bars for the #216 tests: every slot of each symbol's own
schedule, with a deterministic price walk."""

import math
from datetime import datetime, timedelta
from decimal import Decimal

from app.core.contracts import CandleClosed
from app.core.enums import Timeframe
from app.core.time import TIMEFRAME_DURATION
from app.market_data.session import FX_NY_1700, XAUUSD_NY_1700, SessionSchedule
from app.prediction.cross_market import CROSS_SYMBOLS

D = Decimal
M15, H1 = Timeframe.M15, Timeframe.H1
SIZE = {tf: TIMEFRAME_DURATION[tf] for tf in (M15, H1)}
SCHEDULES: dict[str, SessionSchedule] = {"XAGUSD": XAUUSD_NY_1700, "EURUSD": FX_NY_1700}
BASE = {"XAGUSD": 20.0, "EURUSD": 1.1}


def series(symbol: str, tf: Timeframe, start: datetime, end: datetime) -> list[CandleClosed]:
    """Every slot of `symbol`'s schedule from `start` whose bar closes by `end`, with a
    deterministic price walk (each close distinct)."""
    out, t, i = [], start, 0
    schedule, size = SCHEDULES[symbol], SIZE[tf]
    if not schedule.expects(t, size):
        t = schedule.next_open_slot(t, size)
    while t + size <= end:
        c = D(f"{BASE[symbol] * (1 + 0.01 * math.sin(i / 3) + 0.0001 * i):.6f}")
        out.append(CandleClosed(symbol=symbol, timeframe=tf, open_time=t, close_time=t + size,
                                open=c, high=c, low=c, close=c, volume=None,
                                available_at=t + size))  # fmt: skip
        t, i = schedule.next_open_slot(t, size), i + 1
    return out


def cross_bars(t: datetime, start: datetime | None = None
          ) -> dict[str, dict[Timeframe, list[CandleClosed]]]:  # fmt: skip
    s = start or (t - timedelta(days=3)).replace(hour=0, minute=0)  # slot-aligned
    return {sym: {tf: series(sym, tf, s, t) for tf in (M15, H1)} for sym in CROSS_SYMBOLS}
