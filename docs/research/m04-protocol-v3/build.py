"""v3 §6 step 7's builder mechanics (#141). Model-free; emits no record and registers nothing.

What step 7 needs before any value is written into the hashed record:
- `step3_digests(STEP3_PIN)`: every step-3 pinned file read at the pin (`git show`), which
  must equal `step3_pins.STEP3_PINNED`;
- `no_drift(STEP3_PIN, v3_commit)`: no step-3 path may differ between the step-3 and
  step-7 commits (draft §6 step 3); a drift is refused with every path named;
- `step7_digests(v3_commit)`: the files pinned at step 7 instead (`STEP7_PATHS`), read at
  `V3_COMMIT`;
- `certification(...)`: the commit, the owner's acknowledgement of option A on #132 (draft
  precondition 1) and who certifies when, all required, none defaulted. A comment the agent
  wrote is not the owner's acknowledgement, so every #132 comment up to the last one the
  agent posted before this file, and any listed in `AGENT_WRITTEN`, is refused.

The record's values are written here at step 7, from the draft in its final form, test-first.
"""

import hashlib
import re
import runpy
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
STEP3_PIN = "8a91d42a9a84100cceaf7abffe6ee4d4dbe34e65"
"""The re-taken step-3 pin: the merge of #238 (posted on #132, comment 7331132191)."""
V3 = "docs/research/m04-protocol-v3/"
STEP7_PATHS = (
    "docs/research/2026-11-30-m04-protocol-v3-draft.md",
    "docs/research/2026-12-02-m04-protocol-v3-calc.py",
    "docs/research/2026-11-29-m04-protocol-v2-calc.py",
    "tests/unit/validation/test_protocol_v3_calc.py",
    V3 + "measure_neff.py",
    V3 + "neff-subset.json",
    V3 + "subset_viability.py",
    V3 + "viability-v2x.json",
    V3 + "viability-subset.json",
    V3 + "control/noleak.json",
    V3 + "control/leak-s1.0.json",
    V3 + "control/run.json",
)
LAST_AGENT_COMMENT = 7348225179
"""The last #132 comment the agent posted before this file. Every #132 comment up to it was
read on 2026-12-02 and none is the owner's acknowledgement (draft header, precondition 1)."""
AGENT_WRITTEN: frozenset[int] = frozenset()
"""#132 comments the agent posts after `LAST_AGENT_COMMENT`; each is added here when posted."""
_ACK = re.compile(r"https://github\.com/Slow-Inc/OrionFX/issues/132#issuecomment-(\d+)")


def _show(commit: str, path: str) -> bytes:
    got = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=ROOT, capture_output=True)
    if got.returncode:
        raise ValueError(f"cannot read {path} at {commit}: {got.stderr.decode().strip()}")
    return got.stdout


def _digests(commit: str, paths: Any) -> dict[str, str]:
    return {p: hashlib.sha256(_show(commit, p)).hexdigest() for p in paths}


def _step3_paths() -> list[str]:
    return list(runpy.run_path(str(ROOT / V3 / "step3_pins.py"))["STEP3_PINNED"])


def step3_digests(pin: str) -> dict[str, str]:
    return _digests(pin, _step3_paths())


def no_drift(pin: str, v3_commit: str) -> None:
    a, b = _digests(pin, _step3_paths()), _digests(v3_commit, _step3_paths())
    drift = sorted(p for p in a if a[p] != b[p])
    if drift:
        raise ValueError(f"step-3 paths differ between {pin[:7]} and {v3_commit}: {drift}")


def step7_digests(v3_commit: str) -> dict[str, str]:
    return _digests(v3_commit, STEP7_PATHS)


def certification(*, v3_commit: str, owner_ack: str, certified_by: str,
                  certified_at: datetime) -> dict[str, Any]:  # fmt: skip
    if not re.fullmatch(r"[0-9a-f]{40}", v3_commit):
        raise ValueError(f"v3_commit must be a full 40-hex commit, not {v3_commit!r}")
    m = _ACK.fullmatch(owner_ack)
    if m is None:
        raise ValueError(f"owner_ack must be a #132 comment URL (the owner's acknowledgement),"
                         f" not {owner_ack!r}")  # fmt: skip
    cid = int(m.group(1))
    if cid <= LAST_AGENT_COMMENT or cid in AGENT_WRITTEN:
        raise ValueError(f"#132 comment {cid} is not the owner's acknowledgement: it is"
                         f" agent-written or predates the open precondition")  # fmt: skip
    if certified_at.tzinfo is None:
        raise ValueError("certified_at must be timezone-aware")
    if not certified_by.strip():
        raise ValueError("certified_by must name who certifies")
    return {"v3_commit": v3_commit, "owner_ack": owner_ack, "certified_by": certified_by,
            "certified_at": certified_at.isoformat()}  # fmt: skip
