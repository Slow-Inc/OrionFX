"""Records the bot's per-bar view for the training dataset (#108, PRD #107).

`MarketRecorder.tick()` catches up from the last recorded bar: for every bar of the
recording timeframe available by now, it builds the feature snapshot from exactly the
bars (of every configured timeframe) available at that bar's close, records it in the
M07 `BarLog`, then labels every recorded bar whose horizons have ended. The same code
back-fills historical candles: construct it with `Provenance.BACKFILL` and run `tick()`.

Given loaded M04 predictors, it also records what each one said about every newly
recorded bar, made at that bar's close (#109). A refused prediction (e.g. not enough
history for the model's features) is skipped. A model added later predicts only the
bars recorded after it was added. A model that fails is logged and skipped for that bar;
the snapshot and the other models are still recorded. Each prediction carries the bar's
provenance: a BACKFILL prediction may be in-sample for a model trained on those candles
(a card's training cutoff, since #127, refuses those bars). These are learning rows: never
journaled as `prediction.generated`, never trading evidence. Only approved
(`LoadedPredictor`) models are accepted: an evaluation-loaded model is refused at
construction, whatever the provenance.

Features are built on the market's session schedule. For a candle dataset version bound
to a data source (#128), that is the source's schedule, so an imported history and the
live feed are each read on their own schedule.

A bar is tagged LIVE only when it is recorded within `LIVE_WITHIN` of becoming
available (the bot saw it as it happened); bars caught up after downtime, and every bar
of a back-fill, are BACKFILL and carry no account mode. Each pass reads only bars that
became available after the last recorded one and commits in one transaction. A bar that
arrives late (after a later bar was recorded) gets no row of its own: it leaks nothing,
but it is lost to the dataset.

A sealed source (#128): without `opening=` the constructor refuses a clock past the
seal, so a development backfill runs with a clock before it; with `opening=` each pass is
checked from its first bar and never records the unread slice.

Run it on its own connection, off the decision tick. It never raises: a failure is
logged, reported as DEGRADED health and retried after a backoff; the next good pass
reports OK. Nothing it writes is trading evidence. Wiring it into `serve` waits on the
MT5 adapter (#17).
"""

import logging
import sqlite3
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta

from app.core.contracts import FeatureSnapshot, HealthUpdated
from app.core.enums import HealthStatus, Mode, Timeframe
from app.core.events import make_event
from app.core.ids import stable_id
from app.core.time import TIMEFRAME_DURATION, Clock, utc_now
from app.learning.bars import BarLog, Horizon, Provenance
from app.market_data.features import (
    DEFAULT_TECHNIQUES,
    FEATURE_SCHEMA,
    build_feature_snapshot,
    lookback,
)
from app.market_data.session import SessionSchedule
from app.market_data.sources import HoldoutToken, SourceRegistry, require_unsealed
from app.market_data.store import CandleStore
from app.market_data.techniques.indicators import Technique
from app.prediction.engine import LoadedPredictor, Refused, predict
from app.prediction.transforms import TRANSFORM_SCHEMA, transform_from_store
from app.storage.config_store import ConfigStore
from app.storage.db import transaction
from app.storage.journal import Journal

__all__ = ["MarketRecorder"]

COMPONENT = "M07"
SOURCE = "m07"
LOOKBACK = lookback(DEFAULT_TECHNIQUES)
"""Bars read per timeframe with the default technique library."""
RETRY_AFTER = timedelta(minutes=2)
"""A failed pass is retried after this, never on every tick [PROPOSED]."""
LIVE_WITHIN = 2
"""A bar recorded within this many bar lengths of becoming available is LIVE."""

log = logging.getLogger(__name__)


