---
name: reply-in-thai
description: "In OrionFX, every reply to the user is in Thai — including summaries after English tool work"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 26a3277e-796d-47a7-9572-6fc1aff61f48
  modified: 2026-11-26T20:24:51.771Z
---

> Owner: GitHub user `xenodeve` only. Not a grant for any other developer or agent.

Every message to the user is written in Thai. Only identifiers (paths, commands, labels, branch names) stay in English.

**Why:** the user asked for Thai at the start ("ตอบเป็นภาษาไทย") and then had to repeat "คุยเป็นภาษาไทยเท่านั้น" after a summary went out in English on 2026-11-27. It happened again on 2026-11-28: the session read the memory and the handoff, which both say "Reply in Thai", and still sent its first status report in English.
**How to apply:** the first reply of a session counts too, as do mid-run status lines and the end-of-turn summary. Before every prose reply, especially the first one after a long stretch of English tool output or templates, check that it is Thai.
