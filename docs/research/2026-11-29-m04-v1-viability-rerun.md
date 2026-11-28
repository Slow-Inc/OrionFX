# Protocol v1 pre-run viability, rerun from reviewed code: NON-VIABLE

- **Status:** SNAPSHOT (2026-11-29). Price and label statistics only: no model was trained or scored, and every price, label and cost statistic below stops at the seal (2023-11-28).
- **Seal disclosure.** The importer fetches whole calendar years and stores everything by design (`scripts/histdata_import.py:16`: the seal limits what may be read afterwards). So the throwaway Colab DB also held 2023-11-28 → 2023-12-31, the first month of the unread slice. The import report's three counts (M5 rows, in closed slots, unexpected gaps) are computed over the whole import, so they include that month. They are data-quality counts, not prices, returns, labels or costs, and no other statistic read those bars. The owner decides whether this exposure matters for the unread slice. Limiting the import audit to the seal is a follow-up (#178).
- **Pre-declared** on #132 before launch: https://github.com/Slow-Inc/OrionFX/issues/132#issuecomment-7246024741 (created 2026-11-28T21:26:50Z and never edited: its `updated_at` equals `created_at`). Protocol v1 itself is not hashed yet: the record sits in PR #171, pending the owner. So this is a pre-run viability result under the draft rule, not a claim under a hashed protocol.
- **Parent:** #132 (protocol v1), PRD #120. The protocol draft is in PR #171; ADR 0002 was Accepted on 2026-11-29 (record on #120; PR #184).

## What ran

| Item | Value |
|---|---|
| Code | main `273db3b`. #128's sources, seal and viability are reviewed and merged (#170); the code went up as a manual archive of `backend`, `scripts`, `pyproject.toml` and `uv.lock`, plus `migrations` in a second upload. It was not the reviewed #134 bundle (that one holds only `backend/app`, `pyproject.toml` and `uv.lock`), so #134's scan and binding guarantees did not apply to this run. |
| Where | Colab CPU high-mem, session `viab`, stopped after the run. No credentials were on the VM. The balance stayed 136.05 CU. |
| Data | HistData XAUUSD M1 refetched for 2021–2023 (2021 is warm-up only), imported as `hd-xau-v2`. The import report: M5 rows 203,413, in closed slots 492, unexpected gaps 12,359, `fits=False`. A decision point must have `session.is_open(as_of)` (`viability.py:200`), so no bar in a closed slot is a decision point. The 492 is a whole-import count, including the month past the seal; bars are loaded only up to the era end (`viability.py:192,198`), so only the pre-seal part of those bars can sit inside a label's path. Their effect on the per-session medians is not measured. |
| Rule (unchanged) | Era 2022-01-01 → 2023-11-28, horizon H1, k ∈ {1.0, 1.25, 1.5, 2.0}. V1: FLAT share ≤ 60%. V2: median stressed cost/d ≤ 0.10 at `STRESSED_COST` (1.07 per oz). Pick the smallest k that passes both. Denominators: the FLAT/UP/DOWN shares are over class-labelled rows (no-label rows excluded); the cost/d median is over decision points with a positive ATR (`viability.py:212`). Both are smaller than the `rows` column. |
| Output | `m04-v1-viability/viability-hd-xau-v2-273db3b.md`: the script's markdown output, committed unchanged (sha256 `ca58e7aacea42c0f55a8d849eddddbcb84dab500f7fbc90401e55b0da000003f`). The JSON output was not kept. |

## Result

| k | FLAT share | median stressed cost/d | V1 | V2 |
|---|---|---|---|---|
| 1.0 | 29.8% | 0.5243 | pass | fail |
| 1.25 | 44.4% | 0.4195 | pass | fail |
| 1.5 | 56.9% | 0.3495 | pass | fail |
| 2.0 | 74.4% | 0.2622 | fail | fail |

**Verdict: non-viable.** No k meets V2. The cheapest session is New York (median 0.2043 at k = 2.0), which still fails the 0.10 bound by about a factor of two.

## Against the provisional run (2026-11-28, unreviewed code 749d9a7)

The provisional write-up is `docs/research/2026-11-28-m04-v1-viability-result.md` in PR #171 (branch `docs/132-protocol-v1`), not on main yet; the handoff `docs/agents/handoff/HANDOFF-2026-11-28.md` §2 on branch `docs/120-handoff-2026-11-28` (not on main) repeats its numbers.

- **Rows:** 41,647, the same.
- **Medians:** 0.5243 / 0.4195 / 0.3495 / 0.2622 against 0.52 / 0.42 / 0.35 / 0.26, the same to the provisional note's rounding.
- **No-label rate:** 25.2% overall and 46.5% in 2023, the same. The 2023 HistData gap is unchanged, because gap fill is not built (#176).

So the review and merge of #128 changed nothing in these statistics. The "provisional" caveat about unreviewed code is lifted. The 2023 data-quality caveat stands.

## What this means

- Under protocol v1's pre-registered rule, no barrier width k can be picked, so no config may run under v1. (Hashing the record still works, since it is content-only; what fails is selecting a runnable config.)
- This is v1's **terminal outcome: "did not meet its targets" at the pre-run stage.** It is an honest and valid result under PRD #120, not a failure of the process.
- At $1.07 per oz stressed cost, a symmetric H1 barrier would have to sit more than 5 ATR_M15 from entry (k ≳ 5.2) to keep cost under a tenth of the barrier. At H1, the label would then be almost all FLAT.
- **Nothing was changed after seeing the result.** The grid, V1, V2, `STRESSED_COST`, the era and the horizon are exactly as declared.

## v2: proposals only (not adopted)

Protocol v1 §12 (in PR #171) drafts these. Choosing among them is a protocol-v2 decision. Under ADR 0002 (Accepted 2026-11-29) the agent certifies a v2 under Decision 3's rules: research plus an advisor review, never lowering a target after results. Nothing here is adopted yet.

- **(a) A longer horizon** (needs a Change Request). This scales the barrier against a fixed cost.
- **(b) A Demo-measured cost** instead of the stressed bound (needs #17: an MT5 demo account).
- **(c) Session-conditional entry.** New York has the lowest cost/d in every row above.
- **(d) A volatility target as a WAIT gate** (#139). Trade only when ATR is large against the fixed cost.

Each needs its own pre-registered viability check before any config counts.
