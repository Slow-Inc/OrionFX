"""HistData.com M1 ASCII bars: XAUUSD, and the data-only XAGUSD and EURUSD (#128, #215;
PRD #120 slice 1; DAT-01).

The fetcher and the source take a `symbol` (`HISTDATA_SYMBOLS`, XAUUSD by default). It sets
the page path, the form's `fxpair`, the cache folder and the CSV member name; the fetch and
parse description below is written for XAUUSD and holds per symbol with `xauusd`/`XAUUSD`
replaced. The clock evidence lives here only: XAUUSD's below, then the per-symbol check
that the same clock holds for XAGUSD and EURUSD; schedules live in `sources.py`.

Owner decision 2026-11-28: free public data may be used. HistData is the **bulk M1
corpus** (Dukascopy throttles too hard for the full range and stays the measured-spread
source for the recent era). Raw zips are cached under the gitignored
`data/historical/histdata/` and never committed. Nothing here runs a download by itself:
`scripts/histdata_import.py fetch` does, on a machine where downloads are allowed.

How the site serves a file (as described by the coordinator). The year-file form is
confirmed by real fetches: XAUUSD's `hd-xau-v*` imports (#132, #193) and XAGUSD/EURUSD
2009-2023 (#215). The month-page form for the current year has not been fetched for real
yet, so it stays **[PROPOSED]**:
- The page `.../download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/xauusd/
  <YYYY>` (or `/<YYYY>/<M>` for a month of the current year) holds a form with a hidden
  `tk` token.
- The zip comes from a POST to `get.php` with `tk`, `date=<YYYY>`, `datemonth=<YYYY>` or
  `<YYYYMM>`, `platform=ASCII`, `timeframe=M1`, `fxpair=XAUUSD`, and a Referer equal to
  the page URL.
- The zip holds `DAT_ASCII_XAUUSD_M1_<period>.csv` (and a `.txt` gap report).

Format of the CSV: `YYYYMMDD HHMMSS;open;high;low;close;volume`, semicolon-separated,
**bid** prices, one row per minute with a tick. To 2018 the time is **New York local time
with daylight saving** (America/New_York: UTC-5 in winter, UTC-4 in summer); from 2019 it
is EST with daylight saving on the EU dates (below). HistData's FAQ says
"EST WITHOUT Day Light Savings", but the data says otherwise: a Colab cross-check of
HistData closes against Dukascopy's UTC closes (2026-11-28) matched at +4 h on 2021-07-14
(median |diff| 0.0 over 1,140 minutes; +5 h gave 1.24) and at +5 h on 2021-01-13 (+4 h
gave 1.49), and a fixed-EST import put the daily break at 22:00-23:00 UTC all year. **From
2019 the clock changes on the EU dates** instead (#193): in every 2019-2023 week where the
US and EU clocks disagree, the New York reading put the data's daily break at 20:00 UTC, an
hour before the schedule's, while 2010-2018 matched it (the cross-check dates above fall
outside those weeks, so they agree with both rules). So from 2019 the clock is EST with
daylight saving from the last Sunday of March to the last Sunday of October. Every clock
change falls while the market is closed (the US ones on a Sunday 01:00-03:00 New York, the
EU ones at 01:00 UTC on a Sunday), so an ambiguous or non-existent local time is a data
error and refuses the file.

**The same clock holds for XAGUSD and EURUSD.** A per-symbol price cross-check against
Dukascopy (2026-11-30, #215) found shift 0 best on every day compared, including US/EU
mismatch days in 2020-2022 and days in 2013 and 2018.

There is no spread column (`spread` is None, so
the backtest's stressed spread applies), and the volume column is 0 (`volume` is None
when it is 0).

Untrusted input: only the fixed https host is read (certificates verified, redirects
refused); the token must match a small character set; the response is capped at
`MAX_ZIP` and must be a zip; the zip is never extracted to disk. Only the one expected
CSV member is read, by exact name, capped at `MAX_CSV`.
"""

import csv
import io
import re
import time
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from typing import IO, Any
from zoneinfo import ZoneInfo

from app.market_data._http import USER_AGENT, FetchFailed, http_request, write_atomic
from app.market_data.port import M1Bar

