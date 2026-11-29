"""The Dukascopy import script (#212): one symbol per run, each with its own source key and
reference day, so a cross-market symbol is fetched and imported under its own rules."""

import lzma
import runpy
import struct
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.market_data.dukascopy import DukascopyFetcher, day_url, price_divisor
from app.market_data.sources import DATA_ONLY_SOURCES, SOURCE_SYMBOLS

SCRIPT = Path(__file__).parents[2] / "scripts" / "dukascopy_import.py"


@pytest.fixture(scope="module")
def script() -> dict[str, Any]:
    return runpy.run_path(str(SCRIPT))


def test_each_symbol_has_its_own_key_and_the_non_gold_ones_are_data_only(
    script: dict[str, Any],
) -> None:
    sources = script["SOURCES"]
    assert set(sources) == {"XAUUSD", "XAGUSD", "EURUSD"}
    for symbol, key in sources.items():
        assert SOURCE_SYMBOLS[key] == symbol
        assert (key in DATA_ONLY_SOURCES) is (symbol != "XAUUSD")
    assert script["SOURCE"] == sources["XAUUSD"] == "dukascopy-xauusd"


def test_each_reference_range_holds_the_measured_day(script: dict[str, Any]) -> None:
    """Measured 2026-11-30 on Dukascopy BID, 2022-06-15: XAGUSD 21.032..21.841, EURUSD
    1.0359..1.05077. Gold's range is the script's original."""
    refs = script["REFERENCES"]
    assert set(refs) == set(script["SOURCES"])
    for symbol, low, high in (("XAGUSD", "21.032", "21.841"), ("EURUSD", "1.0359", "1.05077")):
        day, (lo, hi) = refs[symbol]
        assert day == date(2022, 6, 15) and lo < Decimal(low) and Decimal(high) < hi


class _Files:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def __call__(self, url: str, user_agent: str, timeout: float) -> tuple[int, bytes]:
        return (200, self.files[url]) if url in self.files else (404, b"")


def _day(symbol: str, day: date, price: float, divisor: int) -> dict[str, bytes]:
    out = {}
    for side, p in (("BID", price), ("ASK", price + 0.0005)):
        rec = struct.pack(">5if", 0, *(round(p * divisor),) * 4, 1.0)
        out[day_url(symbol, side, day)] = lzma.compress(rec, format=lzma.FORMAT_ALONE)
    return out


def test_the_reference_check_passes_at_the_symbols_scale_and_stops_at_a_wrong_one(
    script: dict[str, Any], tmp_path: Path
) -> None:
    day = date(2022, 6, 15)
    scale = price_divisor("EURUSD")
    files = _Files(_day("EURUSD", day, 1.045, scale))
    good = DukascopyFetcher(tmp_path / "a", transport=files, sleep=lambda s: None)
    script["check_reference"](good, "EURUSD")
    files = _Files(_day("EURUSD", day, 10.45, scale))
    tenfold = DukascopyFetcher(tmp_path / "b", transport=files, sleep=lambda s: None)
    with pytest.raises(SystemExit, match="reference day"):
        script["check_reference"](tenfold, "EURUSD")