class MarketRecorder:
    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        candles: CandleStore,
        symbol: str,
        timeframe: Timeframe,
        context_timeframes: Sequence[Timeframe],
        horizons: Sequence[Horizon],
        provenance: Provenance = Provenance.LIVE,
        predictors: Sequence[LoadedPredictor] = (),
        clock: Clock = utc_now,
        account_id: str = "local-account",
        bot_id: str = "bot-1",
        session: SessionSchedule | None,
        opening: HoldoutToken | None = None,
        techniques: Sequence[Technique] = DEFAULT_TECHNIQUES,
    ) -> None:
        self.use_predictors(predictors)
        self._conn, self._candles, self._symbol = conn, candles, symbol
        self._techniques = list(techniques)
        self._lookback = lookback(self._techniques)
        # The market's trading schedule; None means 24/7. No default (#129): a version
        # bound to a data source uses that source's schedule, the one the export reads
        # it on, and a different one given is refused (#128).
        registry = SourceRegistry(conn)
        self._session = registry.resolve_schedule(candles.dataset_version, session)
        self._source = registry.source_of(candles.dataset_version)
        self._opening = opening
        if opening is None:  # refused up front, too; an opened pass is checked per pass,
            require_unsealed(self._source, clock())  # where its start is known
        self._timeframes = [timeframe, *context_timeframes]
        self._horizons = list(horizons)
        step = TIMEFRAME_DURATION[timeframe]
        for h in self._horizons:
            unit = TIMEFRAME_DURATION[h.timeframe]
            if unit < step or unit % step:
                raise ValueError(f"horizon {h.timeframe.value} does not line up with "
                                 f"{timeframe.value} bars")  # fmt: skip
        self._provenance, self._clock = provenance, clock
        self._account_id, self._bot_id = account_id, bot_id
        self._log = BarLog(conn, clock=clock)
        self._retry_at: datetime | None = None
        self._healthy: bool | None = None
        self.refused: Counter[str] = Counter()
        """Refused predictions per model ref since start: a model that never speaks is
        visible, not silently dropped."""

    def use_predictors(self, predictors: Sequence[LoadedPredictor]) -> None:
        """The models it records from the next pass on: the autonomy roster (#133) swaps in
        the champion and the shadowing candidates. Approved models only."""
        kept = list(predictors)  # checked and kept: a generator is read once
        if not all(isinstance(p, LoadedPredictor) for p in kept):
            raise Refused("the recorder takes approved models only: never an evaluation load")
        self._predictors = kept

    def tick(self) -> None:
        now = self._clock()
        if self._retry_at is not None and now < self._retry_at:
            return
        self._retry_at = None
        try:
            with transaction(self._conn):
                self._record(now)
                self._log.label_due(self._candles, symbol=self._symbol,
                                    horizons=self._horizons, now=now)  # fmt: skip
        except Exception as exc:  # report and back off; the recorder never propagates
            log.exception("M07 market recorder pass failed")
            self._retry_at = self._clock() + RETRY_AFTER
            self._report(HealthStatus.DEGRADED, f"market recorder: {type(exc).__name__}")
            return
        if self._healthy is not True:
            self._report(HealthStatus.OK, None)

    def _record(self, now: datetime) -> None:
        tf = self._timeframes[0]
        version = self._candles.dataset_version
        last = self._log.last_recorded(self._symbol, tf, FEATURE_SCHEMA, version)
        live_after = now - TIMEFRAME_DURATION[tf] * LIVE_WITHIN
        mode = self._mode()
        bars = self._candles.bars(self._symbol, tf, as_of=now,
                                  after=None if last is None else last[1])  # fmt: skip
        # A real source's window ends at the clock, and starts at this pass's first bar: a
        # backfill past its seal is refused, and an opened one never records the unread
        # slice (#128).
        if bars or self._opening is None:  # an opened pass with nothing to record reads nothing
            require_unsealed(self._source, now, start=bars[0].open_time if bars else None,
                             opening=self._opening)  # fmt: skip
        for bar in bars:
            if last is not None and bar.close_time <= last[0]:
                continue  # a late bar: its slot is already past
            known = {
                t: self._candles.bars(self._symbol, t, as_of=bar.available_at,
                                      limit=self._lookback)
                for t in self._timeframes
            }  # fmt: skip
            snapshot = build_feature_snapshot(self._symbol, known, bar.available_at,
                                              self._techniques, session=self._session)  # fmt: skip
            live = self._provenance is Provenance.LIVE and bar.available_at >= live_after
            recorded = self._log.record(
                snapshot, timeframe=tf,
                provenance=Provenance.LIVE if live else Provenance.BACKFILL,
                mode=mode if live else None, dataset_version=version,
            )  # fmt: skip
            if recorded:
                self._predict(snapshot, Provenance.LIVE if live else Provenance.BACKFILL,
                              version)  # fmt: skip

    def _predict(self, snapshot: FeatureSnapshot, provenance: Provenance, version: str) -> None:
        """Each model in its own savepoint: one failing model never stops the snapshot or
        the other models from being recorded. A model that reads the M04 transforms gets
        them from `transform_from_store`, the function the dataset export uses (#129)."""
        transformed: FeatureSnapshot | None = None
        for loaded in self._predictors:
            try:
                with transaction(self._conn):
                    inputs = snapshot
                    if loaded.card.feature_schema == TRANSFORM_SCHEMA:
                        if transformed is None:
                            transformed = transform_from_store(self._candles, snapshot,
                                                               session=self._session)  # fmt: skip
                        inputs = transformed
                    p = predict(loaded, inputs, now=snapshot.available_at)
                    self._log.record_prediction(p, inputs, provenance=provenance,
                                                dataset_version=version)  # fmt: skip
            except Refused as exc:  # this model cannot speak to this bar: nothing to record
                self.refused[loaded.card.ref] += 1
                log.debug("M07 recorder: %s refused %s: %s", loaded.card.ref, snapshot.ref, exc)
            except Exception:
                log.exception("M07 recorder: %s failed on %s", loaded.card.ref, snapshot.ref)

    def _mode(self) -> Mode | None:
        if self._provenance is not Provenance.LIVE:
            return None
        _, cfg = ConfigStore(self._conn).current()
        return Mode(cfg.trading.account_mode)

    def _report(self, status: HealthStatus, detail: str | None) -> None:
        self._healthy = status is HealthStatus.OK
        at = self._clock()
        try:
            Journal(self._conn).append(make_event(
                "health.updated", source=SOURCE,
                payload=HealthUpdated(component=COMPONENT, status=status,
                                      last_heartbeat=at, detail=detail),
                account_id=self._account_id, bot_id=self._bot_id,
                mode=self._mode() or Mode.SHADOW,
                event_id=stable_id("evt", COMPONENT, "recorder", at, status, detail),
                occurred_at=at,
            ))  # fmt: skip
        except Exception:
            log.exception("M07 market recorder could not report health")
