# 0002 — Agent certification of the M04 training protocol (Shadow/Demo only)

- **Status:** Accepted 2026-11-29, on the owner's instruction quoted under Context (the owner typed it in the Claude Code session the agent runs in, https://claude.ai/code/session_01CwrtSEWF5F4Fxayqbo3hXu; the agent transcribed it on PRD #120: https://github.com/Slow-Inc/OrionFX/issues/120#issuecomment-7246692811). **The record is that transcription; there is no owner-authored GitHub artifact.** That is why the delegation stays narrow (no Live, no real money, no `CERTIFIERS`), why every value it certifies is auditable, and why the owner can revoke it at any time. The agent reads this later, explicit instruction as superseding the owner's earlier condition that the agent not merge #171; the instruction itself does not name #171 or this ADR. The #120 comment was posted by the agent through the owner's `gh` account, so its author field is not evidence of owner authorship. It was Proposed in PR #171. The first protocol drafted under it, v1, is NON-VIABLE at its pre-run step (`docs/research/2026-11-29-m04-v1-viability-rerun.md`), so it was never hashed.
- **Area:** M04 training loop, X02 readiness, M07 model lifecycle
- **Relation to ADR 0001:** **in force today**, this ADR delegates certification of the M04 **protocol versions that research claims are judged under** (targets, gates, holdout rule, budget, regime rule, labels and horizons within OD-07). It does **not** change who certifies the policy a promotion runs under: in every operative path, the owner remains that certifier (`CERTIFIERS`, Decision 2). ADR 0001's Shadow/Demo certifier would change only after an owner decision on `CERTIFIERS` (#174), so that part is a **prospective** amendment and is not operative. ADR 0001 is not edited.

## Context

- **ADR 0001.** It lets a system actor promote and roll back models in Shadow and Demo, but only under a policy the **owner** has certified. Any change to the policy is a new version that "needs the owner again".
- **The owner's delegation.** On **2026-11-28** the owner delegated that certification to the agent, in these words:

  > "ไม่ต้องถามผม ให้ทำการพิจารณาอย่างเข้มข้นแล้วเริ่ม loop training ได้เลย"
  >
  > In English: "Don't ask me. Deliberate rigorously, then start the training loop."

  On **2026-11-29** the owner restated it, and this is the act that accepts this ADR:

  > "...จากนั้นเริ่ม loop training แบบ afkไม่ต้องหยุดถามเป้าหมาย ให้ research(...) แล้วตั้งเป้าหมายเองกับ advisor จากนั้น เริ่มได้เลย โดยเป้าหมายต้องทำให้ model ที่ออกมาสามารถใช้งานได้จริง ครอบคลุมสภาพตลาดให้มากที่สุดตามแผน"
  >
  > In English: "...then start the training loop AFK without stopping to ask about the targets; research, then set the targets yourself with the advisor, and start. The targets must make the resulting model usable in practice and cover as many market conditions as the plan allows."

- **What the master plan allows.** Master plan OD-07 leaves "forecast horizons/labels, training windows, strategy entry/exit rules, model readiness metrics and thresholds" to **model certification** (`docs/plans/master_planV1.1.md:955`). So these values are certifiable, not [LOCKED].
- **What the code mints.**
  - A READY verdict from `EvidenceStore.evaluate` issues an `x02:live-qualification:<hash>` ref (`EvidenceStore._issue`, `backend/app/validation/evidence.py:257`, called from `evaluate` at :255; an uncertified policy gives `POLICY_UNCERTIFIED` at :152).
  - `ModelLifecycle` needs such a ref for a LIVE promotion (`ModelLifecycle.promote`, `backend/app/learning/lifecycle.py:391`, the `Mode.LIVE` branch).
  - The owner may approve any mode. `SYSTEM_ACTOR` may approve only SHADOW/DEMO (`_require_approver`, `lifecycle.py:201`), and only through `Autonomy` under a protocol whose certifier is in `CERTIFIERS` (`backend/app/learning/autonomy.py:97`, refused in `PromotionPolicy.from_protocol` at :207), which holds the owner alone.
  - `DEFAULT_POLICY` (`evidence.py`) is uncertified.

## Decision

