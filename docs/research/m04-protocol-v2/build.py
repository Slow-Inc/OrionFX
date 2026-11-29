# ruff: noqa: E501  -- pre-registered literal values, kept on one line each so the record reads as written
# fmt: off
"""Builds `protocol-v2.json` from literal values and prints its protocol hash (#132).

Run: `uv run python docs/research/m04-protocol-v2/build.py`. The JSON is the hashed record;
the prose and the rationale live in `../2026-11-29-m04-protocol-v2.md`. The record pins the
sha256 of every file it relies on (`PINNED`): a missing file fails the build, and changing
any of them changes the hash. The hash is recorded outside these files (#132, the research
index, the run log), because a file cannot hold its own hash.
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
    DOC,
    "docs/research/2026-11-28-m04-protocol-v1.md",
    "docs/research/2026-11-29-m04-protocol-v2-calc.py",
    "docs/research/2026-11-29-m04-protocol-v2-pbo-sim.py",
    "docs/research/2026-11-29-m04-v2-viability.md",
    "docs/research/m04-protocol-v2/b0.json",
    "docs/research/m04-protocol-v2/aa.json",
    "docs/research/m04-protocol-v2/neff-hd-xau-v5.json",
    "docs/research/m04-protocol-v2/measure_neff.py",
    "docs/research/m04-v2-viability-v5/SHA256SUMS",
    "backend/app/learning/walkforward.py",
    "backend/app/learning/v2_gates.py",
    "backend/app/learning/trainer.py",
    "backend/app/learning/export.py",
    "backend/app/learning/labels.py",
    "backend/app/learning/evaluation.py",
    "backend/app/prediction/adapters/lightgbm_native.py",
    "backend/app/prediction/transforms.py",
    "backend/app/core/bet.py",
    "backend/app/validation/claimstats.py",
    "scripts/walkforward.py",
    "backend/app/validation/viability.py",
    "scripts/viability.py",
)
DOCS = "; ".join(f"{p} sha256 {hashlib.sha256((ROOT / p).read_bytes()).hexdigest()}" for p in PINNED)


def v(name: str, value: str, why: str) -> ProtocolValue:
    return ProtocolValue(name=name, value=value, rationale=f"{why} ({DOC})")


def t(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


PROTOCOL = Protocol(
    version="m04-protocol-v2",
    certified_by="agent on the owner's instruction of 2026-11-29; pre-registered, not reviewed by the owner; owner certification pending (ADR 0002, #184)",
    certified_at=t("2026-11-29T14:30:00"),
    data_source="histdata-xauusd-eudst (HistData XAUUSD M1, spot bid; New York clock to 2018, EST with EU DST dates from 2019, #193), dataset hd-xau-v5, imported up to the seal 2023-11-28; counted export sha256:e8cc4ed499935acc59bf1bb7507ba857a32c9346c858a8ed66e6c74d15c96442 (xau-m15-h1x12-k550 v1, main 1fa47f3)",
    budget=8,
    debug_window=ProtocolWindow(start=t("2009-01-01"), end=t("2010-01-01")),
    unread_slice=ProtocolWindow(start=t("2023-11-28"), end=t("2024-05-28")),
    holdout=ProtocolWindow(start=t("2024-05-28"), end=t("2026-11-28")),
    values=[
        v("label", "m07.labels.tb.v2.k550: tb.v2 bid path, d = 5.5 x ATR_M15, 12 H1 bars on the session schedule, dual touch excluded, no cost inside", "v2 section 2; pick by the pre-declared rule, 2026-11-29-m04-v2-viability.md"),
        v("horizon", "H1x12", "shortest horizon meeting V1 and V2 on 2022-01..2023-11-28; OD-07 leaves horizons to certification"),
        v("inputs", "M5, M15 and H1 closed bars only; no H4/D1 resampling", "master plan L1147"),
        v("cost", "STRESSED_COST: spread 0.80 + 2 x slippage 0.10 + commission 0.07 = 1.07 USD/oz, fixed dollars", "unchanged from v1"),
        v("walk_forward", "2010-01-01..2023-11-28; rolling train 1095 days; test 182 days; step 182 days; purge by label end; embargo 12 h; fold k calibrated on its test window, scored on fold k+1's; 20 scored windows, the last ending 2023-06-19", "v2 section 3"),
        v("sample_hygiene", "windows crossing the daily break or a weekend are kept and walked on open slots; rollover bars are not decision points; a gap through a barrier resolves at +-d", "v2 section 2"),
        v("estimators", "bootstrap bounds: one-sided 95%, 5-day blocks, 10000 resamples; ECE floors 1000 consistency draws; early stopping on the last 15% of each fold's training rows in time (inner_validation_fraction 0.15)", "v2 section 4"),
        v("refused_fold", "temperature-edge TrainingRefused: a failed window (not positive in the sign test; G1a fails by rule, floor_ok false, since its prior-scored skill is 0), scored with the prior for pooled statistics and never traded; data refusals, skipped windows and thin windows (ece.n_eff below THIN_SHARE 0.5 x the median over not-data-refused scored windows; a model refusal still fails G1a on a thin window): not covered, out of G1a window tests and G2b with k_F recomputed; fewer than 15 covered windows: not covered; a leak or schema error aborts and counts", "v2 section 4"),
        v("economic_legs", "proxy test: ev_proxy.daily_pnl_mean.lower > 0 (zero-filled daily P&L); G2c: ev_proxy.net_edge_in_d.lower > 0; fewer than 300 walk-forward trades: no testable edge, cannot pass G2c, win or rank", "v2 section 4"),
        v("ranking", "ev_proxy.expectancy per trade at STRESSED_COST on walk-forward scored windows among configs with >= 300 trades: enter if d x |p_up - p_down| > 1.07, one position at a time, exit at label resolution", "v2 section 4"),
        v("config_plan", "1 B0 = b0.json (M15 transforms, H1.log_return, time; no long-lookback H1 transform); A/A twin = aa.json (B0 with seeds 6-10, the same config by the seed-free config_hash, logged aa, not a candidate); 2 B0 + session.prev_high_atr, session.prev_low_atr, session.london_ny_vol; 3 time decay linear c=0.5 (conditional on reviewed trainer support, else reserve); 4 num_leaves 7, min_data_in_leaf 4000, lambda_l2 30; 5 combination of winners of 2-4; 6 B0 + the nine long-lookback H1 transforms, not part of 5; 7-8 reserve, pre-declared before use", "v2 section 5"),
        v("win_rule", "an arm wins if it has >= 300 trades and its expectancy beats B0 by more than the A/A floor; if B0 has < 300 trades, an arm wins if it has >= 300 trades and daily_pnl_mean.lower > 0", "v2 section 5"),
        v("early_stop", "checked as soon as #2 has a result, before #3: stop 'no edge' if B0 and #2 both have a direction-skill CI including 0 and proxy expectancy <= 0 or fewer than 300 trades", "v2 section 5"),
        v("regime_rule", "v1 section 7, unchanged", "fixed before results"),
        v("run_log", "data/runlog/m04.db (gitignored, shared by every version) under this hash; every counted result JSON committed under docs/research/m04-v2-runs/; a debug-window smoke run first (120-day train, 45-day test)", "v2 section 5"),
        v("holdout_opening", "only after G1, G2 pass and daily_pnl_mean.lower > 0 with >= 300 trades in walk-forward, G3/G4/G6 pass on the system tier (needs k-versioned model support), the power check passes, and an advisor review", "v2 section 6"),
        v("v1_retrain_rule", "amended: v2 trains on 2010-2023 development data; v1 fitted no model and opened nothing, so rule 4 applies to the unread holdout", "v2 section 1"),
        v("code_base", "main 02abd84 (after #198); no backend or script change to this record; counted export built from main 1fa47f3, with export, labels, market-data import and scripts unchanged since", "v2 section 5; the merge commit of this record is posted on #132 with the hash"),
        v("documents", DOCS, "sha256 of the prose, configs and code this record relies on"),
        v("rules", "research plus advisor review; a target is never lowered after results; any change is a new version with a reason; a version after a failure is judged only on data unread under it; no promotion, Live or real money", "ADR 0002 Decision 3, copied into this version"),
    ],
    gates=[
        v("G1", "(a) pooled 3-class Brier skill LB > 0; >= k_F covered scored windows positive (sign test p < 0.05; 20 -> 15, 19 -> 14); no covered window below -0.03. (b) direction skill on UP/DOWN rows, p_up/(p_up+p_down) vs the train prior UP share, pooled LB > 0", "thinned n_eff measured on hd-xau-v5 with B0 features: median 226 per window, 4346 pooled; a FLAT-only model passes (a) without (b); 2026-11-29-m04-protocol-v2-calc.py"),
        v("G2", "class-wise ECE_sweep on the thinned sample: pooled <= floor q50 + 0.02; each covered window <= its floor q50 + 0.04; net edge per trade (side*move - cost)/d LB > 0 with >= 300 trades", "v1 materiality kept; floors at the real n_eff"),
        v("G3", "system net expectancy per trade LB > 0 at stressed cost, real exits", "economic gate; needs k-versioned model support in the system tier"),
        v("G4", "deflated Sharpe >= 0.95 on daily P&L, N = counted configs run", "carries the selection correction, G5 being a diagnostic"),
        v("G6", "no adequately sized regime bucket significantly negative (Holm, p < 0.05); not a pass unless at least one bucket is covered", "as v1"),
    ],
)

if __name__ == "__main__":
    out = Path(__file__).with_name("protocol-v2.json")
    out.write_bytes(canonical_json(PROTOCOL) + b"\n")
    print(protocol_hash(PROTOCOL))
