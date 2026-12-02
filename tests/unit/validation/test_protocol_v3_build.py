"""v3 §6 step 7's builder mechanics (#141): the step-3 digests are read at the pin, no
step-3 path may drift between the pin and `V3_COMMIT`, the step-7 list is digested at
`V3_COMMIT`, and certifying needs the owner's acknowledgement on #132 (draft
precondition 1). The builder emits no record and registers nothing until it runs at step 7."""

import runpy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

BUILD = Path(__file__).parents[3] / "docs" / "research" / "m04-protocol-v3" / "build.py"
PIN = "8a91d42a9a84100cceaf7abffe6ee4d4dbe34e65"
OLD_PIN = "9b028546040b322fc427baae487945a1798b26b8"  # before #238 changed store.py


def _ns() -> dict[str, Any]:
    return runpy.run_path(str(BUILD), run_name="protocol_v3_build")


def test_the_step3_digests_are_the_files_at_the_pin() -> None:
    ns = _ns()
    assert ns["STEP3_PIN"] == PIN
    pinned = runpy.run_path(str(BUILD.parent / "step3_pins.py"))["STEP3_PINNED"]
    assert ns["step3_digests"](PIN) == pinned


def test_a_step3_path_that_differs_between_two_commits_is_refused_by_name() -> None:
    with pytest.raises(ValueError, match=r"backend/app/market_data/store\.py"):
        _ns()["no_drift"](OLD_PIN, PIN)


def test_no_step3_path_drifted_from_the_pin_to_this_commit() -> None:
    _ns()["no_drift"](PIN, "HEAD")


def test_the_step7_list_names_the_draft_and_the_step5_6_files() -> None:
    paths = _ns()["STEP7_PATHS"]
    v3 = "docs/research/m04-protocol-v3/"
    for p in ("docs/research/2026-11-30-m04-protocol-v3-draft.md",
              "docs/research/2026-12-02-m04-protocol-v3-calc.py",
              "docs/research/2026-11-29-m04-protocol-v2-calc.py",
              "tests/unit/validation/test_protocol_v3_calc.py",
              v3 + "measure_neff.py", v3 + "neff-subset.json", v3 + "subset_viability.py",
              v3 + "viability-v2x.json", v3 + "viability-subset.json",
              v3 + "control/noleak.json", v3 + "control/leak-s1.0.json",
              v3 + "control/run.json"):  # fmt: skip
        assert p in paths, p
    digests = _ns()["step7_digests"]("HEAD")
    assert set(digests) == set(paths) and all(len(d) == 64 for d in digests.values())


ACK = "https://github.com/Slow-Inc/OrionFX/issues/132#issuecomment-7999999999"
AT = datetime(2026, 12, 3, tzinfo=UTC)


def test_certifying_needs_a_full_commit_and_the_owner_acknowledgement() -> None:
    cert = _ns()["certification"]
    got = cert(v3_commit=PIN, owner_ack=ACK, certified_by="agent", certified_at=AT)
    assert got["v3_commit"] == PIN and got["owner_ack"] == ACK
    with pytest.raises(TypeError):
        cert(v3_commit=PIN, certified_by="agent", certified_at=AT)  # no acknowledgement
    base = "https://github.com/Slow-Inc/OrionFX/issues/"
    for bad in (
        "",
        base + "120#issuecomment-1",
        base + "132",
        base + "132#issuecomment-7348225179",
    ):  # the agent's own step-5/6 post
        with pytest.raises(ValueError, match="acknowledgement"):
            cert(v3_commit=PIN, owner_ack=bad, certified_by="agent", certified_at=AT)
    with pytest.raises(ValueError, match="commit"):
        cert(v3_commit="8a91d42", owner_ack=ACK, certified_by="agent", certified_at=AT)
    with pytest.raises(ValueError, match="certified_at"):
        cert(v3_commit=PIN, owner_ack=ACK, certified_by="agent",
             certified_at=datetime(2026, 12, 3))  # fmt: skip
