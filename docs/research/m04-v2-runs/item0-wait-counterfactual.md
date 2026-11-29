# v3 proposal item 0: the counterfactual WAIT check (uncounted exploration)

- **Status:** SNAPSHOT (2026-11-29). This is exploration on development data. It is never counted and is not a claim, and it informs the v3 design only (v3 proposal §1, option A).
- **Question, declared in the v3 proposal §3 item 0:** would WAIT on B0's own P(FLAT), or on the causal hour-of-day prior, skip trades that lose more than the ones it keeps? **Both rules were run.**
- **What ran:** `wait_counterfactual.py` on B0's counted result under protocol v2 (hash `f5e211db…`, main `b703ebe`).
  - **Data:** the counted export `sha256:e8cc4ed4…` (`hd-xau-v5`).
  - **Inputs, not committed:** the full result (sha256 `6384786c…`, with `ev_proxy.trade_list`) and the scored rows (sha256 `3054981b…`). Both sha256 values are in `verdicts.json`.
  - **Checks:** the script prints each input's sha256, refuses a trimmed result, a duplicate `as_of` (none) and any unmatched trade (none).
  - **Ties:** the hour prior gives every trade in the same hour and fold the same P(FLAT), so quartile boundaries split ties. Tied trades keep their time order (a stable sort on P(FLAT) only). An earlier draft of this note sorted ties by P&L, which pushed worse trades into lower quartiles; its hour-prior figures (−0.969 / −0.872 / −1.273 / −0.871, kept −1.038) are withdrawn. B0's P(FLAT) has no material ties, so its figures did not change.
- **Sample:**
  - **B0 rule:** all 3,389 out-of-sample walk-forward proxy trades of B0, over the 20 scored windows (2013-07 → 2023-06-19).
  - **Hour-prior rule:** 3,218 of those trades. The other 171 have no earlier count for their hour, and the script counts them by fold: all 171 are in fold 0, the first scored window.
- **Who ran and verified it:** the agent, 2026-11-29. The committed script prints the numbers below from the two inputs, and their sha256 values match `verdicts.json`. `tests/unit/validation/test_wait_counterfactual.py` pins the script's logic on a synthetic input: the quartiles (including an uneven count), the kept mean, the causal prior (a first-window trade never sees later folds), the by-fold count and the refusals.

**WAIT on B0's P(FLAT)**

| Quartile | n | P(FLAT) range | mean P&L per trade | win rate | gross before cost | mean d |
|---|---|---|---|---|---|---|
| Q1 (low) | 847 | 0.0614–0.2271 | −1.050 | 0.46 | +0.020 | 6.41 |
| Q2 | 847 | 0.2272–0.3464 | −1.049 | 0.47 | +0.021 | 9.31 |
| Q3 | 847 | 0.3466–0.5046 | −1.218 | 0.45 | −0.148 | 13.41 |
| Q4 (high) | 848 | 0.5046–0.9080 | −0.660 | 0.44 | +0.410 | 17.02 |

Skipping Q4 leaves a kept mean of −1.106 per trade (overall −0.994).

**WAIT on the causal hour prior's P(FLAT)**

| Quartile | n | P(FLAT) range | mean P&L per trade | win rate | gross before cost | mean d |
|---|---|---|---|---|---|---|
| Q1 (low) | 804 | 0.1356–0.2623 | −0.957 | 0.48 | +0.113 | 8.84 |
| Q2 | 804 | 0.2623–0.3686 | −0.818 | 0.48 | +0.252 | 10.23 |
| Q3 | 804 | 0.3686–0.5637 | −1.289 | 0.45 | −0.219 | 12.06 |
| Q4 (high) | 806 | 0.5637–0.8408 | −0.922 | 0.41 | +0.148 | 14.88 |

Skipping Q4 leaves a kept mean of −1.021 per trade (overall −0.996).

