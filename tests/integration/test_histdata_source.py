"""HistData XAUUSD M1 ASCII (#128; owner decision 2026-11-28: the bulk M1 corpus). The
fetcher reads a page for its hidden `tk` token, then POSTs the form for a zip; the source
reads the one expected CSV member straight from the cached zip. Times are New York local
time WITH daylight saving (America/New_York) to 2018 and EST with DST on the EU dates
from 2019 (#193), whatever HistData's FAQ says: a Colab
cross-check against Dukascopy (UTC) matched at +4 h in July and +5 h in January. Every
fixture is hand-made: no network, no real data."""

import io
import runpy
import sqlite3
import zipfile
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.core.enums import Timeframe
from app.core.time import TIMEFRAME_DURATION
from app.market_data.histdata import (
    GET_URL,
    HISTDATA_SYMBOLS,
    MAX_ZIP,
    USER_AGENT,
    FetchFailed,
    HistDataFetcher,
    HistDataM1Source,
    Period,
    page_url,
    read_csv_member,
)
from app.market_data.history import import_history
from app.market_data.session import FX_NY_1700, XAUUSD_NY_1700
from app.market_data.sources import (
    DATA_ONLY_SOURCES,
    HOLDOUT,
    NO_TRADE_FILL,
    RETIRED_SOURCES,
    SEALED_FROM,
    SOURCE_SCHEDULES,
    SOURCE_SYMBOLS,
    UNREAD_SLICE,
    Sealed,
    SourceConflict,
    SourceRegistry,
)
from app.market_data.store import CandleStore

D = Decimal
LATER = datetime(2030, 1, 1, tzinfo=UTC)
SOURCE = "histdata-xauusd-eudst"
"""The #193 clock's key (`scripts/histdata_import.py` imports under it)."""
NY = ZoneInfo("America/New_York")
PAGE = '<form id="file_down"><input type="hidden" name="tk" id="tk" value="{tk}" /></form>'


def _csv(rows: Sequence[tuple[datetime, float]]) -> bytes:
    """HistData's format: `YYYYMMDD HHMMSS;open;high;low;close;volume`, on the file clock."""
    return "".join(
        f"{t:%Y%m%d %H%M%S};{p:.3f};{p + 0.3:.3f};{p - 0.2:.3f};{p + 0.1:.3f};0\r\n"
        for t, p in rows
    ).encode()


def _zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def _year_zip(year: int, rows: Sequence[tuple[datetime, float]]) -> bytes:
    return _zip({f"DAT_ASCII_XAUUSD_M1_{year}.csv": _csv(rows),
                 f"DAT_ASCII_XAUUSD_M1_{year}.txt": b"gap report"})  # fmt: skip


class FakeSite:
    """The page answers with a token; the POST answers with a zip if the form is right."""

    def __init__(self, zips: dict[str, bytes], tk: str = "abc123") -> None:
        self.zips, self.tk = zips, tk
        self.calls: list[tuple[str, str, dict[str, str], dict[str, str]]] = []

    def __call__(self, method: str, url: str, headers: dict[str, str],
                 form: dict[str, str] | None) -> tuple[int, bytes]:  # fmt: skip
        self.calls.append((method, url, headers, form or {}))
        if method == "GET":
            return 200, PAGE.format(tk=self.tk).encode()
        assert form is not None and url == GET_URL
        if form.get("tk") != self.tk or headers.get("Referer") is None:
            return 200, b"<html>bad token</html>"
        body = self.zips.get(form["datemonth"])
        return (200, body) if body is not None else (404, b"")


def _fetcher(tmp_path: Path, site: FakeSite, slept: list[float]) -> HistDataFetcher:
    return HistDataFetcher(tmp_path, transport=site, sleep=slept.append)


# --- fetcher -------------------------------------------------------------------------------


def test_page_urls_for_a_year_and_a_month_of_the_current_year() -> None:
    base = ("https://www.histdata.com/download-free-forex-historical-data/"
            "?/ascii/1-minute-bar-quotes/xauusd")  # fmt: skip
    assert page_url(Period(2019)) == f"{base}/2019"
    assert page_url(Period(2026, 3)) == f"{base}/2026/3"


