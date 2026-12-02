"""v3 §5's figures come from the committed step-5 measurements through v2's formulas (#141):
the calc reads the files, the files are the subset's, and the printed values are pinned."""

import contextlib
import io
import json
import runpy
from pathlib import Path
from statistics import median

RESEARCH = Path(__file__).parents[3] / "docs" / "research"
V3 = RESEARCH / "m04-protocol-v3"
CALC = RESEARCH / "2026-12-02-m04-protocol-v3-calc.py"
SUBSET = "b17f0f1466698e5014a637b20aa9b162a21c1fdb0d7c69ab20df045b03fb7f73"
V2X = "5ec0aa55c24c851bdaf7bd7f479c2df272feda42d9bd7edd348d53b236eb3630"


def _json(name: str) -> dict:  # type: ignore[type-arg]
    return json.loads((V3 / name).read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_the_step5_files_are_the_subset_and_the_baseline() -> None:
    assert _json("viability-subset.json")["rows_sha256"] == SUBSET
    assert _json("neff-subset.json")["rows_sha256"] == SUBSET
    assert _json("viability-v2x.json")["rows_sha256"] == V2X
    for name in ("viability-subset.json", "viability-v2x.json"):
        assert _json(name)["gated"] is False and _json(name)["label"] == "H1x12"


def test_the_neff_file_is_internally_consistent() -> None:
    b = _json("neff-subset.json")["both_arms"]
    assert b["median"] == median(b["n_eff"].values()) == 226.5
    assert b["pooled"] == sum(b["n_eff"].values()) == 4345
    assert b["scored_rows"] == sum(b["scored"].values()) and b["thin"] == ["19"]
    from app.learning.v2_gates import THIN_SHARE

    m = median(b["n_eff"].values())  # the thin rule, recomputed from the committed n_eff
    assert sorted((k for k, v in b["n_eff"].items() if v < THIN_SHARE * m), key=int) == ["19"]


def test_the_calc_reads_the_measured_inputs() -> None:
    ns = runpy.run_path(str(CALC), run_name="protocol_v3_calc")
    scored = _json("viability-subset.json")["scored"]
    assert list(ns["PRIOR"]) == [scored["shares"][k] for k in ("UP", "DOWN", "FLAT")]
    assert ns["COST_D"] == scored["median_cost_d"]
    assert (ns["N_EFF_WINDOW"], ns["N_EFF_POOLED"], ns["WINDOWS"]) == (226, 4345, 19)


def test_the_calc_prints_the_values_the_draft_quotes() -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        runpy.run_path(str(CALC), run_name="__main__")
    text = out.getvalue()
    for line in (
        "inputs: subset rows sha256 b17f0f146669..., scored labelled rows 212851, shares UP 0.249"
        " DOWN 0.258 FLAT 0.493, median cost/d 0.128",
        "n_eff: 226 per window (median), 4345 pooled over 20 scored windows; thin ['19']",
        "direction leg at 2203 rows, conditional hit 0.54: power 0.58",
        "direction leg at 2203 rows, conditional hit 0.56: power 0.89",
        "direction leg at 2203 rows, conditional hit 0.58: power 0.98",
        "break-even conditional hit at cost/d 0.128 (subset scored windows), FLAT 49.3%: 0.627",
        "break-even conditional hit at cost/d 0.095 (v2 pick era 2022-23), FLAT 49.3%: 0.594",
        "G1a sign test (14 of 19) for a direction-only model at hit 0.56: power 0.65",
        "G1a sign test (14 of 19) for a direction-only model at hit 0.59: power 0.91",
        "G1b for a selective model (20% of rows at hit 0.60): power 0.69",
        "G1b for a selective model (10% of rows at hit 0.62): power 0.58",
        "N=4: SR 0.1: 1253, SR 0.2: 313",
        "N=8: SR 0.1: 1557, SR 0.2: 389",
    ):
        assert line in text, line


def test_the_v2_calc_it_executes_is_v2s_recorded_file() -> None:
    """The v3 calc runs v2's functions, so v2's calc is pinned at its recorded digest."""
    import hashlib

    v2 = RESEARCH / "2026-11-29-m04-protocol-v2-calc.py"
    digest = "cc939c0885ec89cd9b714a60c32f5c5ef500b35483239abc0bc922903eaac18d"
    assert hashlib.sha256(v2.read_bytes()).hexdigest() == digest


def test_the_committed_positive_control_passes_and_its_contrast_does_not() -> None:
    """Draft §4's pass rule, read off the committed debug results (never counted)."""
    leak, plain = _json("control/leak-s1.0.json"), _json("control/noleak.json")
    for r in (leak, plain):
        assert r["run"]["debug"] is True and r["run"]["lightgbm"] == "4.7.0"
        assert r["config"]["features"][-6:] == [
            f"X.{s}.{k}" for s in ("XAGUSD", "EURUSD")
            for k in ("M15.log_return", "H1.log_return", "H1.log_return_12")]  # fmt: skip
    run = _json("control/run.json")
    assert plain["rows_sha256"] == run["subset"]["sha256"]
    assert leak["rows_sha256"] == run["injection"]["output_sha256"]
    assert run["injection"]["sigma"] == 1.0 and run["injection"]["seed"] == 7
    debug_cfg = _json("x1_debug.json")
    for r in (leak, plain):  # the resolved config is x1_debug.json's
        assert all(r["config"][k] == v for k, v in debug_cfg.items()), r["config"]
    assert leak["direction_skill"]["lower"] > 0 and leak["ev_proxy"]["expectancy"] > 0
    assert plain["direction_skill"]["lower"] < 0 and plain["ev_proxy"]["expectancy"] < 0
    # the figures the draft quotes (§4 "Ran 2026-12-02")
    got = [(round(r["direction_skill"]["point"], 3), round(r["direction_skill"]["lower"], 3),
            r["ev_proxy"]["trades"], round(r["ev_proxy"]["expectancy"], 2),
            round(r["ev_proxy"]["cost_in_d"], 3)) for r in (leak, plain)]  # fmt: skip
    assert got == [(0.402, 0.307, 201, 1.78, 0.137), (-0.062, -0.118, 165, -0.42, 0.148)]
    assert round(leak["ev_proxy"]["daily_pnl_mean"]["lower"], 2) == 1.59
    assert set(leak["skipped_folds"]) == {"0", "4"} and not leak["refused_folds"]
    # "same rows without it": the injection changes one feature, never the rows scored
    assert leak["n_rows"] == plain["n_rows"]
    assert leak["direction_skill"]["rows"] == plain["direction_skill"]["rows"]

    def shape(r: dict) -> dict:  # type: ignore[type-arg]
        return {k: (w["rows"], w["direction_rows"]) for k, w in r["per_window"].items()}

    assert shape(leak) == shape(plain) and set(shape(leak)) == {"1", "2", "3"}


def test_the_subset_filter_leaves_the_scored_shares_and_cost_unchanged() -> None:
    """§5: the v2x baseline gives the same rounded shares and cost/d as the subset."""
    a, b = _json("viability-v2x.json")["scored"], _json("viability-subset.json")["scored"]
    assert {k: round(v, 3) for k, v in a["shares"].items()} == {
        k: round(v, 3) for k, v in b["shares"].items()}  # fmt: skip
    assert round(a["median_cost_d"], 3) == round(b["median_cost_d"], 3) == 0.128
    assert (a["labelled"], b["labelled"]) == (213006, 212851)
    assert (round(a["no_label_rate"], 3), round(b["no_label_rate"], 3)) == (0.082, 0.036)


def test_k_f_is_v2s_only_for_the_measured_thin_set() -> None:
    """k_F 14 holds for 19 covered windows; any other thin set must be recomputed, so the
    calc refuses rather than print a stale '14 of N'."""
    import pytest

    ns = runpy.run_path(str(CALC), run_name="protocol_v3_calc")
    v2 = ns["configured_v2"]()
    assert ns["k_f_for"](v2, ["19"]) == 14
    for thin in ([], ["3", "19"], ["18"]):
        with pytest.raises(ValueError, match="k_F must be recomputed"):
            ns["k_f_for"](v2, thin)


def test_v2s_functions_run_on_the_measured_prior() -> None:
    """The override reaches v2's module: its PRIOR is the measured one, not v2's 2022-23
    shares, so `direction_window_skill` (through `sign_test_power`) uses it."""
    ns = runpy.run_path(str(CALC), run_name="protocol_v3_calc")
    v2 = ns["configured_v2"]()
    assert list(v2.PRIOR) == list(ns["PRIOR"])
    fresh = ns["_v2_calc"]()
    assert list(fresh.PRIOR) != list(ns["PRIOR"])  # unconfigured, it would be v2's own


def test_the_draft_quotes_the_calcs_figures() -> None:
    """§5's text carries the calc's numbers, so an edit to either side fails here."""
    draft = (RESEARCH / "2026-11-30-m04-protocol-v3-draft.md").read_text(encoding="utf-8")
    sec5 = draft[draft.index("## 5. Power") : draft.index("## 6. Steps before the hash")]
    for figure in ("226.5", "4,345", "2,203 rows", "| Power | 0.58 | 0.89 | 0.98 |",
                   "gives 0.69", "gives 0.58", "0.65 at a 0.56 hit", "0.91 at 0.59",
                   "1,253 trades", "313 at SR 0.20", "1,557 and 389", "62.7%", "0.128",
                   "FLAT 49.3%", "50.7%"):  # fmt: skip
        assert figure in sec5, figure


def test_k_f_for_refuses_a_window_count_other_than_v2s() -> None:
    import pytest

    ns = runpy.run_path(str(CALC), run_name="protocol_v3_calc")
    v2 = ns["configured_v2"]()
    with pytest.raises(ValueError, match="covered windows"):
        ns["k_f_for"](v2, ["19"], scored=21)
    assert ns["k_f_for"](v2, ["19"], scored=20) == 14


def test_the_control_run_did_not_trip_the_leak_check() -> None:
    assert _json("control/run.json")["injection"]["leak_check_tripped"] is False
