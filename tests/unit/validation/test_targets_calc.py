"""The protocol v1 targets calculation (#132) runs in CI, so the values it pins (1,262
trades, the 30-month holdout) fail a test when a formula edit changes them."""

import contextlib
import io
import runpy
from pathlib import Path

SCRIPT = Path(__file__).parents[3] / "docs" / "research" / "2026-11-28-m04-targets-calc.py"


def test_the_targets_calculation_still_yields_the_protocol_values() -> None:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ns = runpy.run_path(str(SCRIPT), run_name="__main__")
    assert out.getvalue().rstrip().endswith("pinned protocol values: ok")
    # The same values, checked here too, so deleting the script's asserts fails CI.
    assert ns["math"].ceil(((1.645 + 0.8416) / 0.07) ** 2) == 1262
    assert "months for 1,260 trades at 2 trades/day: 30" in out.getvalue()