def test_the_fetcher_posts_the_form_with_the_token_and_caches_the_zip(tmp_path: Path) -> None:
    zipped = _year_zip(2019, [(datetime(2019, 1, 2, 9), 1280.0)])
    march = _zip({"DAT_ASCII_XAUUSD_M1_202603.csv": b""})
    site, slept = FakeSite({"2019": zipped, "202603": march}), []
    fetcher = _fetcher(tmp_path, site, slept)
    assert fetcher.fetch(Period(2019)) == zipped
    method, url, headers, form = site.calls[1]
    assert (method, url) == ("POST", GET_URL)
    assert form == {"tk": "abc123", "date": "2019", "datemonth": "2019", "platform": "ASCII",
                    "timeframe": "M1", "fxpair": "XAUUSD"}  # fmt: skip
    assert headers["Referer"] == page_url(Period(2019)) and headers["User-Agent"] == USER_AGENT
    assert "@" not in USER_AGENT
    assert fetcher.fetch(Period(2019)) == zipped and len(site.calls) == 2  # cached
    fetcher.fetch(Period(2026, 3))
    assert site.calls[3][3]["datemonth"] == "202603" and site.calls[3][3]["date"] == "2026"
    assert slept == [3.0, 3.0, 3.0]  # a pause before every request but the first
    assert (tmp_path / "XAUUSD" / "HISTDATA_XAUUSD_M1_2019.zip").read_bytes() == zipped


def test_the_polite_delay_is_at_least_three_seconds(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="3"):
        HistDataFetcher(tmp_path, transport=FakeSite({}), sleep=[].append, interval=1.0)


def test_a_page_without_a_token_or_a_non_zip_answer_is_refused_and_not_cached(
    tmp_path: Path,
) -> None:
    site = FakeSite({"2019": b"<html>not a zip</html>"})
    with pytest.raises(FetchFailed, match="zip"):
        _fetcher(tmp_path, site, []).fetch(Period(2019))
    assert not list(tmp_path.rglob("*.zip"))
    site = FakeSite({}, tk="bad token!")  # outside the token's character set
    with pytest.raises(FetchFailed, match="token"):
        _fetcher(tmp_path, site, []).fetch(Period(2019))


def test_an_oversized_zip_is_refused(tmp_path: Path) -> None:
    site = FakeSite({"2019": b"PK" + b"\x00" * MAX_ZIP})
    with pytest.raises(FetchFailed, match="cap"):
        _fetcher(tmp_path, site, []).fetch(Period(2019))


# --- the zip and the CSV -----------------------------------------------------------------


def test_only_the_one_expected_csv_member_is_read() -> None:
    good = _year_zip(2019, [(datetime(2019, 1, 2, 9), 1280.0)])
    assert read_csv_member(good, Period(2019)).startswith(b"20190102 090000;")
    for members in (
        {"../DAT_ASCII_XAUUSD_M1_2019.csv": b"x"},  # path traversal
        {"DAT_ASCII_XAUUSD_M1_2018.csv": b"x"},  # the wrong period
        {"DAT_ASCII_XAUUSD_M1_2019.csv": b"x", "DAT_ASCII_XAUUSD_M1_2019 (1).csv": b"y"},
        {"readme.txt": b"x"},
    ):
        with pytest.raises(ValueError, match="member"):
            read_csv_member(_zip(members), Period(2019))


def test_a_member_larger_than_its_cap_is_refused() -> None:
    big = _zip({"DAT_ASCII_XAUUSD_M1_2019.csv": b"0" * 1000})
    with pytest.raises(ValueError, match="cap"):
        read_csv_member(big, Period(2019), max_bytes=999)


def test_the_file_clock_converts_to_utc_with_dst_and_spread_is_none(tmp_path: Path) -> None:
    rows = [(datetime(2025, 1, 7, 15, 0), 2650.0), (datetime(2025, 7, 8, 15, 0), 3300.0)]
    path = tmp_path / "XAUUSD" / "HISTDATA_XAUUSD_M1_2025.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_year_zip(2025, rows))
    winter, summer = HistDataM1Source(tmp_path).m1_bars(
        datetime(2025, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC))  # fmt: skip
    assert winter.open_time == datetime(2025, 1, 7, 20, tzinfo=UTC)  # EST, UTC-5
    assert summer.open_time == datetime(2025, 7, 8, 19, tzinfo=UTC)  # EDT, UTC-4
    assert (winter.open, winter.high, winter.low, winter.close) == (
        D("2650.000"), D("2650.300"), D("2649.800"), D("2650.100"))  # fmt: skip
    assert winter.spread is None and winter.volume is None  # no spread; volume column is 0