__all__ = [
    "DEFAULT_SYMBOL",
    "GET_URL",
    "HISTDATA_SYMBOLS",
    "MAX_ZIP",
    "USER_AGENT",
    "FetchFailed",
    "HistDataFetcher",
    "HistDataM1Source",
    "Period",
    "page_url",
    "read_csv_member",
]

SITE = "https://www.histdata.com"
PAGE_ROOT = f"{SITE}/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes"
DEFAULT_SYMBOL = "XAUUSD"
HISTDATA_SYMBOLS = frozenset({"XAUUSD", "XAGUSD", "EURUSD"})
"""Symbols this module fetches and reads (#215). XAGUSD and EURUSD are data-only
cross-market symbols; each has its own page, form pair, cache folder and CSV name."""
GET_URL = f"{SITE}/get.php"
MIN_INTERVAL = 3.0
"""Seconds between requests, at least: a polite client."""
MAX_ZIP = 64 * 1024 * 1024
"""A year of XAUUSD M1 is about 5 MB zipped; anything over this cap is refused."""
MAX_CSV = 256 * 1024 * 1024
"""A year of XAUUSD M1 is about 20 MB as CSV; the member is read with this cap."""
NEW_YORK = ZoneInfo("America/New_York")
"""HistData's clock to 2018: New York local time, DST included (see the module docstring)."""
EU_DATES_FROM = datetime(2019, 1, 1)
"""From this HistData wall time on, the clock is EST with daylight saving on the EU dates
(#193). Both rules give UTC-5 from November 2018 to March 2019, so the cutover is exact.
Observed on 2019-2023 (the hd-xau-v4 export); later years, sealed from research, are
assumed to keep the same rule."""
EU_CLOCK = ZoneInfo("Europe/London")
"""Only its summer-time state is read: every EU zone changes at the same instant, 01:00 UTC."""
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,128}")
STAMP = re.compile(r"\d{8} \d{6}")


def _checked(symbol: str) -> str:
    if symbol not in HISTDATA_SYMBOLS:
        raise ValueError(f"{symbol!r} is not a HistData symbol here ({sorted(HISTDATA_SYMBOLS)})")
    return symbol


def _prefix(symbol: str) -> str:
    return f"HISTDATA_{symbol}_M1_"


Transport = Callable[[str, str, dict[str, str], dict[str, str] | None], tuple[int, bytes]]
"""(method, url, headers, form or None) -> (HTTP status, body)."""


