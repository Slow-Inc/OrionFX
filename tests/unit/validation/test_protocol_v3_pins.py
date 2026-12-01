"""v3's step-3 pin holds (draft §6 step 3): every pinned file still has its pinned sha256,
and the pinned set is exactly the computed closure (entry points, their transitive `app.*`
imports, the configs and the migrations). A failure means a pinned file changed, or a new
import joined the closure, after the pin: re-take the pin with its reason on #132 before
step 7, or revert the change."""

import hashlib
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
V3 = ROOT / "docs" / "research" / "m04-protocol-v3"
PINS: dict[str, str] = runpy.run_path(str(V3 / "step3_pins.py"))["STEP3_PINNED"]


@pytest.mark.parametrize("path", sorted(PINS))
def test_the_pinned_file_is_unchanged(path: str) -> None:
    assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == PINS[path]


def test_the_pin_is_exactly_the_computed_closure() -> None:
    closure = runpy.run_path(str(V3 / "pin_closure.py"))["pinned_paths"]()
    assert set(PINS) == set(closure)


def test_the_closure_reaches_the_modules_a_hand_list_missed() -> None:
    """The independent review of the first pin found these unpinned (`config_hash`'s
    `canonical_json`, `Timeframe`, `Horizon`, `TIMEFRAME_DURATION`, `ModelCard`)."""
    for path in ("backend/app/core/contracts.py", "backend/app/core/enums.py",
                 "backend/app/core/time.py", "backend/app/learning/bars.py",
                 "backend/app/prediction/card.py", "migrations/0006_candles.sql"):  # fmt: skip
        assert path in PINS


def test_a_relative_import_fails_the_closure(tmp_path: Path) -> None:
    """The closure follows absolute `app.*` imports only, so it refuses a relative one rather
    than silently leaving its target unpinned."""
    closure = runpy.run_path(str(V3 / "pin_closure.py"))
    f = tmp_path / "rel.py"
    f.write_text("from .x import y\n", encoding="utf-8")
    with pytest.raises(ValueError, match="relative import"):
        closure["_imports"](f)
