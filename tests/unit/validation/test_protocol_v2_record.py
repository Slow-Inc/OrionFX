"""Protocol v2's hashed record (#132) is reproducible from its builder, and the power
calculation its document quotes still prints those numbers. v2 is closed, so each pin is
checked against the file at V2_COMMIT; the working tree may move on (#132, #217). A wrong
pin, a `build.py` literal or a calc formula drift fails CI instead of a stale record."""

import contextlib
import hashlib
import io
import json
import runpy
import subprocess
from pathlib import Path
from statistics import median

from app.learning.trainer import LightGBMConfig
from app.prediction.adapters import lightgbm_native
from app.validation.protocol import canonical_json, protocol_hash

RESEARCH = Path(__file__).parents[3] / "docs" / "research"
BUILD = RESEARCH / "m04-protocol-v2" / "build.py"
RECORD = RESEARCH / "m04-protocol-v2" / "protocol-v2.json"
CALC = RESEARCH / "2026-11-29-m04-protocol-v2-calc.py"
COUNTED_EXPORT = "e8cc4ed499935acc59bf1bb7507ba857a32c9346c858a8ed66e6c74d15c96442"


V2_COMMIT = "b703ebeff1424ab0b5e2b547d670fa23c22a1da3"
"""The #199 merge: the code protocol v2 was hashed on and its counted runs ran (#200, #202).
v2 is closed, so its pins are checked against this commit, not the working tree; the
retirement was stated on #132 before any pinned file changed
(https://github.com/Slow-Inc/OrionFX/issues/132#issuecomment-7264239610)."""


def test_every_pin_is_the_file_at_v2s_commit() -> None:
    """v2's record stays checkable after the working tree moves on: each frozen digest is
    the file as it was at V2_COMMIT (CI checks out full history)."""
    pins = runpy.run_path(str(BUILD), run_name="protocol_v2_build")["PINNED"]
    root = Path(__file__).parents[3]
    must = {
        "backend/app/learning/v2_gates.py",
        "backend/app/learning/walkforward.py",
        "backend/app/learning/trainer.py",
        "backend/app/learning/export.py",
        "backend/app/learning/labels.py",
        "backend/app/learning/evaluation.py",
        "backend/app/prediction/adapters/lightgbm_native.py",
        "backend/app/validation/claimstats.py",
        "scripts/walkforward.py",
        "docs/research/2026-11-29-m04-protocol-v2.md",
        "docs/research/m04-protocol-v2/b0.json",
        "docs/research/m04-protocol-v2/aa.json",
    }
    assert must <= set(pins) and len(pins) == 24

    def at_v2(path: str) -> bytes:
        got = subprocess.run(["git", "show", f"{V2_COMMIT}:{path}"], cwd=root,
                             capture_output=True)  # fmt: skip
        why = got.stderr.decode().strip()
        assert got.returncode == 0, f"cannot read {path} at {V2_COMMIT[:7]} (shallow clone?): {why}"
        return got.stdout

    drift = sorted(p for p, digest in pins.items()
                   if hashlib.sha256(at_v2(p)).hexdigest() != digest)  # fmt: skip
    assert not drift, f"pins that are not the file at {V2_COMMIT[:7]}: {drift}"


def test_the_committed_record_is_what_the_builder_emits() -> None:
    ns = runpy.run_path(str(BUILD), run_name="protocol_v2_build")
    assert canonical_json(ns["PROTOCOL"]) + b"\n" == RECORD.read_bytes()


def test_the_calc_uses_the_committed_n_eff_measurement() -> None:
    """The calc's n_eff constants are the measurement file's B0 numbers, and that file was
    made from the counted export, so the quoted powers rest on a committed artifact."""
    measured = json.loads((RESEARCH / "m04-protocol-v2" / "neff-hd-xau-v5.json").read_text("utf-8"))
    b0 = measured["arms"]["B0"]
    assert measured["export_sha256"] == COUNTED_EXPORT
    ns = runpy.run_path(str(CALC), run_name="protocol_v2_calc")
    assert b0["median"] == 226.5 and ns["N_EFF_WINDOW"] == 226  # the calc rounds 226.5 down
    assert ns["N_EFF_POOLED"] == b0["pooled"]
    assert b0["pooled"] == sum(b0["n_eff"].values()) and b0["thin"] == ["19"]
    for arm in measured["arms"].values():
        assert arm["median"] == median(arm["n_eff"].values())
        assert arm["scored_rows"] == sum(arm["scored"].values())


def test_the_pinned_viability_sums_match_their_files() -> None:
    """The record pins `SHA256SUMS`; this checks each listed file against it, so an edited
    `pick-*.md` or `full-*.md` cannot hide behind an unchanged list."""
    folder = RESEARCH / "m04-v2-viability-v5"
    lines = (folder / "SHA256SUMS").read_text("utf-8").splitlines()
    assert len(lines) == 10
    for line in lines:
        digest, name = line.split("  ")
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest, name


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
                 "G1a sign test (14 of 19) for a direction-only model at hit 0.56: power 0.63",
                 "G1b for a selective model (20% of rows at hit 0.60): power 0.69",
                 "G1b for a selective model (10% of rows at hit 0.62): power 0.56",
                 "N=8: SR 0.07: 3178, SR 0.1: 1557, SR 0.15: 692, SR 0.2: 389"):  # fmt: skip
        assert line in text, line


def test_the_aa_twin_is_b0_with_seeds_six_to_ten() -> None:
    folder = RESEARCH / "m04-protocol-v2"
    b0 = json.loads((folder / "b0.json").read_text("utf-8"))
    aa = json.loads((folder / "aa.json").read_text("utf-8"))
    assert aa["seeds"] == [6, 7, 8, 9, 10] and b0["seeds"] == [1, 2, 3, 4, 5]
    seedless = []
    for raw in (b0, aa):
        spec = LightGBMConfig.model_validate(raw).as_json
        seedless.append(
            lightgbm_native.config_hash({k: v for k, v in spec.items() if k != "seeds"})
        )
    assert seedless[0] == seedless[1]  # the run log's config_hash: the twin is B0's config


def test_the_pbo_simulation_prints_the_rates_the_protocol_quotes() -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        runpy.run_path(str(RESEARCH / "2026-11-29-m04-protocol-v2-pbo-sim.py"), run_name="__main__")
    text = out.getvalue()
    assert "near-variant good pair: PBO > 0.2 in 79% of draws" in text
    assert "good vs zero-edge control: PBO > 0.2 in 29% of draws" in text


def test_the_record_hashes_to_the_registered_protocol_v2() -> None:
    """The hash registered in the run log and posted on #132 (2026-11-29). A change to any
    record literal fails here even if `protocol-v2.json` is rebuilt to match."""
    ns = runpy.run_path(str(BUILD), run_name="protocol_v2_build")
    assert protocol_hash(ns["PROTOCOL"]) == (
        "f5e211dbe489f4ebc16fbd2420bcc922a0e5c78d6cf6d0726e089d4805006ce0"
    )