@dataclass(frozen=True, slots=True, order=True)
class Period:
    """A year file, or a month file (`month` set) for the current year."""

    year: int
    month: int | None = None

    @property
    def tag(self) -> str:
        return f"{self.year}" if self.month is None else f"{self.year}{self.month:02d}"

    def utc_span(self) -> tuple[datetime, datetime]:
        """[start, end) of the period's bars in UTC (file time, converted by `_utc`)."""
        if self.month is None:
            a, b = datetime(self.year, 1, 1), datetime(self.year + 1, 1, 1)
        else:
            a = datetime(self.year, self.month, 1)
            b = datetime(self.year + self.month // 12, self.month % 12 + 1, 1)
        return _utc(a), _utc(b)

    @classmethod
    def from_tag(cls, tag: str) -> "Period":
        if re.fullmatch(r"\d{4}", tag):
            return cls(int(tag))
        if re.fullmatch(r"\d{6}", tag) and 1 <= int(tag[4:]) <= 12:
            return cls(int(tag[:4]), int(tag[4:]))
        raise ValueError(f"not a HistData period: {tag!r}")


def page_url(period: Period, symbol: str = DEFAULT_SYMBOL) -> str:
    base = f"{PAGE_ROOT}/{_checked(symbol).lower()}"
    return f"{base}/{period.year}" + ("" if period.month is None else f"/{period.month}")


class _TokenParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.token: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "input" and "tk" in (a.get("name"), a.get("id")) and self.token is None:
            self.token = a.get("value")


def _token(page: bytes) -> str:
    parser = _TokenParser()
    parser.feed(page.decode("utf-8", errors="replace"))
    if parser.token is None or not TOKEN.fullmatch(parser.token):
        raise FetchFailed("the page has no usable tk token")
    return parser.token


def _zip_path(cache_dir: Path, period: Period, symbol: str = DEFAULT_SYMBOL) -> Path:
    return cache_dir / symbol / f"{_prefix(symbol)}{period.tag}.zip"


def _member(z: zipfile.ZipFile, period: Period, max_bytes: int, symbol: str = DEFAULT_SYMBOL
            ) -> zipfile.ZipInfo:  # fmt: skip
    """The one expected CSV member, by exact name (no other CSV, no path in the name)."""
    name = f"DAT_ASCII_{symbol}_M1_{period.tag}.csv"
    csvs = [i for i in z.infolist() if i.filename.lower().endswith(".csv")]
    if len(csvs) != 1 or csvs[0].filename != name:
        raise ValueError(f"expected exactly one member {name}, found "
                         f"{[i.filename for i in csvs]}")  # fmt: skip
    if csvs[0].file_size > max_bytes:
        raise ValueError(f"{name}: {csvs[0].file_size} bytes is over the {max_bytes} cap")
    return csvs[0]


class _Capped(io.RawIOBase):
    """A read-only stream that refuses to yield more than `cap` bytes (the zip header's
    size can lie)."""

    def __init__(self, raw: IO[bytes], cap: int) -> None:  # a zipfile member stream
        self._raw, self._left = raw, cap

    def readable(self) -> bool:
        return True

    def readinto(self, buf: Any) -> int:
        data = self._raw.read(len(buf))
        n = len(data)
        buf[:n] = data
        self._left -= n
        if self._left < 0:
            raise ValueError(f"the CSV member is over the {MAX_CSV}-byte cap")
        return n


def read_csv_member(zipped: bytes, period: Period, *, max_bytes: int = MAX_CSV,
                    symbol: str = DEFAULT_SYMBOL) -> bytes:  # fmt: skip
    """The bytes of the one expected CSV member, read in memory (never extracted)."""
    with (
        zipfile.ZipFile(io.BytesIO(zipped)) as z,
        z.open(_member(z, period, max_bytes, symbol)) as f,
    ):
        data = f.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"{period.tag}: the CSV member is over the {max_bytes}-byte cap")
    return data


def _urllib(
    method: str, url: str, headers: dict[str, str], form: dict[str, str] | None
) -> tuple[int, bytes]:
    return http_request(method, url, headers, form, cap=MAX_ZIP, timeout=120)