def test_only_bars_in_the_requested_range_are_yielded(tmp_path: Path) -> None:
    rows = [(datetime(2025, 3, 3, 9, m), 2900.0) for m in range(5)]
    path = tmp_path / "XAUUSD" / "HISTDATA_XAUUSD_M1_2025.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_year_zip(2025, rows))
    start = datetime(2025, 3, 3, 14, 1, tzinfo=UTC)  # 09:01 EST (before the March switch)
    bars = list(HistDataM1Source(tmp_path).m1_bars(start, start + timedelta(minutes=2)))
    assert [b.open_time for b in bars] == [start, start + timedelta(minutes=1)]


def test_the_streamed_member_is_capped_even_if_its_header_lies() -> None:
    from app.market_data.histdata import _Capped

    capped = io.BufferedReader(_Capped(io.BytesIO(b"x" * 10), 5))
    with pytest.raises(ValueError, match="cap"):
        capped.read()


def test_a_malformed_row_refuses_the_file(tmp_path: Path) -> None:
    path = tmp_path / "XAUUSD" / "HISTDATA_XAUUSD_M1_2019.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_zip({"DAT_ASCII_XAUUSD_M1_2019.csv": b"20190102 0900;1;1;1;1;0\r\n"}))
    with pytest.raises(ValueError, match="line 1"):
        list(HistDataM1Source(tmp_path).m1_bars(datetime(2019, 1, 1, tzinfo=UTC), LATER))


# --- schedule, seal and audit -------------------------------------------------------------


@pytest.mark.parametrize("key", ["histdata-xauusd", SOURCE])
def test_histdata_xauusd_is_broker_style_sealed_and_fills_no_tick_minutes(key: str) -> None:
    """Both keys, the old clock's and the #193 one: a key missing from SEALED_FROM would
    be unsealed, so the import and export could read past the seal."""
    assert SOURCE_SCHEDULES[key] is XAUUSD_NY_1700
    assert SEALED_FROM[key] == UNREAD_SLICE[0] == datetime(2023, 11, 28, tzinfo=UTC)
    assert NO_TRADE_FILL[key] == timedelta(minutes=15)


def test_regression_193_the_new_clock_cannot_import_into_a_version_of_the_old_one(
        conn: sqlite3.Connection, tmp_path: Path) -> None:  # fmt: skip
    """The clock is an import rule the binding does not store, so it has its own key: a
    version holding old-clock bars refuses bars converted under the new one."""
    SourceRegistry(conn).register("hd-xau-v4", "histdata-xauusd")
    with pytest.raises(SourceConflict):
        import_history(conn, HistDataM1Source(tmp_path), data_source=SOURCE, symbol="XAUUSD",
                       dataset_version="hd-xau-v4", start=datetime(2020, 1, 1, tzinfo=UTC),
                       end=datetime(2020, 1, 2, tzinfo=UTC), clock=lambda: LATER)  # fmt: skip


def test_regression_195_the_old_clocks_key_imports_nothing(
        conn: sqlite3.Connection, tmp_path: Path) -> None:  # fmt: skip
    """The source now always converts with the #193 clock, so an import under the old key
    would store new-clock bars under the old rule's name. The key is retired: still
    readable (schedule, seal), never imported into."""
    assert "histdata-xauusd" in RETIRED_SOURCES and "histdata-xauusd" in SOURCE_SCHEDULES
    with pytest.raises(ValueError, match="retired"):
        import_history(conn, HistDataM1Source(tmp_path), data_source="histdata-xauusd",
                       symbol="XAUUSD", dataset_version="hd-xau-v4",
                       start=datetime(2020, 1, 1, tzinfo=UTC),
                       end=datetime(2020, 1, 2, tzinfo=UTC), clock=lambda: LATER)  # fmt: skip
    assert SourceRegistry(conn).source_of("hd-xau-v4") is None  # refused before binding


def test_the_import_script_uses_the_193_key() -> None:
    script = runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "histdata_import.py"))
    assert script["SOURCES"]["XAUUSD"] == SOURCE and SOURCE not in RETIRED_SOURCES


