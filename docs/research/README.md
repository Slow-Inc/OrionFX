# docs/research — index & status

Research notes: library/broker/model investigations that inform PRDs and ADRs. Status: `LIVING` = keep current · `SNAPSHOT` = point-in-time (don't edit,
add new) · `ARCHIVED` = superseded · `TEMPLATE`.

> **Start here:** master plan §5.2 lists what must be verified in implementation (library versions, EA/Python bridge, DB migration tool, vector index, chart license).

| File | Status | What it is |
|------|--------|-----------|
| `2026-11-28-xauusd-data-sources.md` | SNAPSHOT | XAUUSD intraday sources ranked by their written terms (verbatim quotes, URLs, summary-only quotes marked) and Kaggle/HF provenance red flags. Superseded by owner decision 2026-11-28: HistData XAUUSD is the bulk corpus and Dukascopy the spread source and gap fill (FirstRate GC was the earlier pick). Also the FirstRate format facts verified from public pages and the import rules (schedule, no-trade fill, ratio-adjusted roll). Nothing bought or downloaded — #128 |
| `2026-11-28-histdata-permission-request-draft.md` | DRAFT | Written-permission request to HistData (personal ML training, SQLite storage, Colab, no redistribution). Not sent; the owner decides — #128 |
| `2026-11-28-dukascopy-terms.md` | SNAPSHOT | Dukascopy website terms read for historical data: downloads licensed "ONLY" for personal, non-commercial use; no database construction; no redistribution; automated access needs written consent. Model training for personal trading is not addressed; the owner decides. Nothing downloaded — #128 |
| `2026-11-29-m04-v1-viability-rerun.md` (+ `m04-v1-viability/viability-hd-xau-v2-273db3b.md`) | SNAPSHOT | Protocol v1 §6 pre-run viability rerun from reviewed code (main 273db3b, Colab). **Non-viable**, identical to the provisional run: median stressed cost/d 0.52/0.42/0.35/0.26 at k = 1/1.25/1.5/2 against 0.10. v1 did not meet its targets; v2 options are proposals only. Derived statistics only. #132 |
| `2026-11-28-m04-quant-upgrade-proposals.md` | SNAPSHOT | Five external model-upgrade proposals (cross-market, meta-labeling, volatility model, weighting/horizon, Shadow data), each evaluated as an ablation arm under one protocol budget. Found that EV and the labels must price the same symmetric ATR_M15 event. Rejected any M06 model input as an owner decision. #120 |
| `2026-11-28-m04-dataset-training-plan.md` | SNAPSHOT | M04 training plan, reviewed against the master plan and the code: triple-barrier per direction (meta-labeling later), one stationary transform path for train and inference, Dukascopy backfill through the same recorder, embargo, a holdout locked before training, and no LLM re-interpretation of past news. All numbers `[PROPOSED]`; nothing trained — #48 |
| `2026-11-27-m03-llm-provider-opencode-go.md` (+ `m03-llm-eval/`) | SNAPSHOT | OpenCode Go endpoint/allowance, external benchmarks, M03 model benchmark v1 + v2 (191 graded cases, blind second labels, end-to-end through M05); recommends `qwen3.8-flash` (fallback `deepseek-v4.1-flash`) — #97, PRD #98 |
