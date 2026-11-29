# ruff: noqa: E501  -- certified literal values, kept on one line each so the record reads as written
"""Builds `protocol-v2.json` from literal values and prints its protocol hash (#132).

Run: `uv run python docs/research/m04-protocol-v2/build.py`. The JSON is the hashed record;
the prose and the rationale live in `../2026-11-29-m04-protocol-v2.md`.
"""

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from app.validation.protocol import (
    Protocol,
    ProtocolValue,
    ProtocolWindow,
    canonical_json,
    protocol_hash,
)

DOC = "docs/research/2026-11-29-m04-protocol-v2.md"
ROOT = Path(__file__).resolve().parents[3]
PINNED = (
    "docs/research/2026-11-29-m04-protocol-v2.md",
    "docs/research/2026-11-28-m04-protocol-v1.md",
    "docs/research/2026-11-29-m04-protocol-v2-calc.py",
    "docs/research/2026-11-29-m04-v2-viability.md",
)
DOCS = "; ".join(
    f"{p} sha256 {hashlib.sha256((ROOT / p).read_bytes()).hexdigest()}" for p in PINNED
)  # a missing pinned file fails the build


def v(name: str, value: str, why: str) -> ProtocolValue:
    return ProtocolValue(name=name, value=value, rationale=f"{why} ({DOC})")


def t(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


PROTOCOL = Protocol(
    version="m04-protocol-v2",
    certified_by="agent on the owner's instruction of 2026-11-29; ADR 0002 pending the owner's merge of #184",
    certified_at=t("2026-11-29T00:00:00"),
    data_source="histdata-xauusd (HistData XAUUSD M1, spot bid), imported up to the seal 2023-11-28",
    budget=8,
    debug_window=ProtocolWindow(start=t("2009-01-01"), end=t("2010-01-01")),
    unread_slice=ProtocolWindow(start=t("2023-11-28"), end=t("2024-05-28")),
    holdout=ProtocolWindow(start=t("2024-05-28"), end=t("2026-11-28")),
    values=[
        v(
            "label",
            "m07.labels.tb.v2.k550: tb.v2 bid path, d = 5.5 x ATR_M15, 12 H1 bars on the session schedule, dual touch excluded, no cost inside",
            "v2 section 2; pick by the pre-declared rule, 2026-11-29-m04-v2-viability.md",
        ),
        v(
            "horizon",
            "H1x12",
            "shortest horizon meeting V1 and V2 on 2022-01..2023-11-28; OD-07 leaves horizons to certification",
        ),
        v("inputs", "M5, M15 and H1 closed bars only; no H4/D1 resampling", "master plan L1147"),
        v(
            "cost",
            "STRESSED_COST: spread 0.80 + 2 x slippage 0.10 + commission 0.07 = 1.07 USD/oz, fixed dollars",
            "unchanged from v1",
        ),
        v(
            "walk_forward",
            "2010-01-01..2023-11-28; rolling train 1095 days; test 182 days; step 182 days; purge by label end; embargo 12 h; fold k calibrated on its test window, scored on fold k+1's",
            "v2 section 3",
        ),
        v(
            "ranking",
            "EV-rule proxy expectancy per trade at STRESSED_COST on walk-forward scored windows: enter if d x |p_up - p_down| > 1.07, one position at a time, exit at label resolution",
            "v2 section 4",
        ),
        v(
            "config_plan",
            "1 B0 (trainer defaults, min_data_in_leaf 2000); 2 B0 + session.prev_high_atr, session.prev_low_atr, session.london_ny_vol; 3 time decay linear c=0.5 (conditional on reviewed trainer support, else reserve); 4 num_leaves 7, min_data_in_leaf 4000, lambda_l2 30; 5 combination of winners; 6-8 reserve, pre-declared before use",
            "v2 section 5",
        ),
        v(
            "b0_features",
            "M15 and H1: close_sma_atr, bb_position, macd_atr, macd_hist_atr, atr_close, log_return, rsi, adx, plus_di, minus_di; time.hour_sin, time.hour_cos",
            "v2 section 5; spread features excluded (no spread in the corpus)",
        ),
        v(
            "refused_fold",
            "a fold whose training raises TrainingRefused is scored with its train prior and never traded (no skill, no trade) and listed; never dropped; a leak or schema error aborts the config",
            "v2 section 4",
        ),
        v(
            "early_stop",
            "stop 'no edge' after at most 4 counted configs if B0 and #2 both have a direction-skill CI including 0 and proxy expectancy <= 0 or no trades; zero trades is no edge",
            "v2 section 5",
        ),
        v("regime_rule", "v1 section 7, unchanged", "fixed before results"),
        v(
            "holdout_opening",
            "only after G1, G2, G5 pass and proxy expectancy LB > 0 in walk-forward, G3/G4/G6 pass on the system tier (needs k-versioned model support), the power check passes, and an advisor review",
            "v2 section 6",
        ),
        v(
            "sample_hygiene",
            "windows crossing the daily break or a weekend are kept and walked on open slots; rollover bars are not decision points; a gap through a barrier resolves at +-d",
            "v2 section 2",
        ),
        v(
            "run_log",
            "data/runlog/m04-v2.db (gitignored) under this hash; every counted result JSON committed under docs/research/m04-v2-runs/; a debug-window smoke run first",
            "v2 section 5",
        ),
        v(
            "documents",
            DOCS,
            "sha256 of the prose this record points to: changing any of them changes this hash",
        ),
        v(
            "rules",
            "research plus advisor review; a target is never lowered after results; any change is a new version with a reason; a version after a failure is judged only on data unread under it; no promotion, Live or real money",
            "ADR 0002 Decision 3, copied into this version",
        ),
    ],
    gates=[
        v(
            "G1",
            "(a) pooled 3-class Brier skill one-sided 95% LB > 0 (5-day block bootstrap, 10000 resamples); >= k_F scored windows positive (sign test p < 0.05; 20 -> 15); no window below -0.03. (b) direction skill on UP/DOWN rows, p_up/(p_up+p_down) vs the train prior UP share, pooled one-sided 95% LB > 0",
            "n_eff ~160 per window; a FLAT-only model passes (a) without (b); 2026-11-29-m04-protocol-v2-calc.py",
        ),
        v(
            "G2",
            "class-wise ECE_sweep on the thinned sample: pooled <= floor q50 + 0.02; each window <= its floor q50 + 0.04; traded net edge per trade (side*move - cost)/d one-sided 95% LB > 0 (5-day exit-day blocks)",
            "v1 materiality kept; floors at the real n_eff",
        ),
        v(
            "G3",
            "system net expectancy per trade LB > 0 at stressed cost, real exits",
            "economic gate; needs k-versioned model support in the system tier",
        ),
        v("G4", "deflated Sharpe >= 0.95 on daily P&L, N = counted configs run", "as v1"),
        v("G5", "PBO <= 0.2 by CSCV, S = 16, when N >= 2", "as v1"),
        v(
            "G6",
            "no adequately sized regime bucket significantly negative (Holm, p < 0.05)",
            "as v1",
        ),
    ],
)

if __name__ == "__main__":
    out = Path(__file__).with_name("protocol-v2.json")
    out.write_bytes(canonical_json(PROTOCOL) + b"\n")
    print(protocol_hash(PROTOCOL))