def _day_rows(day: date, break_est: tuple[int, int]) -> list[tuple[datetime, float]]:
    """Every minute of one New York day, except the daily break in New York hours."""
    out, t = [], datetime(day.year, day.month, day.day)
    for m in range(24 * 60):
        if not break_est[0] * 60 <= m < break_est[1] * 60:
            out.append((t + timedelta(minutes=m), 2000 + m / 100))
    return out


@pytest.mark.parametrize(
    ("day", "break_est", "fits"),
    [(date(2022, 1, 5), (17, 18), True),  # winter: 17:00 EST = 22:00 UTC
     (date(2022, 7, 6), (17, 18), True),  # summer: 17:00 EDT = 21:00 UTC
     (date(2022, 7, 6), (16, 17), False),  # a fixed-EST file would show 16-17: wrong slot
     (date(2020, 3, 10), (16, 17), True),  # #193: US on DST, EU not; the file is still EST
     (date(2020, 10, 27), (16, 17), True)],  # #193: EU off DST, US not
)  # fmt: skip
def test_after_conversion_the_daily_break_lands_in_the_broker_schedules_utc_slot(
    conn: sqlite3.Connection, tmp_path: Path, day: date, break_est: tuple[int, int], fits: bool
) -> None:
    rows = _day_rows(day, break_est)
    path = tmp_path / "XAUUSD" / f"HISTDATA_XAUUSD_M1_{day.year}{day.month:02d}.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_zip({f"DAT_ASCII_XAUUSD_M1_{day.year}{day.month:02d}.csv": _csv(rows)}))
    local_midnight = datetime(day.year, day.month, day.day, tzinfo=NY)
    start = local_midnight.astimezone(UTC)  # 00:00 New York
    end = start + timedelta(days=1)
    report = import_history(conn, HistDataM1Source(tmp_path), data_source=SOURCE,
                            symbol="XAUUSD", dataset_version=f"hd-{day}-{break_est[0]}",
                            start=start, end=end, clock=lambda: LATER)  # fmt: skip
    assert report.fits is fits
    if fits:
        assert all(report.unexpected_gaps(tf) == 0 for tf in Timeframe)
    else:
        assert report.in_closed(Timeframe.H1) == 1


def test_regression_the_colab_cross_check_summer_prices_match_utc_at_plus_four(
    tmp_path: Path,
) -> None:
    """The evidence: on 2021-07-14 HistData closes matched Dukascopy's UTC closes at +4 h
    (median |diff| 0.0), not +5 h. A summer fixture whose prices are a UTC reference written
    at New York local time must read back onto that reference exactly."""
    reference = {datetime(2021, 7, 14, 14, m, tzinfo=UTC): 1800.0 + m for m in range(30)}
    rows = [((t - timedelta(hours=4)).replace(tzinfo=None), p) for t, p in reference.items()]
    path = tmp_path / "XAUUSD" / "HISTDATA_XAUUSD_M1_2021.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_year_zip(2021, rows))
    bars = list(HistDataM1Source(tmp_path).m1_bars(datetime(2021, 1, 1, tzinfo=UTC), LATER))
    assert {b.open_time: float(b.open) for b in bars} == reference  # +4 h in summer
    winter = [(datetime(2021, 1, 13, 9, 0), 1850.0)]
    path.write_bytes(_year_zip(2021, winter))
    (bar,) = HistDataM1Source(tmp_path).m1_bars(datetime(2021, 1, 1, tzinfo=UTC), LATER)
    assert bar.open_time == datetime(2021, 1, 13, 14, 0, tzinfo=UTC)  # +5 h in winter


@pytest.mark.parametrize("stamp", ["20181104 013000", "20180311 023000",
                                   "20211030 203000", "20210327 203000"])  # fmt: skip
def test_an_ambiguous_or_missing_local_time_refuses_the_file(tmp_path: Path, stamp: str) -> None:
    """Every clock change falls while the market is closed: the US ones (to 2018) on a
    Sunday 01:00-03:00 New York, the EU ones (from 2019) at 01:00 UTC Sunday, a Saturday
    20:00-21:00 on HistData's clock. A row there is a data error, never guessed."""
    year = stamp[:4]
    path = tmp_path / "XAUUSD" / f"HISTDATA_XAUUSD_M1_{year}.zip"
    path.parent.mkdir(parents=True)
    member = f"DAT_ASCII_XAUUSD_M1_{year}.csv"
    path.write_bytes(_zip({member: f"{stamp};1;1;1;1;0\r\n".encode()}))
    with pytest.raises(ValueError, match="line 1"):
        list(HistDataM1Source(tmp_path).m1_bars(datetime(int(year), 1, 1, tzinfo=UTC), LATER))