1. **Scope of the delegation.** The agent certifies the M04 protocol values that **research claims for Shadow/Demo are judged under**:
   - targets and gates;
   - the holdout rule;
   - the iteration budget;
   - the regime rule;
   - labels and horizons within OD-07;
   - the Shadow/Demo readiness threshold **values** written into a protocol. They drive no promotion: a promotion needs a certifier in `CERTIFIERS`, which stays the owner (Decision 2, #174).
2. **Narrower reading: Live stays with the owner.** Anything that mints live qualification stays owner-only:
   - an `x02:live-qualification:` ref;
   - a certified `ReadinessPolicy` for Live;
   - Live thresholds and stage durations (OD-08);
   - any real-money decision.

   A protocol certified under this ADR is therefore never saved as a certified `ReadinessPolicy`.

   **Consequence for Shadow/Demo promotion: no readiness verdict path exists for it yet.** `EvidenceStore.evaluate` returns NOT_READY under an uncertified policy (`POLICY_UNCERTIFIED` in `_reasons`) and issues its qualification only on READY (`_issue`), and the only certified policy it knows mints an `x02:live-qualification:` ref. So the delegated Shadow/Demo thresholds have no verdict path today. A path that never mints a live-qualification ref is still to build: a Shadow/Demo mode on `ReadinessPolicy`, or a separate Shadow/Demo qualification ref. That code change goes through the risk-path review like any other. #133 merged the loop (`app/learning/autonomy.py`) with readiness as a `ClaimLedger` port. The ledger wiring and the Shadow/Demo readiness verdict are not built, and `CERTIFIERS` is owner-only, so nothing promotes: the loop trains, evaluates and reports.

   **`CERTIFIERS` is not delegated.** A protocol certified under this ADR is refused by `Autonomy` (`PROTOCOL_UNCERTIFIED`): it governs the research claim, not promotion. Widening `CERTIFIERS` is an owner decision (#174) and is not delegated here. This is also stated in the acceptance record on #120.
3. **Rules the agent must follow:**
   - every certified value rests on research **plus an advisor review**;
   - every certified value carries the line "certified by agent under owner delegation, 2026-11-28" and a rationale (its source or derivation);
   - **a target is never lowered after its results are seen**;
   - a change after the hash is a **new protocol version with a stated reason**;
   - a version after a failure is judged only on data nobody read under the failed version.
4. **Revocation.** The owner may revoke or narrow the delegation at any time. Until then, the agent certifies protocol versions for Shadow/Demo research claims. Promotion under ADR 0001 still needs a certifier in `CERTIFIERS` (the owner).

## Alternatives considered

- **The owner certifies every version (ADR 0001 as written).** Rejected by the owner: it blocks the unattended loop the owner asked for.
- **Delegate everything, including Live qualification.** Rejected:
  - it contradicts VAL-05 and AT-24 (Live needs manual approval);
  - the code would mint `x02:live-qualification:` refs from agent-certified thresholds.
- **Delegate without rules.** Rejected: without "never lower a target after results" and versioning, delegated certification could move goalposts silently.

## Consequences

- **Docs.** `CLAUDE.md` ("Training-loop research autonomy") and `docs/agents/training-loop.md` (§6, §8, §9 and §12) state the delegation and its limits. The protocol v1 draft carries the certification line and a rationale for each value.
- **Code.** The delegation itself needs no code change. Promotion would need the Shadow/Demo readiness path in Decision 2, the ledger wiring, and an owner decision on `CERTIFIERS` (#174).
  - The ADR 0001 system actor and its four refusal tests still apply.
  - "Certified policy" in that work means one certified by a member of `CERTIFIERS` (the owner today, #174), not a protocol certified under this ADR.
  - `DEFAULT_POLICY` stays uncertified for Live.
- **Audit.** Every certified protocol version records its certifier ("agent under owner delegation, 2026-11-28", the date of the delegation), its hash, and its research and advisor evidence.
- **Risk.** The agent both runs the research and certifies the goalposts. The rules in Decision 3 are the guard: pre-registration before data, no lowering after results, a counted budget, and a single-use holdout. They make that dual role auditable, but not independent. That residual risk is why Live stays owner-only.

---

## ภาษาไทย

**สถานะ:** Accepted เมื่อ 2026-11-29 ตามคำสั่งของ owner ที่ยกมาในส่วนบริบท owner พิมพ์คำสั่งนี้ใน session ของ Claude Code ที่ agent ทำงานอยู่ แล้ว agent ถอดข้อความไปบันทึกไว้ใน PRD #120 **หลักฐานคือข้อความที่ถอดมานั้น ไม่มีหลักฐานบน GitHub ที่ owner เขียนเอง** การมอบอำนาจจึงจำกัดไว้แคบ (ไม่รวม Live, เงินจริง และ `CERTIFIERS`) ทุกค่าที่รับรองตรวจสอบย้อนหลังได้ และ owner ถอนได้ทุกเมื่อ agent ตีความว่าคำสั่งที่ชัดเจนและมาทีหลังนี้แทนเงื่อนไขเดิมของ owner ที่ห้าม agent merge #171 เอง ทั้งที่ตัวคำสั่งไม่ได้เอ่ยถึง #171 หรือ ADR นี้ คอมเมนต์ใน #120 โพสต์โดย agent ผ่านบัญชี `gh` ของ owner ช่องผู้เขียนจึงไม่ใช่หลักฐานว่า owner เขียนเอง เดิม ADR นี้เสนอไว้ใน PR #171 ส่วน protocol v1 ซึ่งเป็นตัวแรกที่ร่างภายใต้ ADR นี้ไม่ผ่านขั้น viability ก่อนรัน จึงไม่เคยถูก hash

**ความสัมพันธ์กับ ADR 0001:** ส่วนที่**มีผลวันนี้**คือการมอบอำนาจรับรอง protocol version ที่ใช้ตัดสิน claim จากงาน research (เป้า, gate, กฎ holdout, budget, กฎ regime, label และ horizon ภายใต้ OD-07) ADR นี้**ไม่ได้**เปลี่ยนผู้รับรอง policy ที่ใช้ promote ในทุกเส้นทางที่มีผลจริง ผู้รับรองยังเป็น owner (`CERTIFIERS`, ข้อ 2) ผู้รับรอง Shadow/Demo ตาม ADR 0001 จะเปลี่ยนก็ต่อเมื่อ owner ตัดสินใจเรื่อง `CERTIFIERS` (#174) ส่วนนี้จึงเป็นการแก้ไขที่มีผลในอนาคตและยังไม่มีผล และไม่ได้แก้ตัว ADR 0001

**บริบท:**
- ADR 0001 ให้ system actor promote และ rollback model ใน Shadow/Demo ได้ แต่ต้องอยู่ภายใต้ policy ที่ **owner** รับรอง และถ้ามี version ใหม่ต้องให้ owner รับรองอีกครั้ง
- วันที่ **2026-11-28** owner มอบอำนาจการรับรองนี้ให้ agent ด้วยคำว่า "ไม่ต้องถามผม ให้ทำการพิจารณาอย่างเข้มข้นแล้วเริ่ม loop training ได้เลย"
- วันที่ **2026-11-29** owner ย้ำอีกครั้งให้ตั้งเป้าเองร่วมกับ advisor และเริ่ม loop แบบ AFK โดยไม่ต้องหยุดถาม คำสั่งนี้คือสิ่งที่ทำให้ ADR นี้เป็น Accepted
- master plan OD-07 กำหนดให้ horizon, label, ช่วงข้อมูลเทรน และเกณฑ์ readiness ของ model เป็นเรื่องของ model certification จึงไม่ใช่ค่า [LOCKED]
- ในโค้ด ผล READY จาก `EvidenceStore.evaluate` จะออก ref `x02:live-qualification:` และ ref นี้ใช้ promote ขึ้น LIVE

**การตัดสินใจ:**
1. **ขอบเขต:** agent รับรองค่าของ protocol M04 ที่ใช้**ตัดสิน claim จากงาน research สำหรับ Shadow/Demo** ได้แก่
   - เป้าและ gate
   - กฎ holdout
   - budget
   - กฎ regime
   - label และ horizon ภายใต้ OD-07
   - ค่าเกณฑ์ readiness ของ Shadow/Demo ที่เขียนไว้ใน protocol ซึ่งไม่ทำให้มีการ promote ใดๆ เพราะการ promote ต้องมีผู้รับรองใน `CERTIFIERS` ซึ่งยังเป็น owner (ข้อ 2, #174)
2. **อ่านแบบแคบ:** ทุกอย่างที่ออก live qualification ยังเป็นของ owner ได้แก่
   - ref `x02:live-qualification:`
   - `ReadinessPolicy` ที่รับรองสำหรับ Live
   - เกณฑ์ Live (OD-08)
   - การตัดสินใจเรื่องเงินจริงทั้งหมด

   protocol ที่ agent รับรองจึงไม่ถูกบันทึกเป็น `ReadinessPolicy` ที่รับรองแล้ว

   **ผลต่อการ promote ขึ้น Shadow/Demo: ตอนนี้ยังไม่มีเส้นทางให้ verdict ของ readiness สำหรับ Shadow/Demo** `EvidenceStore.evaluate` คืน NOT_READY เมื่อ policy ยังไม่ถูกรับรอง (`POLICY_UNCERTIFIED` ใน `_reasons`) และออก qualification ก็ต่อเมื่อได้ READY เท่านั้น (`_issue`) ส่วน policy ที่รับรองแล้วตัวเดียวที่มันรู้จักจะออก ref แบบ `x02:live-qualification:` เกณฑ์ Shadow/Demo ที่มอบให้จึงยังไม่มีทางได้ verdict ยังต้องสร้างเส้นทางที่ไม่ออก ref แบบ live-qualification เลย โดยเป็นโหมด Shadow/Demo บน `ReadinessPolicy` หรือ ref สำหรับ Shadow/Demo แยกต่างหาก และการแก้โค้ดนี้ต้องผ่านรีวิว risk path ตามปกติ #133 merge ตัว loop (`app/learning/autonomy.py`) แล้ว โดย readiness เป็นแค่ port ของ `ClaimLedger` ยังไม่ได้ต่อสาย ledger ยังไม่มี verdict readiness สำหรับ Shadow/Demo และ `CERTIFIERS` มีแค่ owner จึงไม่มีอะไรถูก promote ตัว loop ทำได้แค่ train ประเมิน และรายงานผล

   **`CERTIFIERS` ไม่ได้มอบให้** protocol ที่ agent รับรองภายใต้ ADR นี้จะถูก `Autonomy` ปฏิเสธ (`PROTOCOL_UNCERTIFIED`) มันใช้กับ claim ของงาน research ไม่ใช่กับการ promote การขยาย `CERTIFIERS` เป็นการตัดสินใจของ owner (#174) และไม่ได้มอบไว้ใน ADR นี้
3. **กติกา:**
   - ทุกค่าต้องมาจาก research และผ่านการทบทวนโดย advisor
   - ทุกค่าต้องมีบรรทัด "certified by agent under owner delegation, 2026-11-28" พร้อมเหตุผล (ที่มาหรือวิธีคำนวณ)
   - ห้ามลดเป้าหลังเห็นผล
   - ถ้าแก้หลัง hash ต้องออก version ใหม่และระบุเหตุผล
   - version ที่ออกหลังจากล้มเหลวต้องตัดสินบนข้อมูลที่ยังไม่มีใครอ่านภายใต้ version ก่อนหน้า
4. owner ถอนหรือจำกัดการมอบอำนาจได้ทุกเมื่อ ระหว่างนี้ agent รับรอง protocol version สำหรับ claim ของงาน research ใน Shadow/Demo ส่วนการ promote ตาม ADR 0001 ยังต้องมีผู้รับรองที่อยู่ใน `CERTIFIERS` (owner)

**ทางเลือกที่ไม่เลือก:**
- **owner รับรองทุก version:** ทำให้ loop ทำงานเองไม่ได้
- **มอบรวมถึง Live:** ขัดกับ VAL-05/AT-24 และโค้ดจะออก live qualification จากเกณฑ์ที่ agent รับรองเอง
- **มอบโดยไม่มีกติกา:** เป้าอาจถูกเลื่อนได้โดยไม่มีใครเห็น

**ผลที่ตามมา:**
- ตัวการมอบอำนาจเองไม่ต้องแก้โค้ด ส่วนการ promote ต้องมีเส้นทาง readiness สำหรับ Shadow/Demo ตามข้อ 2, การต่อสาย ledger และการตัดสินใจของ owner เรื่อง `CERTIFIERS` (#174)
- `DEFAULT_POLICY` ยังไม่ถูกรับรองสำหรับ Live
- ทุก protocol version บันทึกผู้รับรอง, hash และหลักฐาน
- **ความเสี่ยงที่เหลือ:** agent เป็นทั้งผู้วิจัยและผู้กำหนดเป้า กติกาในข้อ 3 ทำให้ตรวจสอบย้อนหลังได้ แต่ไม่ได้ทำให้เป็นอิสระต่อกัน Live จึงยังเป็นของ owner
