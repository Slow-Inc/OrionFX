# M04 protocol v2: walk-forward results, "no edge" by the pre-declared early stop

- **Status:** SNAPSHOT (2026-11-29). This is the first counted result under any M04 protocol.
- **Protocol:** v2, hash `f5e211dbe489f4ebc16fbd2420bcc922a0e5c78d6cf6d0726e089d4805006ce0` (`2026-11-29-m04-protocol-v2.md`, registered in the run log, posted on #132).
- **Code and data:**
  - **Code:** a clean worktree at main `b703ebe`.
  - **Data:** the counted export `sha256:e8cc4ed4…` (`hd-xau-v5`, 315,615 rows over 21 folds). B0 scored 205,090 of them over 20 windows.
  - **Run settings:** `--resamples 10000 --floor-resamples 1000`, seed 132, LightGBM 4.7.0.
  - **Checks:** every result's `rows_sha256` and run settings were checked before it was recorded.
- **Parent:** #132, PRD #120.
- **Errata:**
  - 2026-11-29 (#202): the wording is corrected, and a causal hour baseline is added.
  - 2026-11-29 (#203): the Thai mirror's early-stop condition reads "lower bound not above 0", as the English does.
  - 2026-11-29 (#204): the last bullet of "What this does and does not settle" called the v3 data question the owner's call. Option A is now the agent's proposed default, in effect only without an owner veto before v3's hash; the reasons and caveats are in `2026-11-29-m04-v3-proposal.md` §1.

  No number or verdict changed.

## Result

**Terminal state: "no edge".** The early stop is pre-declared in §5. It fires when B0 and #2 both have a direction-skill lower bound that is not above 0, together with an expectancy ≤ 0. Here both point estimates are negative. It fired as soon as #2 had a result. Two of the 8 counted configs were spent, plus the A/A twin. Arms #3–#6 and the reserve were not run, and the holdout stays closed. **No model under v2 is usable.**

| Run | Run log | 3-class Brier skill (LB) | Direction skill (LB) | ECE sweep / floor q50 | Trades | Expectancy $/trade | Daily P&L mean (LB) | Verdict |
|---|---|---|---|---|---|---|---|---|
| B0 (`b0.json`) | `ok` | 0.131 (0.124) | −0.0071 (−0.0132) | 0.027 / 0.015 | 3,389 | −0.99 | −1.20 (−1.51) | fail: G1b, G2b (windows 6, 8), G2c, economic |
| A/A twin (`aa.json`, seeds 6–10) | `aa` | 0.131 (0.124) | −0.0072 (−0.0132) | 0.026 / 0.015 | 3,366 | −0.97 | −1.17 (−1.47) | same as B0 |
| #2 B0 + session (`m04-v2-runs/arm2.config.json`) | `ok` | 0.131 (0.123) | −0.0114 (−0.0186) | 0.026 / 0.015 | 3,088 | −0.99 | −1.09 (−1.39) | fail: G1b, G2b (windows 6, 10, 14), G2c, economic |

- G1a passes for all three: 19 of 19 covered windows are positive, and window `"19"` is thin, as pre-declared.
- Direction skill is positive in only 5 of 20 windows for B0, and 4 of 20 for #2.
- **The A/A twin matches B0 to about 0.001 on the skill and ECE statistics.** On the trading proxy it differs more: 3,366 against 3,389 trades, expectancy −0.974 against −0.994, a 0.020 gap. That gap is larger than the B0-to-#2 expectancy gap (0.004), so on expectancy #2 cannot be told apart from B0. It does not change the verdict, because both are far below zero.

The verdicts are `app.learning.v2_gates.walk_forward_verdict` applied to each result (`m04-v2-runs/verdicts.json`). That file also holds each scored-row file's sha256 and each full result file's sha256. Those files stay on the operator's machine and are not committed: the scored rows are 65 MB each, and the full results carry per-trade price data. The committed result JSONs are the full ones with `ev_proxy.trade_list` removed; the verdicts reproduce from them. The run log holds 3 runs (B0 `ok`, B0 `aa`, arm2-session `ok`) and counts 2 configs. This is operator-attested: the run log is a local, gitignored file. The committed result files are tied to the verdicts by `m04-v2-runs/SHA256SUMS` and by `tests/unit/validation/test_protocol_v2_results.py` (#201), which reruns the verdicts from them.

## What the result means

- **The 3-class skill is time of day, not the model.** Model-free, the class frequencies by UTC hour give a Brier skill of **0.1319** when taken from every other window, against B0's **0.1313** on the same 205,090 rows. Taken causally, from earlier windows only, they give **0.1323** against B0's **0.1322** on the 194,344 rows that have an earlier window (`m04-v2-runs/hour_prior.py`, #201). B0 matches an hour-of-day prior and does not beat it, either way. So what B0 learned is when in the day a 12-hour window tends to end FLAT. The comparison does not show that it learned anything else. A volatility-only baseline was not run, so this does not say whether volatility adds to the hour. This is the loophole G1b was added to close, and it closed it.
- **No directional information.** On the 104,103 rows that resolved UP or DOWN, the model's p_up/(p_up+p_down) is slightly worse than the training prior's UP share. The session/liquidity family (#2) does not change that.
- **The loss is the cost.** The expectancy of −0.99 against a stressed cost of 1.07 per trade is a gross edge of about +0.08 per trade. In units of d it is about +0.007: a net −0.110 d (LB −0.132) plus a mean cost of 0.117 d. That is within noise of zero.

## Checks that the null is real

- **Positive control (debug run, never counted; `m04-v2-runs/positive_control.py`, logged on #132).** On the 2009 debug window (`hd-xau-v4` smoke export), `M15.rsi` was replaced by the label's direction (+1 UP, −1 DOWN, 0 FLAT) plus N(0, 1) noise. `evaluate --debug` with the smoke config then gives:
  - direction skill 0.465 (LB 0.441);
  - expectancy +1.50 per trade over 208 trades;
  - daily P&L LB +2.0.

  The same rows without the leak give direction LB −0.146 and expectancy −1.29. So the direction leg, the EV proxy and the bootstrap can see an edge when one is present.
- **Gates are code.** The verdicts come from the pinned `v2_gates`, which has #197 and #198 tests.

## Process notes, recorded for honesty

- **#2's config was not committed before its run.** `arm2.config.json` was written to the operator's scratch directory and run from there. It equals §5's definition exactly: B0 plus `session.prev_high_atr`, `session.prev_low_atr` and `session.london_ny_vol`, with B0's seeds and `min_data_in_leaf`. It is committed here unchanged.
- **The run log records were written with `m04-v2-runs/runlog_tool.py`.** It checks the rows hash and the run settings, uses the seed-free config hash, and drops non-finite metrics (none were dropped). The commit allowlist and the check that the run log exists were added after the three records were written, following a review. All three results carry `b703ebe`, the commit the allowlist names. The run log is a local SQLite file, gitignored. These JSON files are the durable copy (§5).
- **Data in this folder.** `ev_proxy.trade_list`, which holds per-trade times and bid moves, is removed from the committed results. It is derived HistData price data, and that data is not redistributed. The trade count and the full file's sha256 stay in each result. Nothing here is a price level or a bar.
- **Debug runs are not in the run log.** The run log has no debug status. The 2009 smoke run and the positive control are recorded on #132 instead, and in this doc.

## What this does and does not settle

- **It settles:** on M15 technical transforms plus `H1.log_return`, time, and the session/liquidity family, a LightGBM at these settings showed **no detectable 12-hour directional edge** on XAUUSD that survives stressed cost. This holds under v2's walk-forward gates and the EV proxy tier; the system tier (G3) never ran. The scored windows run from 2013-07 to 2023-06-19.
- **It does not settle:**
  - other information sets (cross-market, volatility models, meta-labelling, regime filters, `2026-11-28-m04-quant-upgrade-proposals.md`);
  - other horizons;
  - other model families.

  Those need a **new protocol version**. Any look at subgroups of these scored rows only generates hypotheses for it.
- **Erratum 2026-11-29 (#204):** this bullet's "owner's call" is superseded. Option A is now the agent's proposed default, in effect only without an owner veto before v3's hash (`2026-11-29-m04-v3-proposal.md` §1). The original text follows. **Owner decision before any v3 run.** v1 §8.4 said not to retrain on the same history after a failure. v2 amended that only because v1 had fitted no model. v2 has now fitted three, so whether v3 may train on 2010–2023 again is the owner's call. Until then, v3 can only be a proposal, with no runs. That proposal will carry N forward across versions, declare that v2 informed its design, and test information B0 lacks.

---

## ภาษาไทย

- **สถานะ:** SNAPSHOT (2026-11-29) ผลที่นับจริงครั้งแรกภายใต้ protocol ใดๆ ของ M04
- **ผล: "no edge"** ตามกฎ early stop ที่ประกาศไว้ก่อน (§5) B0 และ #2 มี lower bound ของ direction skill ไม่เกิน 0 (ค่าประมาณจุดติดลบทั้งคู่) และ expectancy ≤ 0 ทั้งคู่ ใช้งบไป 2 จาก 8 config บวก A/A twin ไม่ได้รัน arm #3–#6 และไม่ได้เปิด holdout **ไม่มีโมเดลใดใน v2 ที่ใช้งานได้**
- **ตัวเลขหลัก:**
  - B0: Brier skill 3 คลาส 0.131 (LB 0.124), direction skill −0.0071 (LB −0.0132), 3,389 เทรด, expectancy −0.99 ต่อเทรด
  - #2 (เพิ่ม session): direction skill −0.0114 (LB −0.0186), expectancy −0.99
  - A/A twin ตรงกับ B0 ราว 0.001 ในค่า skill และ ECE แต่ expectancy ต่างกัน 0.020 ซึ่งมากกว่าส่วนต่างระหว่าง B0 กับ #2 (0.004) ด้าน expectancy จึงแยก #2 ออกจาก B0 ไม่ได้ แต่ผลตัดสินไม่เปลี่ยน เพราะทั้งคู่ต่ำกว่าศูนย์มาก
- **ความหมาย:**
  - **skill 3 คลาสมาจากช่วงเวลาของวัน ไม่ใช่จากโมเดล** ความถี่ของ class ตามชั่วโมง UTC แบบ leave-one-window-out ที่ไม่ใช้โมเดลได้ 0.1319 ส่วน B0 ได้ 0.1313 ถ้าใช้เฉพาะหน้าต่างก่อนหน้าแบบ causal ได้ 0.1323 เทียบกับ B0 ที่ 0.1322 ทั้งสองแบบ B0 เท่ากับ prior ตามชั่วโมงและไม่ได้ดีกว่า (`hour_prior.py`, #201) โมเดลจึงเรียนรู้แค่ว่าช่วงไหนมักจบที่ FLAT ซึ่งคือช่องโหว่ที่ G1b ถูกเพิ่มเข้ามาปิด และปิดได้จริง
  - **ไม่มีข้อมูลด้านทิศทางเลย** บนแถวที่ resolve เป็น UP หรือ DOWN ค่า p_up/(p_up+p_down) ของโมเดลแย่กว่าสัดส่วน UP ใน prior ที่ใช้เทรนเล็กน้อย การเพิ่ม session (#2) ไม่ได้ช่วย
  - **ที่ขาดทุนคือต้นทุน** edge ก่อนหักต้นทุนราว +0.08 ต่อเทรด ซึ่งแทบเป็นศูนย์
- **ตรวจว่า null เป็นของจริง:** positive control (รันแบบ debug ไม่นับ) แทน `M15.rsi` ด้วยทิศทางของ label บวก noise ได้ direction LB 0.441 และ expectancy +1.50 ต่อเทรด pipeline จึงมองเห็น edge ได้เมื่อมี edge อยู่จริง (`positive_control.py` บันทึกบน #132)
- **บันทึกขั้นตอนเพื่อความโปร่งใส:**
  - config ของ #2 ไม่ได้ commit ก่อนรัน แต่ตรงกับนิยามใน §5 ทุกตัว
  - run log บันทึกด้วย `runlog_tool.py` ซึ่งตรวจ hash ของข้อมูลและ run settings ก่อนบันทึก
  - ตัด `trade_list` ออกจากผลที่ commit เพราะเป็นข้อมูลราคาที่คำนวณจาก HistData ซึ่งห้ามเผยแพร่ต่อ เก็บไว้เฉพาะจำนวนเทรดและ sha256 ของไฟล์ฉบับเต็ม
  - run แบบ debug (smoke และ positive control) ไม่อยู่ใน run log เพราะ run log ไม่มีสถานะ debug จึงบันทึกไว้บน #132 แทน
  - สิ่งที่ผลนี้ยืนยันได้คือ ไม่พบ edge ด้านทิศทางที่ตรวจจับได้ภายใต้ gate ของ v2 ในระดับ EV proxy ส่วนระดับ system (G3) ยังไม่ได้รัน
- **ขั้นต่อไป:**
  - v3 ต้องเป็น protocol version ใหม่ที่ทดสอบข้อมูลชุดอื่นซึ่ง B0 ไม่มี
  - การจะเทรนบน 2010–2023 ซ้ำหลังจาก v2 fit โมเดลไปแล้ว (v1 §8.4) **erratum 2026-11-29 (#204):** เดิมระบุว่าเป็นเรื่องที่เจ้าของต้องตัดสิน ตอนนี้ทาง A เป็นค่าเริ่มต้นที่ agent เสนอ จะมีผลก็ต่อเมื่อเจ้าของไม่ veto ก่อน hash ของ v3 เหตุผลและข้อควรระวังอยู่ใน `2026-11-29-m04-v3-proposal.md` §1
  - ระหว่างรอ v3 ทำได้แค่ proposal ยังไม่รัน
