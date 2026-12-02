# M04 training protocol v3 (DRAFT, unhashed): the cross-market arm at H1×12

- **Status:** PROPOSED, unhashed draft (2026-11-30). **Not hashed. Nothing counted has run, and nothing counted runs until all three of these hold:**
  1. the owner affirmatively acknowledges option A on #132 (`2026-11-29-m04-v3-proposal.md` §1). Silence is not consent. **Status, 2026-12-01: open.** Asked on #132, the owner referred the question to the advisor in chat ("ถาม advisor สิ ถามผมทำไม"). The agent and the advisor chose A, recorded agent-written on #132 (comment 7299610210). That record is not the owner's acknowledgement. The precondition stays open until the owner's acknowledgement is on #132; §6 step 7 checks it first, with ADR 0002 (#184)'s state recorded;
  2. the pre-hash steps in §6 are done and posted on #132;
  3. the hashed record exists.
- **Data figures.** §2's coverage figures were first estimated from an export at main `af86db5`, before #226 (#217, https://github.com/Slow-Inc/OrionFX/issues/217#issuecomment-7279874167). The re-export at the pin (§6 step 4) reproduced them exactly. §5's figures and §4's positive-control result are measured (§6 steps 5–6). No model has been trained on 2010–2023 for v3; the only models trained for v3 are the positive control's two runs (with and without the leak), on the 2009 debug window.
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
| Win rule | beat B0 by more than the A/A gap | **v2's rule with the floor from four seed sets of B0s's config, B0s and its three A/A twins (`aa_noise_floor`, at least 0.020), G1b LB > 0, decided by the pinned `v3_gates.wins`** (§4) | One seed-swap draw can put the A/A gap near 0. |
| Budget | 8 | **6 counted configs. Every best-of-N and DSR input uses the cumulative N = 2 + v3's counted configs.** The plan spends 2 (B0s and X1), so N = 4. | The proposal's header. |
| Code pin | `02abd84` | the commit after §6's steps 1–2 | The pin is taken once the code is final. |
| Train/serve skew check (#132's checklist) | not stated in v2 and not built (`docs/agents/training-loop.md`, row 6) | **not run, stated as a gap.** No live path builds a cross-schema snapshot (§4), so there is no serving vector to compare. #132's checklist lists it, so v4 states it before any holdout opening | An earlier draft listed it as carried over, which overstated v2. |
| Independent recomputation (#132's checklist) | not stated in v2 | **not run, stated as a gap.** `recompute.recheck` needs per-prediction outputs, and the walk-forward result JSON holds none | Same overstatement as above. |
| Retention against the previous version (#132's checklist) | not stated in v2 | **not run, stated as a gap.** It is not built (`training-loop.md`, "[planned]"), and no previous model exists to retain against | Same. |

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
  - #217 reports "0 rows differ from v1 by anything other than the six cross keys" over all 315,615 rows. The check compared rows as parsed JSON with the six `X.*` keys removed and `feature_schema` set aside, since the exports differ there by design (the x217 script; the re-export repeats it, §6 step 4);
  - the v2x export is `5ec0aa55c24c851bdaf7bd7f479c2df272feda42d9bd7edd348d53b236eb3630`.
- **The same-rows subset** (`scripts/cross_subset.py`):
  - it keeps each line's content unchanged and in order, for the rows on which all six cross features are present, and refuses any non-v2 row. It splits and re-joins on line ends, so it is byte-identical only for `\n`-terminated lines with no other line-break characters, which the export writes;
  - both arms run on this file. With no `--dataset-ref`, their `dataset_ref` is `sha256:<its sha256>` (`scripts/walkforward.py`, #225 item 3), while each result's `rows_sha256` is the same hash as bare hex;
  - **the subset's sha256, recorded at the hash, is the counted data.** Every counted result's `rows_sha256` must equal it: `v3_gates` refuses any other (`check_counted`), and recording a run in the run log checks it by hand, as in v2;
  - **estimate:** 302,510 of 315,615 rows (95.85%), `b17f0f1466698e5014a637b20aa9b162a21c1fdb0d7c69ab20df045b03fb7f73`. It was built with a standalone filter using the same rule, because `scripts/cross_subset.py` postdates `af86db5`.
- **Coverage per fold (estimate):**
  - test folds 0–19 drop 1.5–3.9% (#217). Test fold 0 is model fold 0's calibration slice and is never scored; the range for scored folds 1–19 alone is measured at the re-export (§6 step 4);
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
   - It is **counted** under v3. The run log counts distinct configs per protocol hash (`RunLog.counted_configs`), and an A/A run needs its config already counted under the same protocol, so B0s is logged as v3's counted config before its twins.
   - **It can never be selected, ranked, claimed or taken to the holdout.** Whatever its gates say, they are reported as context.
   - v2's B0 results are not reused, because they were scored on other rows.
2. **X1, the only candidate:** B0s plus the six cross features.
3. **Three A/A twins of B0s:** `aa` (seeds 6–10), `aa2` (seeds 11–15) and `aa3` (seeds 16–20). Each is B0s's config with other seeds, so each is logged `aa` and none is counted.

**The configs are files.** `b0s.json`, `x1.json`, `aa.json`, `aa2.json` and `aa3.json` (the exact feature order and seeds) will be committed under `docs/research/m04-protocol-v3/` in §6 step 3, and pinned by sha256 in the record before any run. **No reserve arm runs under v3.** The 4 unused budget slots stay unused, and any other arm needs a new version.

**Outcomes of X1, in order. Every outcome is decided by code**, applied to the committed result JSONs, and the call with its numbers is posted on #132 before any outcome is stated:
- outcome 1 by `app.learning.v3_gates.stops` (`v2_gates.no_edge` on the checked X1);
- outcome 2 by `app.learning.v3_gates.wins`;
- outcomes 3 and 4 by `wins` and `app.learning.v2_gates.walk_forward_verdict`.

`v3_gates` (PRs #229 and #231) is written test-first in §6 step 1 and pinned in step 3. **The pinned code is the rule.** Its docstring lists every refusal, so it is not restated here. Both `stops` and `wins` take X1 and B0s and refuse inputs off the pre-registered configs, seeds, rows, run settings, bootstrap seed or LightGBM version; `wins` also checks the three twins. So B0s, a twin, a re-drawn X1 or a debug run cannot decide an outcome. The summary below is for reading only. `comparator_hash` is computed from `LightGBMConfig.model_validate(b0s.json).as_json` without seeds, and `rows_sha256` is the recorded subset hash. Both are pinned in the record.

1. **`stops(X1)` is true (`v2_gates.no_edge` on a counted X1 result) → stop.** The answer is "cross-market features add no edge at H1×12". This is a complete result.
2. **Otherwise, X1 wins against B0s only if all of the following hold** on the same rows and windows:
   - X1 has ≥ 300 trades;
   - **if B0s has ≥ 300 trades:** X1's expectancy beats B0s's by more than the floor f = max(`aa_noise_floor` over the seed sets among B0s, aa, aa2 and aa3 that have ≥ 300 trades, 0.020), or f = 0.020 if fewer than two qualify. 0.020 is v2's bar: its raw B0 − A/A expectancy gap (0.0201, v1's floor definition), rounded. It is a raw gap, not a band of `aa_noise_floor`'s kind (that formula on v2's B0/A/A pair gives about 0.039);
   - **if B0s has fewer than 300 trades, or none:** X1 needs `daily_pnl_mean.lower > 0` instead (v2 §5's economic fallback; v3 adds the G1b leg below in both branches). This is the only case without a comparison to B0s, as in v2;
   - **X1's G1b (direction-skill) lower bound > 0.**
3. **X1 is not no-edge but does not win, or wins and fails `walk_forward_verdict`** → the outcome is "no confirmed edge". Nothing else runs under v3.
4. **X1 wins and `walk_forward_verdict` is "pass"** → X1 is the **sole finalist, frozen as run**, with no tuning after the result. It is frozen for a v4. v3 stops with the holdout closed (below).

**Cumulative N:** v2 counted 2 configs (B0 and #2). Every DSR and best-of-N input under v3 uses N = 2 + v3's counted configs. v3's log counts B0s and X1, so N = 4 under this plan. The run log counts per protocol hash, so adding v2's 2 is done by hand at every claim. This counts B0's config twice (v2's B0 and B0s share a seed-free hash), deliberately: it only makes N more conservative.

**Positive control** (new, standing):
- **When:** before the first counted run. It runs on the 2009 debug window, through the same Colab path, with the known edge injected into an `X.*` key. It tests that the trainer and the walk-forward path read an `X.*` feature on the subset and learn from it. It does not test whether the cross values are right; that is the job of the `cross_market` tests and `cross_coverage.py`.
- **Data:** a cross-schema (`m04.transforms.v2`) debug export of 2009 built from `hd-xau-v5`, `hd-xag-v1` and `hd-eur-v1` (it starts after silver's first stored bars plus the warm-up; the date is recorded with the result). It is filtered by `scripts/cross_subset.py`, then `docs/research/m04-protocol-v3/positive_control.py` (PR #232) injects the label's direction (+1 UP, −1 DOWN, 0 FLAT) plus N(0, σ) noise, σ = 1 to start, as v2's control. The script refuses non-subset rows and a run that injects nothing. If the injected key trips `_check_leaks` (`LEAK_SKILL` 0.9 in `trainer.py`), the noise is raised until it does not, and the level used is recorded.
- **Pass:** direction-skill LB > 0 **and** proxy expectancy > 0, read directly from the result (a `--debug` result is "not counted" by design).
- **Config and folds:** `x1_debug.json`, committed and pinned with the other configs: X1's features with the smoke trainer settings of v2's control (`min_data_in_leaf` 50, 300 rounds, seeds 1–2). The folds are the debug export's own layout, as in v2's control.
- **Fail:** the work stops and nothing is hashed. A fail is treated as a bug: the fix lands, the step-3 pin is taken again, and steps 4–6 re-run.
- **It is logged as debugging and is never counted.**
- **Ran 2026-12-02 (§6 step 6): pass.** On the step-4 VM, from the re-taken pin `8a91d42` (the result files record `"commit": "unpinned"`, `walkforward.py`'s default under `--debug`; the pin, the row counts and the first row date rest on the #132 post):
  - **Export:** `export_dataset` on `hd-xau-v5` with `cross_versions` `{"XAGUSD": "hd-xag-v1", "EURUSD": "hd-eur-v1"}`, window 2009-01-01 → 2010-01-01, 120-day train, 45-day test, embargo 12 h, 1-day holdout, k 5.5, H1×12, transforms on, no session; `sha256:4ae6bc08…`, 17,792 rows, 5 folds.
  - **Subset:** `cross_subset.py` kept 14,193 of 17,792 rows (79.8%), `sha256:a972a8d8…`. The first kept row is 2009-05-04T11:00Z, after silver's first bars and the warm-up.
  - **Injection:** `positive_control.py --key X.XAGUSD.H1.log_return --sigma 1.0 --seed 7`, output `sha256:11b90cb1…`. The leak check did not trip at σ 1, so σ was not raised.
  - **Scoring:** `walkforward.py evaluate --config x1_debug.json --resamples 2000 --floor-resamples 200 --debug`. 3 windows were scored: fold 0 had no labelled train row and fold 4 has no next fold. v2's control scored 4.
  - **With the leak** (`control/leak-s1.0.json`): direction skill 0.402, **LB 0.307 > 0**; 201 trades, **expectancy +1.78 > 0**; daily P&L LB +1.59.
  - **Same rows without it** (`control/noleak.json`): direction skill −0.062, LB −0.118; 165 trades, expectancy −0.42.

**What a claim can reach under v3, stated now:**
- Opening the holdout needs G3, the system tier (v2 §6). The system tier cannot serve a cross-schema model (`m04.transforms.v2`). The adapter accepts that schema, but the live path builds only `m04.transforms.v1` snapshots, so the engine's `predict` refuses it (`snapshot_problem`). No live path calls `cross_snapshot`. The adapter also refuses X1's `k550` label (`lightgbm_native.py`: the label must be `LABEL_VERSION`, `m07.labels.tb.v2`), as it refused v2's.
- **So the best possible v3 outcome is "walk-forward pass, holdout closed".** **v3 stops there.** A cross-aware system tier would change pinned files (v2 allowed G3 support as a change but never built it), so it is not an allowed change under v3. It needs both k-versioned label support and a cross snapshot. Opening the holdout for X1 is a **v4**, which carries X1 frozen as run and adds the tier as its stated change. None is planned before #17.
- Under that v4, **holdout cross data is imported only by the recorded opening step**, never before. The holdout is then filtered to the same subset rule, which shrinks the trade count by the holdout's own drop rate.
- **v4's power check cannot read that rate, so it is sized without it.** Proposed for v4, stated now: the holdout's trade estimate is cut by the highest drop rate measured on scored test folds 1–19 at the re-export (§6 step 4; the estimate over folds 0–19 is at most 3.9%). Fold 20's 61.9% is excluded because it comes from HistData's real 2023 gap. **This is an assumption:** that the holdout era has no gap of that size. v4 must pre-register how it checks that without reading holdout prices or labels (a bar count, for example), before its power check. The rate measured at opening is reported. It cannot pass a power check after the fact, and a shortfall is reported as a v4 limit.

## 5. Power and the expected outcome (recomputed from step 5's measurements)

**Method.** `docs/research/2026-12-02-m04-protocol-v3-calc.py` runs v2's calc functions unchanged (loaded from `2026-11-29-m04-protocol-v2-calc.py`) on the values measured on the subset `b17f0f14…` in §6 step 5, with v2's seed 132. `tests/unit/validation/test_protocol_v3_calc.py` ties every input to the committed measurement files and pins each printed figure. The estimate this section held before step 5, v2's figures scaled by 0.9585, is replaced, not averaged in. **Each power figure is a single-seed Monte Carlo estimate** (standard error about 0.011 at 2,000 trials and 0.015 at 1,000), so a change of 0.02 from the old estimate is within noise.

**Measured on the subset (step 5, reported, not gated):**
- **n_eff** (`neff-subset.json`, one measurement for B0s and X1, which keep the same rows in every window): median 226.5 per scored window, 4,345 pooled over 20 scored windows, window `"19"` thin, so 19 covered (k_F 14). v2 had 226.5 and 4,346 on the full export.
- **Label shares over the scored windows** (`viability-subset.json`): UP 24.9%, DOWN 25.8%, FLAT 49.3%; direction share 50.7%.
- **Median stressed cost/d over the scored windows:** 0.128. The v2x baseline (`viability-v2x.json`) gives the same shares and 0.128, so the subset filter does not change them. The filter mostly drops unlabelled rows: over the scored windows the no-label rate is 8.2% on v2x and 3.6% on the subset, and labelled rows fall only from 213,006 to 212,851.
- **Per year** (every development row, so 2010–2012 include training-only years), cost/d is above 0.10 in 2010 and 2012–2019, and at or below it in 2011 and 2020–2023. v2's 0.095 was the 2022–23 pick era only.

**G1b power** (direction leg, 2,203 rows):

| Conditional hit | 0.54 | 0.56 | 0.58 |
|---|---|---|---|
| Power | 0.58 | 0.89 | 0.98 |

**Other power figures:**
- **Selective models:** 20% of rows at a 0.60 hit gives 0.69; 10% of rows at 0.62 gives 0.58.
- **G1a sign test (14 of 19),** for a direction-only model: 0.65 at a 0.56 hit, and 0.91 at 0.59.

**Holdout trade estimate:**
- At N = 4, the DSR benchmark needs about 1,253 trades at a per-trade SR of 0.10, or 313 at SR 0.20.
- At N = 8 (a ceiling this plan cannot reach, because it runs only B0s and X1), they would be 1,557 and 389.
- The holdout holds about 1,260 trades at 2 per trading day, before the subset filter.

**Break-even, and the expected outcome, stated now:**
- **The break-even conditional hit is 62.7%** at the median labelled row's cost/d over the scored windows (0.128, FLAT 49.3%; the scored windows run 2013-07-01 → 2023-06-19). v2 §6 said about 59%, and v2's calc prints 0.594 at 0.095. The two differ in population as well as era: 0.128 is over labelled export rows in the scored windows, while 0.095 is over every store decision point in 2022–23. **Neither is measured on traded rows.** The entry rule (`d × |p_up − p_down| > 1.07`) selects on the edge as well as on d: for a weak-edge model it favours larger d, so its traded cost/d is expected to be lower than the median, while a strong model trades almost every row. P&L is linear in cost/d, so the mean over traded rows is what counts, and for right-skewed cost/d the mean is above the median. In the 2009 control, `ev_proxy.cost_in_d` was 0.137 with the leak and 0.148 without it. This is reported. No rule moves on it: outcome 2 is decided by `v3_gates.wins`, not by this number.
- v2's expectancy was −0.99 against a 1.07 cost, so its gross edge was near zero.
- At the median row's cost, the cross features would have to lift direction from about 50% to about 63% on resolved rows. The cost on traded rows depends on the model (above), so this is a guide, not a bar. G1b can detect a much smaller lift (0.89 power at 56%), so a "no confirmed edge" with G1b passing is a plausible, informative outcome.
- **The likeliest terminal states are "no edge" and "no confirmed edge".** Even a pass stops at "holdout closed" (§4). Each is a complete result, and none moves a target.

## 6. Steps before the hash (none counted; only step 6 trains a model, on the debug window), each posted on #132

1. **Finish #225:**
   - item 10, the doc nits (done, #228);
   - item 11, the superseding note, which is §7 here;
   - **`cross_coverage.py` reports None counts per key,** not only per symbol (done, #228);
   - **`stops` and `wins` in `app/learning/v3_gates.py`, test-first** (§4; done, #229, #231, with #233's boundary tests);
   - **the positive control's injection script takes the target key as a parameter** (done, #232). It is a copy of `m04-v2-runs/positive_control.py` under `docs/research/m04-protocol-v3/`, because v2's run folder stays frozen.
2. **Gold reader:**
   - Gold's `transform_from_store`, and the other `bars(limit=…)` readers, still select by `available_at` (the review of #226).
   - **Deferral proposed, with its reason posted on #225 before the pin; accepted 2026-12-01 by the agent and the advisor (#225 comment 7303296466).** A fresh import has no late backfill, so ties should not arise. **That is checked, not assumed:** this step commits a store check (`scripts/store_order_check.py`, test-first; done, #230), which is pinned in step 3 and run in step 4. It runs over all three symbols and checks strict monotonicity: it must return 0 rows for (symbol, timeframe) pairs where a bar with a later `open_time` has an `available_at` ≤ that of any bar with an earlier `open_time`. A tie anywhere in the history counts, because one can straddle a `LIMIT` boundary in `bars()`. A test covers a tie in the middle. If it does not return 0 in step 4, the work stops, the reader fix lands, and the pin is taken again. Step 4's v1-hash check also stops the work if gold bytes change.
   - (Had the deferral not been accepted, the fix would have landed here, before the pin. It was accepted.)
3. **Pin the code base at main after steps 1–2.** The digests are committed in `docs/research/m04-protocol-v3/step3_pins.py`, and a test fails CI if a pinned file changes; the pin commit (the merge of that file) is posted on #132. The record (`docs/research/m04-protocol-v3/build.py`, as in v2, step 7) copies them, read at the pin commit (`git show <pin>:<path>`), not from a later working tree. **The pinned set is computed, not listed by hand** (`docs/research/m04-protocol-v3/pin_closure.py`, itself pinned with the test that enforces it; the scan is static and refuses relative imports, `import_module`/`__import__` calls and in-repo imports outside `app.*`; the entry points are listed by hand):
   - the entry points: `scripts/walkforward.py`, `cross_subset.py`, `cross_coverage.py`, `histdata_import.py`, `store_order_check.py` and `viability.py`; `docs/research/m04-protocol-v3/positive_control.py`; and `backend/app/learning/v3_gates.py`;
   - the transitive closure of every in-repo `app.*` module they import, at any depth, with each package's `__init__.py`. This takes in, for example, `core/contracts.py` (`canonical_json` and `sha256_ref`, which `config_hash` uses), `core/enums.py`, `core/time.py`, `learning/bars.py`, `prediction/card.py`, the feature and indicator modules, `validation/splits.py` and `storage/db.py`;
   - every migration, since `migrate` builds the store;
   - the configs `b0s.json`, `x1.json`, `x1_debug.json`, `aa.json`, `aa2.json` and `aa3.json`.

   The test asserts that the pinned set equals the computed closure, so a new import into a pinned path fails CI until the pin is re-taken. An earlier hand-made list of 29 paths missed 43 imported modules (the 2026-12-01 independent review). Third-party versions are pinned through `uv.lock` and `pyproject.toml`, which are in the pin; LightGBM's, the one each result records, is also checked: `v3_gates.check_counted` refuses any result whose `run.lightgbm` is not `LIGHTGBM_VERSION` (4.7.0, the version `uv.lock` pins).

   **Pinned at step 7 instead**, because steps 5–6 produce or may change them: `measure_neff.py` (copied from v2's folder; it also refuses if B0s's and X1's per-window n_eff differ), the measured n_eff JSON (`neff-subset.json`), `subset_viability.py` with its two output JSONs (`viability-v2x.json`, the baseline, and `viability-subset.json`, each with its `rows_sha256`), the calc `docs/research/2026-12-02-m04-protocol-v3-calc.py` with its pinned seed, its test `tests/unit/validation/test_protocol_v3_calc.py`, and v2's `2026-11-29-m04-protocol-v2-calc.py`, which it executes (sha256 `cc939c08…`, v2's recorded digest, asserted by the calc's test), the positive-control results (`control/noleak.json`, `control/leak-s1.0.json`) with their run record `control/run.json` (export, subset and injection hashes, key, σ, seed), and this document in its final form. They are read at the step-7 commit, which becomes `V3_COMMIT`. `build.py` runs at step 7, after §5 has been recomputed from step 5, so no pin is stale.

   **No step-3 path may differ between the step-3 and step-7 commits** (the pin test checks this). Counted runs run from a clean worktree at `V3_COMMIT`. A change to this document after step 7 is a new version.
4. **Re-export at the pin, on a fresh VM.**
   - **Each of these checks must hold. If any one fails, work stops and nothing is hashed** (declaration 2, item 5):
     - the v1 export's hash is `e8cc4ed4…`;
     - the store ordering query of step 2 returns 0 rows;
     - 0 rows mismatch;
     - `available_at − as_of` is 0 s on every row. Otherwise the join anchor changes, which is a code change that must come before the pin.
   - **Before the hash (step 7), on the estimate:** `scripts/cross_subset.py` is run on the existing `5ec0aa55…` file, and the result must be `b17f0f14…` (the estimate was built by a standalone filter). The result is posted on #132.
   - A "stop" before the hash means the draft is revised and the step re-run. It does not abandon v3.
   - **Expected hashes, exact:** the v2x hash is `5ec0aa55…` and the subset hash is `b17f0f14…`. **Any other hash stops the work**, whatever its cause (a fresh cross re-import, a library version, a code change).
     - Why exact (checked by `git diff af86db5 <pin> -- backend/app scripts` at the re-export, posted on #132; the 2026-12-01 independent review found only docstring and comment changes besides this one): the only export-path change since `af86db5` is #226's cross reader, which picks bars by `open_time` (`newest_by_open`) instead of by `available_at`. On a store where the ordering check returns 0 rows for all three symbols, both orders pick the same bars, so the bytes cannot move. If step 2's gold-reader fix lands, the same argument covers it.
     - The v1 check covers gold bytes only; this one covers the cross bytes.
   - Then report coverage with None counts per key, build the subset with `scripts/cross_subset.py`, and record its sha256 as the counted data.
5. **Viability on the subset (model-free), then n_eff.**
   - The subset is not a uniform sample (§2), so §5's figures, which assume v2's shares, are re-derived.
   - By `docs/research/m04-protocol-v3/subset_viability.py`, run twice on the same definitions: on the full v2x export (the baseline) and on the subset, so the difference is the subset filter alone. Per year, per scored window (keyed by model fold) and pooled: the label shares (UP/DOWN/FLAT), the no-label rate, the direction-row share, and the median stressed cost/d. Its cost/d equals v2's `app.validation.viability` definition (d = k × ATR), but over labelled export rows; v2's era figures, from the store over every decision point, are context, not the baseline.
   - **These are reported, not gated, and no rule moves on them.** The break-even hit of v2 §6 and §5's powers are recomputed from them.
   - Then measure n_eff on the subset once (it covers both arms, §3), record the thin windows, and recompute §5 from the measured values.
6. **Run the positive control** (§4).
7. **Hash.**
   - **First, precondition 1 is checked** (header): the owner's acknowledgement of option A must be on #132; #184's state is recorded with the check. If it is not met, nothing is hashed and nothing counted runs.
   - Then an independent review of the final draft.
   - The hash is then posted on #132, in the research index and in the run log.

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
