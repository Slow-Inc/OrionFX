# v3 proposal item 0: the counterfactual WAIT check (uncounted exploration)

- **Status:** SNAPSHOT (2026-11-29). This is exploration on development data. It is never counted and is not a claim. It informs the v3 design only (v3 proposal §1, option A).
- **What ran:** `wait_counterfactual.py` on B0's counted result under protocol v2 (hash `f5e211db…`, main `b703ebe`). The data is the counted export `sha256:e8cc4ed4…` (`hd-xau-v5`). The inputs, which are not committed, are the full result (sha256 `6384786c…`, with `ev_proxy.trade_list`) and the scored rows (sha256 `3054981b…`), both listed in `verdicts.json`.
- **Sample:** all 3,389 out-of-sample walk-forward proxy trades of B0, over the 20 scored windows (2013-07 → 2023-06-19). Each trade is split by B0's own P(FLAT) at entry.
- **Who ran and verified it:** the agent, 2026-11-29. The committed script reproduces the numbers below from the two inputs, whose sha256 values match `verdicts.json`. It was first posted on #132 (comment 7259518579).

| P(FLAT) quartile | n | range | mean P&L per trade | win rate |
|---|---|---|---|---|
| Q1 (low) | 847 | 0.061–0.227 | −1.050 | 0.46 |
| Q2 | 847 | 0.227–0.346 | −1.049 | 0.47 |
| Q3 | 847 | 0.347–0.505 | −1.218 | 0.45 |
| Q4 (high) | 848 | 0.505–0.908 | −0.660 | 0.44 |

**Reading: the pre-registered question is answered no.** The question was whether the trades WAIT would skip lose more than the ones it keeps.
- **All four quartiles are net-negative.** Q1–Q3 lose about the stressed cost (1.07), and Q4 loses −0.66.
- **The high-P(FLAT) trades are the *least*-losing.** Their moves are smaller, and they do not win more often.
- **So WAIT when P(FLAT) is high skips the best of them.** The kept 2,541 trades average −1.106 against −0.660 for the skipped 848, which is worse per trade than the overall −0.994.
- **The reverse rule does no better.** Skipping the lowest quartile leaves −0.976 per trade, still a loss.

WAIT on B0's incidental P(FLAT) therefore creates no edge in either direction. This sets item 1's economic baseline: a dedicated FLAT model must make the kept trades profitable, not merely fewer. Item 1 remains to be tested under option A.

---

**ภาษาไทย:** การสำรวจที่ไม่นับผล บนข้อมูล development ใช้เทรดของ proxy ของ B0 แบบ out-of-sample ทั้ง 3,389 เทรด (protocol v2, export `e8cc4ed4…`) แบ่งตาม P(FLAT) ของ B0 ณ ตอนเข้าเทรด **คำตอบของคำถามที่ประกาศไว้ล่วงหน้าคือไม่**
- **ทุก quartile ขาดทุนสุทธิ:** Q1–Q3 ขาดทุนราวเท่ากับต้นทุน (1.07) ส่วน Q4 ขาดทุน −0.66
- **เทรดที่ P(FLAT) สูงคือกลุ่มที่ขาดทุน*น้อยที่สุด*:** เพราะราคาขยับน้อยกว่า ไม่ได้ชนะบ่อยกว่า
- **การ WAIT เมื่อ P(FLAT) สูงจึงข้ามเทรดที่ดีที่สุดทิ้ง:** เทรดที่เหลือ 2,541 เทรดขาดทุนเฉลี่ย −1.106 เทียบกับ −0.660 ของ 848 เทรดที่ข้ามไป ซึ่งแย่กว่าค่าเฉลี่ยรวม −0.994
- **กฎกลับด้านก็ไม่ดีขึ้น:** การข้าม quartile ต่ำสุดเหลือ −0.976 ต่อเทรด ยังขาดทุนอยู่

WAIT ตาม P(FLAT) ของ B0 จึงไม่สร้าง edge ไม่ว่าจะกรองทางไหน ผลนี้คือ baseline ด้านเศรษฐกิจของข้อ 1 โมเดล FLAT โดยเฉพาะต้องทำให้เทรดที่เหลือมีกำไร ไม่ใช่แค่ทำให้จำนวนเทรดน้อยลง ข้อ 1 ยังต้องทดสอบภายใต้ทาง A สคริปต์ที่ commit ไว้ทำซ้ำตัวเลขเหล่านี้ได้จาก input สองไฟล์ ซึ่ง sha256 ตรงกับ `verdicts.json` ผู้รันและผู้ตรวจคือ agent วันที่ 2026-11-29