@pytest.mark.parametrize(
    ("local", "utc"),
    [(datetime(2020, 3, 10, 16, 30), datetime(2020, 3, 10, 21, 30)),  # US on DST, EU not
     (datetime(2020, 10, 27, 16, 30), datetime(2020, 10, 27, 21, 30)),  # EU off DST, US not
     (datetime(2019, 3, 12, 16, 30), datetime(2019, 3, 12, 21, 30)),  # pins the 2019 cutover
     (datetime(2020, 4, 7, 16, 30), datetime(2020, 4, 7, 20, 30)),  # both on DST
     (datetime(2021, 11, 7, 1, 30), datetime(2021, 11, 7, 6, 30)),  # a US change: ordinary
     (datetime(2021, 3, 14, 2, 30), datetime(2021, 3, 14, 7, 30)),  # now (no NY fold check)
     (datetime(2018, 3, 13, 16, 30), datetime(2018, 3, 13, 20, 30)),  # to 2018: US dates
     (datetime(2018, 10, 30, 16, 30), datetime(2018, 10, 30, 20, 30))],
)  # fmt: skip
def test_regression_193_from_2019_the_clock_changes_on_the_eu_dates(
        tmp_path: Path, local: datetime, utc: datetime) -> None:  # fmt: skip
    """The hd-xau-v4 export (2026-11-29): in every 2019-2023 week where the US and EU
    clocks disagree, the data's daily break landed at 20:00 UTC, an hour before the
    schedule's 17:00 New York, while 2010-2018 matched the schedule. HistData's clock is
    EST with daylight saving on the EU dates from 2019 (both rules give UTC-5 over the
    2018-19 winter, so the cutover is exact)."""
    path = tmp_path / "XAUUSD" / f"HISTDATA_XAUUSD_M1_{local.year}.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_year_zip(local.year, [(local, 1900.0)]))
    (bar,) = HistDataM1Source(tmp_path).m1_bars(datetime(local.year, 1, 1, tzinfo=UTC), LATER)
    assert bar.open_time == utc.replace(tzinfo=UTC)


def test_a_year_file_supersedes_cached_month_files_of_that_year(tmp_path: Path) -> None:
    """In January the year just ended moves from month files to one year file: both may sit
    in the cache. They overlap, so only the year file is read (and sorting them mixed
    must not crash)."""
    folder = tmp_path / "XAUUSD"
    folder.mkdir()
    for tag in ("2026", "202601", "202602", "2027" + "03", "2025"):
        (folder / f"HISTDATA_XAUUSD_M1_{tag}.zip").write_bytes(b"")
    assert [p.tag for p in HistDataM1Source(tmp_path).periods()] == ["2025", "2026", "202703"]


