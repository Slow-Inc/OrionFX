# M04 training protocol v3 (DRAFT, unhashed): the cross-market arm at H1×12

- **Status:** DRAFT (2026-11-30). **Not hashed. Nothing counted has run, and nothing counted runs until all three of these hold:**
  1. option A (`2026-11-29-m04-v3-proposal.md` §1) is adopted on #132. **Met 2026-12-01:** the owner delegated the decision in chat ("ถาม advisor สิ ถามผมทำไม"), and the agent and the advisor chose A. The record is agent-written and quotes the delegation (https://github.com/Slow-Inc/OrionFX/issues/132#issuecomment-7299610210); it is not the owner's own acknowledgement;
  2. the pre-hash steps in §6 are done and posted on #132;
  3. the hashed record exists.
- **Every number from data in this draft is an estimate.** It comes from an export at main `af86db5`, before #226 (#217, https://github.com/Slow-Inc/OrionFX/issues/217#issuecomment-7279874167). v3's counted data is exported again at its pinned commit (§6). No model has been trained on 2010–2023 for v3.
- **Authority and binding rules:** as v2 (`2026-11-29-m04-protocol-v2.md`, header), including ADR 0002 Decision 3's five rules copied there. In particular: **a target is never lowered after its results are seen**, and this version pre-registers a **research claim that drives no promotion.** `CERTIFIERS` stays the owner.
- **Parent:** #132, PRD #120, PRD #214, arm #141.

## 1. Why v3, and what it changes

v2 ended "no edge" (`2026-11-29-m04-protocol-v2-results.md`). B0's 3-class skill matched a causal hour-of-day prior, and its direction skill was not above 0. The proposal (§2–§3) rules out more directional variants of the same features. It names **information B0 did not have** as the open question. v3 tests one such piece of information: point-in-time silver and EUR/USD returns (PRD #214).