**Reading: the answer is no, for both rules.**
- **Every quartile is net-negative under both rules,** from −0.66 to −1.29 per trade against a stressed cost of 1.07.
- **The high-P(FLAT) quartile is never the worst.** Under B0's P(FLAT) it is the least-losing. That is not a directional edge: its win rate is the lowest (0.44). Its trades carry the widest barriers (mean d 17.0, against 6.4 in Q1), so the fixed cost is a smaller share of d. Its gross per-trade P&L before cost is +0.41, against +0.02 in Q1 and Q2 and −0.15 in Q3 (the script prints both columns). So WAIT when P(FLAT) is high skips the less-bad trades, and leaves the kept trades worse per trade under both rules.
- **No quartile is profitable, and the Q4 cut finds no edge under either rule.** A finer threshold sweep inside a quartile was not run.

This sets item 1's economic baseline: a dedicated FLAT model must make the kept trades profitable, not merely fewer. Item 1 remains to be tested under option A.

---

**ภาษาไทย:** การสำรวจที่ไม่นับผล บนข้อมูล development ตอบคำถามของข้อ 0 ที่ประกาศไว้ในข้อเสนอ v3 §3 โดยรันทั้งสองกฎ
- **WAIT ตาม P(FLAT) ของ B0:** 3,389 เทรด ทุก quartile ขาดทุน (−0.66 ถึง −1.22 ต่อเทรด) ถ้าข้าม Q4 เทรดที่เหลือขาดทุนเฉลี่ย −1.106
- **WAIT ตาม P(FLAT) จาก prior ตามชั่วโมงแบบ causal:** 3,218 เทรด ไม่รวม 171 เทรดที่ไม่มีข้อมูลชั่วโมงนั้นจากหน้าต่างก่อนหน้า สคริปต์นับแยกตาม fold แล้วพบว่าทั้งหมดอยู่ใน fold 0 ซึ่งเป็นหน้าต่างแรก ทุก quartile ขาดทุน (−0.82 ถึง −1.29 ต่อเทรด) ถ้าข้าม Q4 เทรดที่เหลือขาดทุนเฉลี่ย −1.021 ค่า prior ตามชั่วโมงซ้ำกันมาก เทรดที่ค่าเท่ากันจึงเรียงตามลำดับเวลา ร่างก่อนหน้าเรียงค่าที่เท่ากันตาม P&L ซึ่งดันเทรดที่แย่กว่าไปไว้ quartile ล่าง ตัวเลขชุดเดิมนั้นจึงถูกถอนแล้ว

**คำตอบคือไม่ ทั้งสองกฎ** ไม่มี quartile ใดทำกำไร quartile ที่ P(FLAT) สูงไม่เคยเป็นกลุ่มที่แย่ที่สุด แต่นั่นไม่ใช่ edge ด้านทิศทาง เพราะอัตราชนะต่ำที่สุด (0.44) เทรดในกลุ่มนี้มี barrier กว้างที่สุด (d เฉลี่ย 17.0 เทียบกับ 6.4 ใน Q1) ต้นทุนที่คงที่จึงคิดเป็นสัดส่วนของ d น้อยกว่า การ WAIT เมื่อ P(FLAT) สูงจึงทำให้เทรดที่เหลือแย่ลงต่อเทรดภายใต้ทั้งสองกฎ การตัดที่ Q4 ไม่พบ edge ภายใต้ทั้งสองกฎ ส่วนการไล่เกณฑ์ที่ละเอียดกว่า quartile ยังไม่ได้รัน

ผลนี้คือ baseline ด้านเศรษฐกิจของข้อ 1 โมเดล FLAT โดยเฉพาะต้องทำให้เทรดที่เหลือมีกำไร ไม่ใช่แค่ทำให้จำนวนเทรดน้อยลง ข้อ 1 ยังต้องทดสอบภายใต้ทาง A

สคริปต์ปฏิเสธ `as_of` ที่ซ้ำ (ไม่พบเลย) และเทรดที่จับคู่ไม่ได้ (ไม่พบเลย) และทำซ้ำตัวเลขเหล่านี้ได้จาก input สองไฟล์ที่ sha256 ตรงกับ `verdicts.json` ผู้รันและผู้ตรวจคือ agent วันที่ 2026-11-29