def test_regression_178_an_import_past_the_seal_is_refused_and_ending_at_it_is_not(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """#178: the import report audited bars past `SEALED_FROM` (one month of the unread
    slice). The import itself must refuse a window that ends past the seal."""
    day = date(2023, 11, 27)
    rows = _day_rows(day, (17, 18))
    path = tmp_path / "XAUUSD" / "HISTDATA_XAUUSD_M1_202311.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_zip({"DAT_ASCII_XAUUSD_M1_202311.csv": _csv(rows)}))
    sealed = SEALED_FROM[SOURCE]
    imp = partial(import_history, conn, HistDataM1Source(tmp_path), data_source=SOURCE,
                  symbol="XAUUSD", clock=lambda: LATER,
                  start=sealed - timedelta(days=1))  # fmt: skip
    with pytest.raises(Sealed):
        imp(dataset_version="hd-past", end=sealed + timedelta(hours=1))
    imp(dataset_version="hd-at", end=sealed)
    stored = conn.execute("SELECT MAX(open_time) FROM candles WHERE dataset_version = 'hd-at'")
    assert datetime.fromisoformat(stored.fetchone()[0]) < sealed


def test_regression_178_fresh_forward_data_after_the_holdout_still_imports(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    day = date(2027, 1, 6)  # a Wednesday after HOLDOUT[1]: no opening needed
    rows = _day_rows(day, (17, 18))
    path = tmp_path / "XAUUSD" / "HISTDATA_XAUUSD_M1_202701.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_zip({"DAT_ASCII_XAUUSD_M1_202701.csv": _csv(rows)}))
    start = datetime(2027, 1, 6, 5, tzinfo=UTC)  # 00:00 New York (EST)
    assert start >= HOLDOUT[1]
    report = import_history(conn, HistDataM1Source(tmp_path), data_source=SOURCE,
                            symbol="XAUUSD", dataset_version="hd-forward", start=start,
                            end=start + timedelta(days=1), clock=lambda: LATER)  # fmt: skip
    assert report.fits


def test_regression_bars_inside_a_scheduled_closure_are_counted_but_not_stored(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """HistData trades through the NY break on many days (2009: 169 H1 bars in closed
    slots). Stored, such a bar breaks every technique window that spans the break, since
    `observe` needs session-contiguous bars: every H1 feature of the 2009 backfill was None.
    The import still counts them (`in_closed`) but stores only bars in open slots."""
    day = date(2022, 7, 6)  # EDT: the break is 21:00-22:00 UTC
    rows = _day_rows(day, (16, 17))  # the file trades through 17:00-18:00 New York
    path = tmp_path / "XAUUSD" / f"HISTDATA_XAUUSD_M1_{day.year}{day.month:02d}.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_zip({f"DAT_ASCII_XAUUSD_M1_{day.year}{day.month:02d}.csv": _csv(rows)}))
    start = datetime(day.year, day.month, day.day, tzinfo=NY).astimezone(UTC)
    report = import_history(conn, HistDataM1Source(tmp_path), data_source=SOURCE,
                            symbol="XAUUSD", dataset_version="hd-closed", start=start,
                            end=start + timedelta(days=1), clock=lambda: LATER)  # fmt: skip
    assert report.in_closed(Timeframe.H1) == 1  # counted
    stored = CandleStore(conn, dataset_version="hd-closed")
    for tf in Timeframe:
        size = TIMEFRAME_DURATION[tf]
        bars = stored.bars("XAUUSD", tf, as_of=LATER, limit=10_000)
        assert bars  # the open slots are stored
        for bar in bars:
            assert XAUUSD_NY_1700.expects(bar.open_time, size), (tf, bar.open_time)
    h1 = {b.open_time for b in stored.bars("XAUUSD", Timeframe.H1, as_of=LATER, limit=100)}
    assert datetime(2022, 7, 6, 21, tzinfo=UTC) not in h1  # inside the break
    assert datetime(2022, 7, 6, 22, tzinfo=UTC) in h1  # the reopen


def test_regression_a_rerun_from_inside_a_closure_is_not_a_backward_extension(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """The range starts at the break (21:00 UTC in summer) and the file trades from 21:30:
    those rows are not stored, so a rerun of the same range resumes instead of being
    refused as an extension backwards (independent review of #189)."""
    day = date(2022, 7, 6)
    rows = [r for r in _day_rows(day, (16, 17)) if r[0] >= datetime(2022, 7, 6, 17, 30)]
    path = tmp_path / "XAUUSD" / "HISTDATA_XAUUSD_M1_202207.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_zip({"DAT_ASCII_XAUUSD_M1_202207.csv": _csv(rows)}))
    start = datetime(2022, 7, 6, 21, tzinfo=UTC)
    imp = partial(import_history, conn, HistDataM1Source(tmp_path), data_source=SOURCE,
                  symbol="XAUUSD", dataset_version="hd-rerun", start=start,
                  end=datetime(2022, 7, 7, 4, tzinfo=UTC), clock=lambda: LATER)  # fmt: skip
    imp()
    imp()  # refused before the fix: "hd-rerun starts at 2022-07-06 22:00"


# --- per symbol (#215) ---------------------------------------------------------------------


def test_regression_215_the_fetcher_and_source_serve_a_cross_market_symbol(tmp_path: Path) -> None:
    """XAGUSD's page, form, cache path and CSV member carry its own symbol; XAUUSD's are
    unchanged (the defaults above)."""
    rows = [(datetime(2019, 1, 2, 9), 15.5)]
    zipped = _zip({"DAT_ASCII_XAGUSD_M1_2019.csv": _csv(rows)})
    site, slept = FakeSite({"2019": zipped}), []
    fetcher = HistDataFetcher(tmp_path, transport=site, sleep=slept.append, symbol="XAGUSD")
    assert fetcher.fetch(Period(2019)) == zipped
    assert site.calls[0][1].endswith("/1-minute-bar-quotes/xagusd/2019")
    assert site.calls[1][3]["fxpair"] == "XAGUSD"
    assert (tmp_path / "XAGUSD" / "HISTDATA_XAGUSD_M1_2019.zip").read_bytes() == zipped
    (bar,) = HistDataM1Source(tmp_path, symbol="XAGUSD").m1_bars(
        datetime(2019, 1, 1, tzinfo=UTC), datetime(2020, 1, 1, tzinfo=UTC))  # fmt: skip
    assert bar.open == D("15.500")
    assert HistDataM1Source(tmp_path).periods() == []  # XAUUSD's cache is separate


def test_regression_215_an_unlisted_symbol_is_refused() -> None:
    with pytest.raises(ValueError, match="HistData symbol"):
        HistDataM1Source(Path("unused"), symbol="USDJPY")
    with pytest.raises(ValueError, match="HistData symbol"):
        HistDataFetcher(Path("unused"), transport=FakeSite({}), sleep=[].append, symbol="usd")


@pytest.mark.parametrize(
    ("key", "symbol", "schedule"),
    [("histdata-xagusd-eudst", "XAGUSD", XAUUSD_NY_1700),
     ("histdata-eurusd-eudst", "EURUSD", FX_NY_1700)],
)  # fmt: skip
def test_regression_215_cross_market_histdata_keys_are_sealed_and_data_only(
    key: str, symbol: str, schedule: object
) -> None:
    assert SOURCE_SYMBOLS[key] == symbol and key in DATA_ONLY_SOURCES
    assert SOURCE_SCHEDULES[key] is schedule
    assert SEALED_FROM[key] == SEALED_FROM["histdata-xauusd-eudst"]
    assert NO_TRADE_FILL[key] == NO_TRADE_FILL["histdata-xauusd-eudst"]


def test_regression_215_the_import_script_maps_each_symbol_to_its_key() -> None:
    script = runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "histdata_import.py"))
    assert set(script["SOURCES"]) == set(HISTDATA_SYMBOLS) == {"XAUUSD", "XAGUSD", "EURUSD"}
    for symbol, key in script["SOURCES"].items():
        assert SOURCE_SYMBOLS[key] == symbol and key not in RETIRED_SOURCES


@pytest.mark.parametrize(
    ("symbol", "key", "break_est"),
    [("XAGUSD", "histdata-xagusd-eudst", (17, 18)),  # the metals break, 17:00-18:00 NY
     ("EURUSD", "histdata-eurusd-eudst", None)],  # 24-hour FX on a Wednesday: no break
)  # fmt: skip
def test_regression_215_a_cross_market_day_imports_and_fits_its_schedule(
    conn: sqlite3.Connection, tmp_path: Path, symbol: str, key: str,
    break_est: tuple[int, int] | None,
) -> None:  # fmt: skip
    """A synthetic summer day under the #193 clock lands on the key's schedule. This checks
    the wiring (cache, member, key, schedule), not that the real files use that clock."""
    day = date(2022, 7, 6)
    rows = _day_rows(day, break_est or (0, 0))
    tag = f"{day.year}{day.month:02d}"
    path = tmp_path / symbol / f"HISTDATA_{symbol}_M1_{tag}.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_zip({f"DAT_ASCII_{symbol}_M1_{tag}.csv": _csv(rows)}))
    start = datetime(day.year, day.month, day.day, tzinfo=NY).astimezone(UTC)
    report = import_history(conn, HistDataM1Source(tmp_path, symbol=symbol), data_source=key,
                            symbol=symbol, dataset_version=f"hd-{symbol.lower()}-t",
                            start=start, end=start + timedelta(days=1),
                            clock=lambda: LATER)  # fmt: skip
    assert report.fits is True
    assert all(report.unexpected_gaps(tf) == 0 for tf in Timeframe)
    assert SourceRegistry(conn).source_of(f"hd-{symbol.lower()}-t") == key
    hours = conn.execute("SELECT COUNT(*) FROM candles WHERE dataset_version = ? AND"
                         " symbol = ? AND timeframe = 'H1'",
                         (f"hd-{symbol.lower()}-t", symbol)).fetchone()[0]  # fmt: skip
    assert hours == 24 - (0 if break_est is None else 1)  # read from that symbol's cache


def test_regression_215_the_import_script_imports_a_symbol_under_its_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = _day_rows(date(2022, 7, 6), (17, 18))
    path = tmp_path / "cache" / "XAGUSD" / "HISTDATA_XAGUSD_M1_2022.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(_zip({"DAT_ASCII_XAGUSD_M1_2022.csv": _csv(rows)}))
    db = tmp_path / "scratch.db"
    monkeypatch.setattr("sys.argv", ["histdata_import.py", "import", "--db", str(db),
                                     "--version", "hd-xag-t", "--symbol", "XAGUSD",
                                     "--cache", str(tmp_path / "cache")])  # fmt: skip
    runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "histdata_import.py"),
                   run_name="__main__")  # fmt: skip
    check = sqlite3.connect(db)
    assert SourceRegistry(check).source_of("hd-xag-t") == "histdata-xagusd-eudst"
    assert check.execute("SELECT COUNT(*) FROM candles WHERE dataset_version = 'hd-xag-t'"
                         " AND symbol = 'XAGUSD'").fetchone()[0] > 0  # fmt: skip
    check.close()


