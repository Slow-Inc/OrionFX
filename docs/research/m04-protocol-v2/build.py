# ruff: noqa: E501  -- pre-registered literal values, kept on one line each so the record reads as written
# fmt: off
"""Builds `protocol-v2.json` from literal values and prints its protocol hash (#132).

Run: `uv run python docs/research/m04-protocol-v2/build.py`. The JSON is the hashed record;
the prose and the rationale live in `../2026-11-29-m04-protocol-v2.md`. The record pins the
sha256 of every file it relies on as frozen literals (`PINNED`), so an allowed change (§5)
keeps the hash. v2 is closed (#200, #202), so `tests/unit/validation/test_protocol_v2_record.py`
checks each pin against the file at v2's commit, not the working tree (#132, #217). The hash is recorded outside these files (#132, the research
index, the run log), because a file cannot hold its own hash.
"""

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
PINNED = {  # frozen at certification; an allowed change keeps these and logs an erratum (§5)
    "docs/research/2026-11-29-m04-protocol-v2.md": "d8a83fa5baf4584a1d5ce70a3e81511ec0ea718b9ba3acbe4d8bcdbb36108b3e",
    "docs/research/2026-11-28-m04-protocol-v1.md": "ffed4baa1655c993c8a56123db256318214f5b5523d05edc998174275f846282",
    "docs/research/2026-11-29-m04-protocol-v2-calc.py": "cc939c0885ec89cd9b714a60c32f5c5ef500b35483239abc0bc922903eaac18d",
    "docs/research/2026-11-29-m04-protocol-v2-pbo-sim.py": "36dcd954add6672a32bdf42d3710f8fceb201654def0763a5534a9cd360b12c4",
    "docs/research/2026-11-29-m04-v2-viability.md": "fc3e66d9305b1a2027f3a230cea94fcd89da84c031c83c42d2ac1e724aa6756f",
    "docs/research/m04-protocol-v2/b0.json": "b11b0d640f2db0157fe65f325571a8a07454aa37e0267597fbb2667b9400229f",
    "docs/research/m04-protocol-v2/aa.json": "6efc1f0bf459ce8ce9b12afa501855cff63d4104393f1a4fc6a1837159b47400",
    "docs/research/m04-protocol-v2/export-hd-xau-v5.json": "5050be7ee9ac6e61dbe6453199fea10ea2a57ca770177837f467cb604b9f1119",
    "docs/research/m04-protocol-v2/neff-hd-xau-v5.json": "6ab4d86a69988b6d3a48538e4ec92c9c63b836a54b6df4798edccfdb74a2c977",
    "docs/research/m04-protocol-v2/measure_neff.py": "c0a9ab8fceaefe57d6608c8b4d519781bee5e86d46cc53a18ad05e37aa765375",
    "docs/research/m04-v2-viability-v5/SHA256SUMS": "e0cb6a680a35f7c2cf3fe747823b4c83e11d982689972c236f6e58361ce93705",
    "backend/app/learning/walkforward.py": "de02e1d919185abec75152c4d20a88051b8f86f70f54a0aa78a039ebb6debd85",
    "backend/app/learning/v2_gates.py": "2bd6fbbc1150e82d50bed297c322bc0620e0ff570d0a32fd2aae67dfa6a5245e",
    "backend/app/learning/trainer.py": "b26fb0f1948f0b46da37e08308fef038cab8a38cb9e57e9abd1a938fd1008919",
    "backend/app/learning/export.py": "4043de8f515ded59102584b47a985fde59cd92f571060bc5284536dd1a369052",
    "backend/app/learning/labels.py": "bd0d1a0d8417df06c72654c3cd02a4dfbf57914d1fd88c79f65eda70f3d1aeed",
    "backend/app/learning/evaluation.py": "a0ed444cf8f5884fe3c090ad450a4b98d468872f09ba414189b30ab8b8a81ebb",
    "backend/app/prediction/adapters/lightgbm_native.py": "590babfe20f41a180a78916b64adb7b399eabdb5d1edb0316d51459e9fb248d3",
    "backend/app/prediction/transforms.py": "701924f7531f3252d39a8881f28e542328ea0666beef207e1154f776eb5a1cc3",
    "backend/app/core/bet.py": "fd90d97037257823764f5f7ca7656ba93f105a267075f8b3081a60ba89690a7e",
    "backend/app/validation/claimstats.py": "2518e8c4aeae2a407cacba174ccbf2b20d52e7896ad74e5ba85b0e7a0d108c5f",
    "scripts/walkforward.py": "c21c62be6d1e0fdc556ebd0bcd0b7b3f9e8b770de3f9c690d004efc64b338178",
    "backend/app/validation/viability.py": "623598093e0b3f9600ef38194ab11d0a56fba88f38d35074003f39c1a27bd1e7",
    "scripts/viability.py": "fa2a65e7418f77c5f6dcb8782af076b18f1fb8a460fc1bc3c0921a0217112359",
}
DOCS = "; ".join(f"{p} sha256 {digest}" for p, digest in sorted(PINNED.items()))


def v(name: str, value: str, why: str) -> ProtocolValue:
    return ProtocolValue(name=name, value=value, rationale=f"{why} ({DOC})")


def t(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


PROTOCOL = Protocol(
    version="m04-protocol-v2",
    certified_by="certified by agent under owner delegation, 2026-11-28 (owner goal brief section 1, Slow-Inc/OrionFX bee7a073e15df7d8dacdd66a31225420180330ec:docs/agents/handoff/GOAL-orionfx-training-loop.md); restated in the owner's goal of 2026-11-29; values not reviewed by the owner; ADR 0002 (#184) pending; promotion, Live and CERTIFIERS owner-only",
    certified_at=t("2026-11-29T17:30:00"),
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
