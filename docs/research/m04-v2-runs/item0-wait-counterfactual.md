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

**Reading.** Every quartile loses about the stressed cost (1.07). High-P(FLAT) trades lose less because their moves are smaller, not because they win more. So WAIT on B0's incidental P(FLAT) shrinks the loss but creates no edge. This is item 1's economic baseline. Item 1 itself, a dedicated FLAT target, is a different model and remains to be tested under option A.

---

**ภาษาไทย:** การสำรวจที่ไม่นับผล บนข้อมูล development ใช้เทรดของ proxy ของ B0 แบบ out-of-sample ทั้ง 3,389 เทรด (protocol v2, export `e8cc4ed4…`) แบ่งตาม P(FLAT) ของ B0 ณ ตอนเข้าเทรด ทุก quartile ขาดทุนราวเท่ากับต้นทุน (−0.66 ถึง −1.22 ต่อเทรด อัตราชนะ 0.44–0.47) WAIT ตาม P(FLAT) ช่วยลดขาดทุนได้แต่ไม่สร้าง edge ผลนี้เป็น baseline ด้านเศรษฐกิจของข้อ 1 ส่วนข้อ 1 เองซึ่งเป็นโมเดลที่มีเป้าหมาย FLAT โดยเฉพาะ ยังต้องทดสอบภายใต้ทาง A สคริปต์ที่ commit ไว้ทำซ้ำตัวเลขเหล่านี้ได้จาก input สองไฟล์ ซึ่ง sha256 ตรงกับ `verdicts.json` ผู้รันและผู้ตรวจคือ agent วันที่ 2026-11-29
