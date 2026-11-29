"""Protocol v2's hashed record (#132) is reproducible from its builder, and the power
calculation its document quotes still prints those numbers. A drift in a pinned file, a
`build.py` literal or a calc formula fails CI instead of leaving a stale record."""

import contextlib
import io
import runpy
from pathlib import Path

from app.validation.protocol import canonical_json

RESEARCH = Path(__file__).parents[3] / "docs" / "research"
BUILD = RESEARCH / "m04-protocol-v2" / "build.py"
RECORD = RESEARCH / "m04-protocol-v2" / "protocol-v2.json"
CALC = RESEARCH / "2026-11-29-m04-protocol-v2-calc.py"


def test_the_committed_record_is_what_the_builder_emits() -> None:
    ns = runpy.run_path(str(BUILD), run_name="protocol_v2_build")
    assert canonical_json(ns["PROTOCOL"]) + b"\n" == RECORD.read_bytes()


def test_the_calc_prints_the_values_the_protocol_quotes() -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        runpy.run_path(str(CALC), run_name="__main__")
    text = out.getvalue()
    for line in ("n_eff: 226 per window (median), 4346 pooled over 20 scored windows",
                 "direction leg at 2206 rows, conditional hit 0.56: power 0.89",
                 "direction leg at 2206 rows, conditional hit 0.58: power 0.98",
                 "FLAT 49.3%: 0.594",
                 "G1a sign test (14 of 19) for a direction-only model at hit 0.59: power 0.90",
                 "N=8: SR 0.07: 3178, SR 0.1: 1557, SR 0.15: 692, SR 0.2: 389"):  # fmt: skip
        assert line in text, line