| Item | v2 | v3 | Reason |
|---|---|---|---|
| Question | Does B0's feature set carry a 12-hour edge? | **Do the six cross-market features add direction to B0?** | v2 answered its question: no. |
| Features | M5/M15/H1 gold transforms | B0's, plus `X.{XAGUSD,EURUSD}.{M15.log_return,H1.log_return,H1.log_return_12}` | PRD #214 decision 2, pre-declared before any data was read. |
| Feature schema | `m04.transforms.v1` | `m04.transforms.v2` for the cross arm | Derived from the features (#224). |
| Counted data | the export `e8cc4ed4…` | **the same-rows subset** whose sha256 is recorded at the hash (§2) | PRD #214 declaration 2, item 1: B0 and the cross arm are scored on the same rows. |
| Arms | B0, #2–#6, reserve | **one candidate, X1, against a comparator, B0s, plus three A/A twins.** No reserve arm (§4). | v3 asks one question, so the plan leaves no room for choosing arms after results are seen. |
| Selection | best expectancy among passing configs | **X1 is the only config that can be selected. B0s is a comparator only** (§4). | Re-testing v2's features on fewer rows is the multiple testing the proposal rules out. |
| Early stop | B0 and #2 both `no_edge` | **X1 `no_edge`** (§4) | There is one candidate. |
| Win rule | beat B0 by more than the A/A gap | **v2's rule with the floor from four seed sets of B0s's config, B0s and its three A/A twins (`aa_noise_floor`, at least 0.020), G1b LB > 0, and decided by code (`wins`)** (§4) | One seed-swap draw can put the A/A gap near 0. |
| Budget | 8 | **6 counted configs. Every best-of-N and DSR input uses the cumulative N = 2 + v3's counted configs.** The plan spends 2 (B0s and X1), so N = 4. | The proposal's header. |
| Code pin | `02abd84` | the commit after §6's steps 1–2 | The pin is taken once the code is final. |
| Train/serve skew check (#132's checklist) | not stated in v2 and not built (`docs/agents/training-loop.md`, row 6) | **not run, stated as a gap.** No live path builds a cross-schema snapshot (§4), so there is no serving vector to compare. #132's checklist lists it, so v4 states it before any holdout opening | An earlier draft listed it as carried over, which overstated v2. |
| Independent recomputation (#132's checklist) | not stated in v2 | **not run, stated as a gap.** `recompute.recheck` needs per-prediction outputs, and the walk-forward result JSON holds none | Same overstatement as above. |
| Retention against the previous version (#132's checklist) | not stated in v2 | **not run, stated as a gap.** It is not built (`training-loop.md`, "[planned]"), and no previous model exists to retain against | Same. |
| Option A precondition | "the owner affirmatively acknowledges option A" (this draft, before 2026-12-01) | **adopted under the owner's delegation, recorded agent-written on #132** (header) | The owner delegated the decision in chat. The wording was changed before the hash and says so here. |

**Everything else is carried over unchanged:**
- the label (`m07.labels.tb.v2.k550`, H1×12, d = 5.5·ATR_M15) and the decision points;
- the windows and the walk-forward layout;
- every gate in v2 §4, including the thin rule and the zero-trade, refusal and leak rules;
- the estimator settings (`--resamples 10000 --floor-resamples 1000`; anything else is not counted);
- the stressed cost;
- the holdout-opening conditions in v2 §6.

Each binds v3 as written in v2. #132's other checks are in the change table, because v2 never stated them. `app.learning.v2_gates` stays the code that applies them.

**Not in v3:**
- a longer horizon (H1×24);
- the WAIT/regime model (proposal item 1);
- meta-labelling;
- gap fill (#176);
- a subset of the cross features (silver only, for example);
- any change to `MAX_STALE` or Amendment 1.

Each would be its own version, with its own viability run.

## 2. Data

- **Gold:** `hd-xau-v5`, as in v2 §2. **Cross:** `hd-xag-v1` (`histdata-xagusd-eudst`) and `hd-eur-v1` (`histdata-eurusd-eudst`). Each clock was verified by price, per symbol (#215, #221). Silver uses the `XAUUSD_NY_1700` schedule and EUR/USD uses `FX_NY_1700`.
- **The join** is PRD #214 Amendment 1, unchanged:
  - a cross bar is read only if its `available_at` ≤ t, where t is the gold snapshot's `available_at`;
  - a symbol is fresh only if its latest M15 bar is at most 30 minutes old;
  - a timeframe counts as current only if no next bar is due by t;
  - returns run over the cross symbol's own schedule slots.

  Selecting rows on whether the cross features exist uses only information available at t.
- **Measured on the estimate:**
  - `available_at − as_of` is 0 s on all 315,615 rows;
  - the v1 export is byte-identical to v2's counted export, `e8cc4ed4…`;
  - row by row, v1 and v2x are equal as parsed JSON (every other field, `dataset_version` included) once the six `X.*` keys are removed from v2x's `features` and the `feature_schema` field is set aside (the two exports differ there by design). Checked on all 315,615 rows, with 0 mismatches;
  - the v2x export is `5ec0aa55c24c851bdaf7bd7f479c2df272feda42d9bd7edd348d53b236eb3630`.
- **The same-rows subset** (`scripts/cross_subset.py`):
  - it keeps each line's content unchanged and in order, for the rows on which all six cross features are present, and refuses any non-v2 row. It splits and re-joins on line ends, so it is byte-identical only for `\n`-terminated lines with no other line-break characters, which the export writes;
  - both arms run on this file. With no `--dataset-ref`, their `dataset_ref` is its sha256 (`scripts/walkforward.py`, #225 item 3);
  - **the subset's sha256, recorded at the hash, is the counted data.** Every counted result's `rows_sha256` must equal it before the run is recorded. As in v2, this is a manual precondition;
  - **estimate:** 302,510 of 315,615 rows (95.85%), `b17f0f1466698e5014a637b20aa9b162a21c1fdb0d7c69ab20df045b03fb7f73`. It was built with a standalone filter using the same rule, because `scripts/cross_subset.py` postdates `af86db5`.
- **Coverage per fold (estimate):**
  - scored test folds 1–19 drop 1.5–3.9% (test fold 0 is model fold 0's calibration slice and is never scored);
  - **test fold 20 (scored by model fold 19) drops 61.9%.** The root is HistData's real Feb–Jul 2023 gap, which also thins gold. In v2 that window (`"19"`) was already thin and not covered;
  - **the mechanism is only partly measured.** M15 staleness explains about a quarter of the drop. The rest is H1 keys at None, and that has not been measured. The pre-hash export reports None counts per key (§6).
- **Scope limit, stated now:** in the 2023 gap months the subset is a non-random slice: the rows where all three symbols happen to have bars. Comparing the arms on the same rows is fair, but it says little about that era.

## 3. Fold 20 under the thin rule, both outcomes stated before any n_eff is measured

The rule is v2's, applied to the subset's rows (declaration 2, item 2):
- A window is not covered when its thinned count is below `THIN_SHARE` = 0.5 of the median over the scored windows that are not data-refused.
- The n_eff is re-measured on the subset (§6). One measurement covers both arms: every subset row has all six cross features, so X1 keeps exactly the rows B0s keeps, and their thin sets are the same.

The two outcomes:
- **If window `"19"` is thin (expected):** it is not covered, as in v2. G1a's sign test runs on the covered windows, with k_F recomputed (19 covered → 14). The pooled statistics still include it.
- **If it is not thin:** it is covered, and it counts in every per-window test, including the −0.03 floor and G2(b).
- **In both cases, fold 20 gets no exception, re-weighting or exclusion.**

## 4. Arms, decision rules and budget

**Arms.** All use v2 §5's B0 trainer settings: `min_data_in_leaf` 2,000, `num_leaves` 15, `max_depth` 4, `learning_rate` 0.02, `lambda_l2` 10, 5 seeds, temperature calibration.
1. **B0s, the comparator.**
   - It is v2's B0 config run on the subset. Its seed-free `config_hash` equals v2's B0.
   - It is **counted anyway**, as a manual +1, which only makes the cumulative N more conservative. Its seed-free hash equals v2's B0, so the run log (which counts per hash) would not count it; the +1 is added by hand at every claim (below).
   - **It can never be selected, ranked, claimed or taken to the holdout.** Whatever its gates say, they are reported as context.
   - v2's B0 results are not reused, because they were scored on other rows.
2. **X1, the only candidate:** B0s plus the six cross features.
3. **Three A/A twins of B0s:** `aa` (seeds 6–10), `aa2` (seeds 11–15) and `aa3` (seeds 16–20). Each is B0s's config with other seeds, so each is logged `aa` and none is counted.

**The configs are files.** `b0s.json`, `x1.json`, `aa.json`, `aa2.json` and `aa3.json` (the exact feature order and seeds) will be committed under `docs/research/m04-protocol-v3/` in §6 step 3, and pinned by sha256 in the record before any run. **No reserve arm runs under v3.** The 4 unused budget slots stay unused, and any other arm needs a new version.

**Outcomes of X1, in order.** Every outcome is decided by code:
- outcomes 1 and 4 by `app.learning.v2_gates.no_edge` and `walk_forward_verdict`;
- outcome 2 by a pure `wins(candidate, comparator, aa, *, comparator_hash, rows_sha256)` in a new `app/learning/v3_gates.py`. It evaluates every condition of outcome 2: X1's 300 trades, the floor comparison or the fallback, and X1's G1b LB > 0. It is written test-first in §6 step 1 and pinned in step 3, with a test per rule below.

**`wins` spec.**
- **Inputs:** result JSONs for X1, B0s, and `aa`, a sequence of exactly three twins.
  - `comparator_hash` is the pinned B0s seed-free hash: `lightgbm_native.config_hash` of `LightGBMConfig.model_validate(b0s.json).as_json` without `seeds`. That is the form a result's `config` carries; the raw file omits defaults and hashes differently.
  - `rows_sha256` is the recorded subset hash, as bare hex (the result's `rows_sha256`, not the `sha256:`-prefixed `dataset_ref`).
  - The seed-free hash of a result is `config_hash` of its `config` without `seeds`.
- **Returns** a detail record: `wins` (a bool), the branch taken, the floor, and the numbers, with each seed set that fed the floor named. That record is what is posted on #132.
- **It raises when:**
  - the candidate's features are not exactly the comparator's features followed by `cross_keys()`, in that order (feature order changes the model under `feature_fraction`), or the candidate differs from the comparator in any other setting, seeds included;
  - the comparator's seed-free hash is not `comparator_hash`, or its seeds are not B0s's pinned 1–5. A twin passed as the comparator is refused this way;
  - a twin's seed-free hash is not the comparator's, or its seeds are not its pinned set (6–10, 11–15, 16–20);
  - the inputs' `rows_sha256` values differ, or differ from `rows_sha256`. This turns §2's manual precondition into code;
  - an input's `run` does not match `v2_gates.RUN_SETTINGS` on each of its keys (a real `run` also carries `seed` and `lightgbm`, as `walk_forward_verdict` checks), so a `--debug` result cannot feed the floor, or the inputs' bootstrap `run.seed` values are not all v2's 132, so X1 cannot be re-evaluated on another seed;
  - an input with ≥ 300 trades has no finite expectancy.

The inputs are the committed result JSONs. The call and its numbers are posted on #132 before any outcome is stated. The outcomes:

1. **`app.learning.v2_gates.no_edge(X1)` is true → stop.** The answer is "cross-market features add no edge at H1×12". This is a complete result.
2. **Otherwise, X1 wins against B0s only if all of the following hold** on the same rows and windows:
   - X1 has ≥ 300 trades;
   - **if B0s has ≥ 300 trades:** `claimstats.compare_to_floor(x1, b0s, floor=f, higher_is_better=True)` is `BETTER`, where x1 and b0s are the two results' `ev_proxy.expectancy` ($/trade), so a difference within the floor does not win. The floor is f = max(`aa_noise_floor` over the seed sets among B0s, aa, aa2 and aa3 (four sets, B0s included) that have ≥ 300 trades, 0.020). `aa_noise_floor` is 1.96 · √2 · the sample standard deviation of those expectancies, and it is used only when at least 2 sets qualify; otherwise f = 0.020. 0.020 is v2's measured A/A gap, so the bar is never lower than v2's. Few values give a noisy standard deviation, which is why the 0.020 minimum stays;
   - **if B0s has fewer than 300 trades, or none:** X1 needs `daily_pnl_mean.lower > 0` instead (v2 §5's fallback, in effect word for word). This is the only case without a comparison to B0s, as in v2;
   - **X1's G1b (direction-skill) lower bound > 0.**
3. **X1 is not no-edge but does not win, or wins and fails `walk_forward_verdict`** → the outcome is "no confirmed edge". Nothing else runs under v3.
4. **X1 wins and `walk_forward_verdict` is "pass"** → X1 is the **sole finalist, frozen as run**, with no tuning after the result. It is frozen for a v4. v3 stops with the holdout closed (below).

**Cumulative N:** v2 counted 2 configs (B0 and #2). Every DSR and best-of-N input under v3 uses N = 2 + v3's counted configs, which is 4 under this plan (B0s and X1). The run log counts per hash, so it would show v3 as 1 new config (X1), because B0s shares v2 B0's hash; N = 4 is set by hand at every claim, with B0s's manual +1 stated.

**Positive control** (new, standing):
- **When:** before the first counted run. It runs on the 2009 debug window, through the same Colab path, with the known edge injected into an `X.*` key, so the cross path itself is tested.
- **Data:** a cross-schema (`m04.transforms.v2`) debug export of 2009 built from `hd-xau-v5`, `hd-xag-v1` and `hd-eur-v1` (silver starts 2009-05-03, so the export starts after its warm-up). It is filtered by `scripts/cross_subset.py`. The injection is the label's direction (+1 UP, −1 DOWN, 0 FLAT) plus N(0, 1) noise, as v2's control (`m04-v2-runs/positive_control.py`). If the injected key trips `_check_leaks` (`LEAK_SKILL` 0.9 in `trainer.py`), the noise is raised until it does not, and the level used is recorded.
- **Pass:** direction-skill LB > 0 **and** proxy expectancy > 0, read directly from the result (a `--debug` result is "not counted" by design).
- **Config and folds:** X1's features (`x1.json`) and v2's positive-control fold layout, as in `positive_control.py`.
- **Fail:** the work stops and nothing is hashed. A fail is treated as a bug in the cross path, fixed before the pin, and step 6 re-runs.
- **It is logged as debugging and is never counted.**

**What a claim can reach under v3, stated now:**
- Opening the holdout needs G3, the system tier (v2 §6). The system tier cannot serve a cross-schema model (`m04.transforms.v2`). The adapter accepts that schema, but the live path builds only `m04.transforms.v1` snapshots, so the engine's `predict` refuses it (`snapshot_problem`). No live path calls `cross_snapshot`.
- **So the best possible v3 outcome is "walk-forward pass, holdout closed".** **v3 stops there.** A cross-aware system tier would change pinned files (as v2's G3 support did), so it is not an allowed change under v3. Opening the holdout for X1 is a **v4**, which carries X1 frozen as run and adds the tier as its stated change. None is planned before #17.
- Under that v4, **holdout cross data is imported only by the recorded opening step**, never before. The holdout is then filtered to the same subset rule, which shrinks the trade count by the holdout's own drop rate.
- **v4's power check cannot read that rate, so it is sized without it.** Proposed for v4, stated now: the holdout's trade estimate is cut by the highest drop rate measured on scored test folds 1–19 at the v3 hash (estimate 3.9%). Fold 20's 61.9% is excluded because it comes from HistData's real 2023 gap. **This is an assumption:** that the holdout era has no gap of that size. v4 must pre-register how it checks that without reading holdout prices or labels (a bar count, for example), before its power check. The rate measured at opening is reported. It cannot pass a power check after the fact, and a shortfall is reported as a v4 limit.

## 5. Power and the expected outcome (estimates, recomputed at hash time)

**Method (estimate; v2's FLAT 49.3% and cost/d 0.095 are assumed to hold on the subset, which §6 step 5 checks):** v2's `2026-11-29-m04-protocol-v2-calc.py` functions, with v2's n_eff figures scaled by the subset share 0.9585: pooled 4,346 → about 4,166; direction rows 2,206 → about 2,114; median per window 226.5 → about 217.
- The run used `numpy` seed 141. An independent re-run agrees to within about ±0.03.
- **Uniform scaling is an assumption.** At the hash, the measured n_eff replaces it, through a committed calc with a pinned seed and a test, as v2's has.

**G1b power** (v2's figures were 0.89 at 0.56 and 0.98 at 0.58):

| Conditional hit | 0.54 | 0.56 | 0.58 |
|---|---|---|---|
| Power | 0.60 | 0.87 | 0.98 |

**Other power figures:**
- **Selective models:** 20% of rows at a 0.60 hit gives 0.67. 10% of rows at 0.62 gives 0.54–0.56.
- **G1a sign test,** for a direction-only model: 0.61–0.63 at a 0.56 hit, and 0.90–0.91 at 0.59.

**Holdout trade estimate:**
- At N = 4, the DSR benchmark needs about 1,253 trades at a per-trade SR of 0.10, or 313 at SR 0.20.
- At N = 8 (2 + 6, a ceiling this plan cannot reach, because it runs only B0s and X1), they would be 1,557 and 389.
- The holdout holds about 1,260 trades at 2 per trading day, before the subset filter.

**Expected outcome, stated now:**
- v2's expectancy was −0.99 against a 1.07 cost, so its gross edge was near zero.
- To break even, the cross features would have to lift direction to about the 59% conditional hit of v2 §6.
- **The likeliest terminal states are "no edge" and "no confirmed edge".** Even a pass stops at "holdout closed" (§4). Each is a complete result, and none moves a target.

## 6. Steps before the hash (model-free), each posted on #132

1. **Finish #225:**
   - item 10, the doc nits;
   - item 11, the superseding note, which is §7 here;
   - **`cross_coverage.py` reports None counts per key,** not only per symbol;
   - **`wins` in `app/learning/v3_gates.py`, test-first** (§4);
   - **the positive control's injection script takes the target key as a parameter.** It is a copy of `m04-v2-runs/positive_control.py` under `docs/research/m04-protocol-v3/`, because v2's run folder stays frozen.
2. **Gold reader:**
   - Gold's `transform_from_store`, and the other `bars(limit=…)` readers, still select by `available_at` (the review of #226).
   - **Deferral proposed, with its reason posted on #225 before the pin.** A fresh import has no late backfill, so ties should not arise. **That is checked, not assumed:** this step commits a store check (`scripts/store_order_check.py`, test-first), which is pinned in step 3 and run in step 4. It runs over all three symbols and checks strict monotonicity: it must return 0 rows for (symbol, timeframe) pairs where a bar with a later `open_time` has an `available_at` ≤ that of any bar with an earlier `open_time`. A tie anywhere in the history counts, because one can straddle a `LIMIT` boundary in `bars()`. A test covers a tie in the middle. If it does not return 0 in step 4, the work stops, the reader fix lands, and the pin is taken again. Step 4's v1-hash check also stops the work if gold bytes change.
   - If the deferral is not accepted on review, the fix lands here, before the pin. Step 4 then re-checks the v1 hash.
3. **Pin the code base at main after steps 1–2.** The record (`docs/research/m04-protocol-v3/build.py`, as in v2) pins the sha256 of each of these repo paths, read at the pin commit (`git show <pin>:<path>`), not from a later working tree:
   - `backend/app/learning/`: `export.py`, `labels.py`, `trainer.py`, `walkforward.py`, `v2_gates.py`, `v3_gates.py`, `evaluation.py`;
   - `backend/app/prediction/`: `adapters/lightgbm_native.py`, `transforms.py`, `cross_market.py`;
   - `backend/app/market_data/`: `store.py`, `histdata.py`, `sources.py`;
   - `backend/app/core/bet.py` (the cost constants) and `backend/app/validation/claimstats.py`;
   - `scripts/`: `walkforward.py`, `cross_subset.py`, `cross_coverage.py`, `histdata_import.py`, `store_order_check.py`;
   - `docs/research/m04-protocol-v3/`: `measure_neff.py` (copied from v2's folder; changed only if the subset needs it), `positive_control.py`, `b0s.json`, `x1.json`, `aa.json`, `aa2.json`, `aa3.json`, and the calc with its pinned seed;
   - this document, **pinned separately, in its final form.** The code paths above are read at the step-3 pin commit. This document is read at the step-7 commit, which becomes `V3_COMMIT`. `build.py` runs at step 7, after §5 has been recomputed from steps 5–6, so neither pin is stale. A change to this document after step 7 is a new version.
4. **Re-export at the pin, on a fresh VM.**
   - **Each of these checks must hold. If any one fails, work stops and nothing is hashed** (declaration 2, item 5):
     - the v1 export's hash is `e8cc4ed4…`;
     - the store ordering query of step 2 returns 0 rows;
     - 0 rows mismatch;
     - `available_at − as_of` is 0 s on every row. Otherwise the join anchor changes, which is a code change that must come before the pin.
   - **Before the hash (step 7), on the estimate:** `scripts/cross_subset.py` is run on the existing `5ec0aa55…` file, and the result must be `b17f0f14…` (the estimate was built by a standalone filter). The result is posted on #132.
   - A "stop" before the hash means the draft is revised and the step re-run. It does not abandon v3.
   - **Expected hashes, exact:** the v2x hash is `5ec0aa55…` and the subset hash is `b17f0f14…`. **Any other hash stops the work**, whatever its cause (a fresh cross re-import, a library version, a code change).
     - Why exact: the only export-path change since `af86db5` is #226's cross reader, which picks bars by `open_time` (`newest_by_open`) instead of by `available_at`. On a store where the ordering check returns 0 rows for all three symbols, both orders pick the same bars, so the bytes cannot move. If step 2's gold-reader fix lands, the same argument covers it.
     - The v1 check covers gold bytes only; this one covers the cross bytes.
   - Then report coverage with None counts per key, build the subset with `scripts/cross_subset.py`, and record its sha256 as the counted data.
5. **Viability on the subset (model-free), then n_eff.**
   - The subset is not a uniform sample (§2), so §5's figures, which assume v2's shares, are re-derived.
   - On the subset's rows, per year and over the scored windows: the label shares (UP/DOWN/FLAT), the direction-row share, and the median stressed cost/d, by the v2 viability path (`app.validation.viability`).
   - **These are reported, not gated, and no rule moves on them.** The break-even hit of v2 §6 and §5's powers are recomputed from them.
   - Then measure n_eff on the subset once (it covers both arms, §3), record the thin windows, and recompute §5 from the measured values.
6. **Run the positive control** (§4).
7. **Hash.** First an independent review of the final draft. The hash is then posted on #132, in the research index and in the run log.

**After the hash, one kind of change is allowed:** a logged bug fix (v1 §8.1), applied to B0s, X1 and the three A/A twins alike, with an erratum on #132. Anything else is a v4. The record gets a pin test at v3's own record commit (`V3_COMMIT`, read with `git show`, as `test_protocol_v2_record.py` does for v2). Any pinned file that differs from its pin fails that test.

## 7. Supersedes v2's `ERRATA` wording (#225 item 11)

- **What v2 §5 says:** each allowed change is logged in `ERRATA` in `tests/unit/validation/test_protocol_v2_record.py`, and the test flags any pinned file that differs from its pin without an erratum.
- **What replaced it (#222):**
  - the test now reads each pinned file at v2's record commit `b703ebeff1424ab0b5e2b547d670fa23c22a1da3` (`git show`) and checks it against the frozen digest;
  - so v2's pins stay verifiable as the code moves on, and `ERRATA` was removed;
  - this was declared before the edit, on #132 (comment 7264239610).
- **What stays:** v2's own document stays frozen, and this note is the superseding record. No v2 result is affected, because v2's runs are pinned to their own commit.

## 8. What this version does not cover

- **Promotion of any kind.** A cross-schema card is refused autonomous candidacy (`CROSS_FEATURES_WITHOUT_LIVE_SOURCE`) and fails closed at `predict`. No live cross-market source exists before #17.
- **Live and real-money thresholds.**
- **Spot-feed parity with the broker.**
