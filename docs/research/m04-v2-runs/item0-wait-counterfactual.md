# v3 proposal item 0: the counterfactual WAIT check (uncounted exploration)

- **Status:** SNAPSHOT (2026-11-29). This is exploration on development data. It is never counted and is not a claim, and it informs the v3 design only (v3 proposal §1, option A).
- **Question, declared in the v3 proposal §3 item 0:** would WAIT on B0's own P(FLAT), or on the causal hour-of-day prior, skip trades that lose more than the ones it keeps? **Both rules were run.**
- **What ran:** `wait_counterfactual.py` on B0's counted result under protocol v2 (hash `f5e211db…`, main `b703ebe`).
  - **Data:** the counted export `sha256:e8cc4ed4…` (`hd-xau-v5`).
  - **Inputs, not committed:** the full result (sha256 `6384786c…`, with `ev_proxy.trade_list`) and the scored rows (sha256 `3054981b…`). Both sha256 values are in `verdicts.json`.
  - **Checks:** the script refuses a duplicate `as_of` (none) and any unmatched trade (none).
- **Sample:**
  - **B0 rule:** all 3,389 out-of-sample walk-forward proxy trades of B0, over the 20 scored windows (2013-07 → 2023-06-19).
  - **Hour-prior rule:** 3,218 of those trades. The 171 in the first scored window have no earlier window to take the prior from.
- **Who ran and verified it:** the agent, 2026-11-29. The committed script prints the numbers below from the two inputs, and their sha256 values match `verdicts.json`.

**WAIT on B0's P(FLAT)**

| Quartile | n | P(FLAT) range | mean P&L per trade | win rate |
|---|---|---|---|---|
| Q1 (low) | 847 | 0.0614–0.2271 | −1.050 | 0.46 |
| Q2 | 847 | 0.2272–0.3464 | −1.049 | 0.47 |
| Q3 | 847 | 0.3466–0.5046 | −1.218 | 0.45 |
| Q4 (high) | 848 | 0.5046–0.9080 | −0.660 | 0.44 |

Skipping Q4 leaves a kept mean of −1.106 per trade (overall −0.994).

**WAIT on the causal hour prior's P(FLAT)**

| Quartile | n | P(FLAT) range | mean P&L per trade | win rate |
|---|---|---|---|---|
| Q1 (low) | 804 | 0.1356–0.2623 | −0.969 | 0.47 |
| Q2 | 804 | 0.2623–0.3686 | −0.872 | 0.47 |
| Q3 | 804 | 0.3686–0.5637 | −1.273 | 0.45 |
| Q4 (high) | 806 | 0.5637–0.8408 | −0.871 | 0.41 |

Skipping Q4 leaves a kept mean of −1.038 per trade (overall −0.996).

**Reading: the answer is no, for both rules.**
- **Every quartile is net-negative under both rules,** from −0.66 to −1.27 per trade against a stressed cost of 1.07.
- **The high-P(FLAT) quartile is never the worst.** Under B0's P(FLAT) it is the least-losing, because its moves are smaller, not because it wins more often. So WAIT when P(FLAT) is high skips some of the less-bad trades, and leaves the kept trades worse per trade under both rules.
- **No quartile is profitable,** so no WAIT threshold on either predictor creates an edge.

This sets item 1's economic baseline: a dedicated FLAT model must make the kept trades profitable, not merely fewer. Item 1 remains to be tested under option A.

---

**ภาษาไทย:** การสำรวจที่ไม่นับผล บนข้อมูล development ตอบคำถามของข้อ 0 ที่ประกาศไว้ในข้อเสนอ v3 §3 โดยรันทั้งสองกฎ
- **WAIT ตาม P(FLAT) ของ B0:** 3,389 เทรด ทุก quartile ขาดทุน (−0.66 ถึง −1.22 ต่อเทรด) ถ้าข้าม Q4 เทรดที่เหลือขาดทุนเฉลี่ย −1.106
- **WAIT ตาม P(FLAT) จาก prior ตามชั่วโมงแบบ causal:** 3,218 เทรด ไม่รวม 171 เทรดในหน้าต่างแรกที่ยังไม่มีหน้าต่างก่อนหน้า ทุก quartile ขาดทุน (−0.87 ถึง −1.27 ต่อเทรด) ถ้าข้าม Q4 เทรดที่เหลือขาดทุนเฉลี่ย −1.038

**คำตอบคือไม่ ทั้งสองกฎ** ไม่มี quartile ใดทำกำไร quartile ที่ P(FLAT) สูงไม่เคยเป็นกลุ่มที่แย่ที่สุด การ WAIT เมื่อ P(FLAT) สูงจึงทำให้เทรดที่เหลือแย่ลงต่อเทรดภายใต้ทั้งสองกฎ ไม่มีเกณฑ์ WAIT ใดบน predictor ทั้งสองตัวที่สร้าง edge ได้

ผลนี้คือ baseline ด้านเศรษฐกิจของข้อ 1 โมเดล FLAT โดยเฉพาะต้องทำให้เทรดที่เหลือมีกำไร ไม่ใช่แค่ทำให้จำนวนเทรดน้อยลง ข้อ 1 ยังต้องทดสอบภายใต้ทาง A

สคริปต์ปฏิเสธ `as_of` ที่ซ้ำ (ไม่พบเลย) และเทรดที่จับคู่ไม่ได้ (ไม่พบเลย) และทำซ้ำตัวเลขเหล่านี้ได้จาก input สองไฟล์ที่ sha256 ตรงกับ `verdicts.json` ผู้รันและผู้ตรวจคือ agent วันที่ 2026-11-29