def test_regression_215_the_import_script_fetches_the_requested_symbol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    class Fake:
        requests = 0

        def __init__(self, cache: Path, *, interval: float, symbol: str) -> None:
            seen.append(symbol)

        def fetch(self, period: Period) -> bytes:
            return b"zip"

    monkeypatch.setattr("app.market_data.histdata.HistDataFetcher", Fake)
    monkeypatch.setattr("sys.argv", ["histdata_import.py", "fetch", "--start-year", "2019",
                                     "--end-year", "2019", "--symbol", "EURUSD",
                                     "--min-free-gb", "0",
                                     "--cache", str(tmp_path)])  # fmt: skip
    runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "histdata_import.py"),
                   run_name="__main__")  # fmt: skip
    assert seen == ["EURUSD"]


def test_the_fetch_stops_before_a_download_when_free_disk_is_below_the_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#225 item 10: the low-disk stop exits before any request is made."""
    calls: list[Period] = []

    class Fake:
        requests = 0

        def __init__(self, cache: Path, *, interval: float, symbol: str) -> None:
            pass

        def fetch(self, period: Period) -> bytes:
            calls.append(period)
            return b"zip"

    monkeypatch.setattr("app.market_data.histdata.HistDataFetcher", Fake)
    monkeypatch.setattr("sys.argv", ["histdata_import.py", "fetch", "--start-year", "2019",
                                     "--end-year", "2019", "--min-free-gb", "1e12",
                                     "--cache", str(tmp_path)])  # fmt: skip
    floor = r"stopped before 2019: [0-9.]+ GB free < 1000000000000\.0 GB"
    with pytest.raises(SystemExit, match=floor):
        runpy.run_path(str(Path(__file__).parents[2] / "scripts" / "histdata_import.py"),
                       run_name="__main__")  # fmt: skip
    assert calls == []


def test_regression_215_a_month_page_and_form_carry_the_symbol_and_a_wrong_member_is_refused(
    tmp_path: Path,
) -> None:
    assert page_url(Period(2026, 3), "EURUSD").endswith("/1-minute-bar-quotes/eurusd/2026/3")
    gold = _zip({"DAT_ASCII_XAUUSD_M1_2019.csv": _csv([(datetime(2019, 1, 2, 9), 1280.0)])})
    site = FakeSite({"2019": gold})
    fetcher = HistDataFetcher(tmp_path, transport=site, sleep=[].append, symbol="XAGUSD")
    with pytest.raises(FetchFailed, match=r"DAT_ASCII_XAGUSD_M1_2019\.csv"):
        fetcher.fetch(Period(2019))  # gold's file served for silver: refused, not cached
    assert not fetcher.path(Period(2019)).exists()