class HistDataFetcher:
    """Period zips, from the cache or (politely, one request at a time) from the site."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        transport: Transport = _urllib,
        sleep: Callable[[float], None] = time.sleep,
        interval: float = MIN_INTERVAL,
        attempts: int = 3,
        backoff: float = 30.0,
        symbol: str = DEFAULT_SYMBOL,
    ) -> None:
        self.symbol = _checked(symbol)
        if interval < MIN_INTERVAL:
            raise ValueError(f"the delay between requests must be at least {MIN_INTERVAL} s")
        self.cache_dir = cache_dir
        self._transport, self._sleep = transport, sleep
        self._interval, self._attempts, self._backoff = interval, attempts, backoff
        self.requests = 0

    def path(self, period: Period) -> Path:
        return _zip_path(self.cache_dir, period, self.symbol)

    def fetch(self, period: Period) -> bytes:
        path = self.path(period)
        if path.exists():
            return path.read_bytes()
        referer = page_url(period, self.symbol)
        headers = {"User-Agent": USER_AGENT}
        tk = _token(self._request("GET", referer, headers, None))
        form = {"tk": tk, "date": str(period.year), "datemonth": period.tag,
                "platform": "ASCII", "timeframe": "M1", "fxpair": self.symbol}  # fmt: skip
        body = self._request("POST", GET_URL, {**headers, "Referer": referer}, form)
        if len(body) > MAX_ZIP:
            raise FetchFailed(f"{period.tag}: the zip is over the {MAX_ZIP}-byte cap")
        try:
            read_csv_member(body, period, symbol=self.symbol)  # the expected member, or refused
        except (zipfile.BadZipFile, ValueError) as exc:
            raise FetchFailed(f"{period.tag}: the answer is not the expected zip ({exc})") from exc
        write_atomic(path, body)
        return body

    def _request(
        self, method: str, url: str, headers: dict[str, str], form: dict[str, str] | None
    ) -> bytes:
        status = 0
        for attempt in range(self._attempts):
            if self.requests:
                self._sleep(self._interval if not attempt else self._backoff * 2 ** (attempt - 1))
            self.requests += 1
            status, body = self._transport(method, url, headers, form)
            if status == 200:
                return body
            if status == 404:
                break
        raise FetchFailed(f"{method} {url}: HTTP {status}")


class HistDataM1Source:
    """M1 bars from the cached zips, in time order; reads no network."""

    def __init__(self, cache_dir: Path, symbol: str = DEFAULT_SYMBOL) -> None:
        self._cache = cache_dir
        self.symbol = _checked(symbol)

    def periods(self) -> list[Period]:
        """The cached periods in time order. A year file supersedes month files of the same
        year (they overlap: the months were fetched while the year was current)."""
        prefix = _prefix(self.symbol)
        found = [Period.from_tag(p.stem.removeprefix(prefix))
                 for p in (self._cache / self.symbol).glob(f"{prefix}*.zip")]  # fmt: skip
        years = {p.year for p in found if p.month is None}
        return sorted((p for p in found if p.month is None or p.year not in years),
                      key=lambda p: (p.year, p.month or 0))  # fmt: skip

    def m1_bars(self, start: datetime, end: datetime) -> Iterator[M1Bar]:
        for period in self.periods():
            a, b = period.utc_span()
            if b <= start or end <= a:
                continue
            # Streamed from the zip, never extracted and never held whole in memory.
            with (
                zipfile.ZipFile(_zip_path(self._cache, period, self.symbol)) as z,
                z.open(_member(z, period, MAX_CSV, self.symbol)) as raw,
            ):
                text = io.TextIOWrapper(io.BufferedReader(_Capped(raw, MAX_CSV)),
                                        encoding="ascii", newline="")  # fmt: skip
                for line, row in enumerate(csv.reader(text, delimiter=";"), 1):
                    bar = _parse(row, line, period, start, end)
                    if bar is not None:
                        yield bar


def _parse(row: list[str], line: int, period: Period, start: datetime, end: datetime
           ) -> M1Bar | None:  # fmt: skip
    """The row's bar, or None outside [start, end) (checked before any price is parsed)."""
    try:
        t, o, h, lo, c, v = row
        if not STAMP.fullmatch(t):
            raise ValueError(f"time {t!r} is not YYYYMMDD HHMMSS")
        at = _utc(datetime.fromisoformat(t))
        if not start <= at < end:
            return None
        volume = Decimal(v)
        return M1Bar(at, Decimal(o), Decimal(h), Decimal(lo), Decimal(c),
                     None if volume == 0 else volume, spread=None)  # fmt: skip
    except (ValueError, InvalidOperation) as exc:
        raise ValueError(f"HistData {period.tag} line {line}: {exc}") from exc


def _utc(local: datetime) -> datetime:
    """A HistData wall time in UTC; refused if a clock change makes it ambiguous or skips it.

    To 2018 the clock is New York time (the two folds disagree on the offset across a
    change). From `EU_DATES_FROM` it is EST with daylight saving on the EU dates: of the
    two offsets, keep the one whose UTC instant agrees with the EU summer-time state."""
    if local < EU_DATES_FROM:
        first, second = local.replace(tzinfo=NEW_YORK), local.replace(tzinfo=NEW_YORK, fold=1)
        if first.utcoffset() != second.utcoffset():
            raise ValueError(f"{local} is ambiguous or does not exist in New York time")
        return first.astimezone(UTC)
    fits = []
    for hours, summer in ((5, False), (4, True)):  # EST in EU winter, EST+DST in EU summer
        at = (local + timedelta(hours=hours)).replace(tzinfo=UTC)
        if bool(at.astimezone(EU_CLOCK).dst()) == summer:
            fits.append(at)
    if len(fits) != 1:
        raise ValueError(f"{local} is ambiguous or does not exist on HistData's clock")
    return fits[0]
