"""Protocol v3 §5 recomputed from the measured subset (draft §6 step 5), #132/#141.

Computation only: no data is read except the committed step-5 outputs, and no model runs.
The formulas are v2's, loaded from `2026-11-29-m04-protocol-v2-calc.py` (frozen with v2's
record) so they cannot drift. Only their inputs change, from v2's estimates to the values
measured on the same-rows subset `sha256:b17f0f14...` at the step-3 pin:
- `PRIOR`: the UP/DOWN/FLAT shares over the scored windows (`viability-subset.json`);
- `N_EFF_WINDOW`, `N_EFF_POOLED` and the thin windows (`neff-subset.json`, one measurement
  for B0s and X1);
- the median stressed cost/d over the scored windows, for the break-even hit.

Run: `uv run python docs/research/2026-12-02-m04-protocol-v3-calc.py`. The seed is 132, as
v2's, so the printed figures are reproducible; a test pins them.
"""

import importlib.util
import json
import math
from pathlib import Path
from types import ModuleType

import numpy as np

HERE = Path(__file__).parent
V3 = HERE / "m04-protocol-v3"


def _v2_calc() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "m04_protocol_v2_calc", HERE / "2026-11-29-m04-protocol-v2-calc.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


VIABILITY = json.loads((V3 / "viability-subset.json").read_text(encoding="utf-8"))
NEFF = json.loads((V3 / "neff-subset.json").read_text(encoding="utf-8"))["both_arms"]
SCORED = VIABILITY["scored"]

PRIOR = np.array([SCORED["shares"][k] for k in ("UP", "DOWN", "FLAT")])
"""Label shares over the scored windows of the subset (v2 used 2022-23's 25.3/25.5/49.3%)."""
COST_D = float(SCORED["median_cost_d"])
"""Median stressed cost/d over the subset's scored windows (labelled rows, d = k x ATR)."""
N_EFF_WINDOW = math.floor(NEFF["median"])
"""Median thinned rows per scored window; the calc rounds down, as v2's did (226.5 -> 226)."""
N_EFF_POOLED = int(NEFF["pooled"])
THIN = list(NEFF["thin"])
WINDOWS = len(NEFF["n_eff"]) - len(THIN)
"""Covered windows for the per-window tests: the scored windows less the thin ones."""


def configured_v2() -> ModuleType:
    """v2's calc module with its PRIOR replaced by the measured one (its functions read
    their module's PRIOR at call time)."""
    v2 = _v2_calc()
    v2.PRIOR = PRIOR
    return v2


def k_f_for(v2: ModuleType, thin: list[str], *, scored: int = len(NEFF["n_eff"])) -> int:
    """v2's K_F (14) is the sign-test threshold for 19 covered windows, and v2's
    `sign_test_power` simulates its own `WINDOWS` (19). A different thin set or scored-window
    count needs both recomputed, so this refuses rather than reuse them."""
    if thin != ["19"]:
        raise ValueError(f"thin windows {thin}: k_F must be recomputed, not taken from v2")
    if scored - len(thin) != v2.WINDOWS:
        raise ValueError(f"{scored - len(thin)} covered windows, but v2's calc simulates"
                         f" {v2.WINDOWS}: k_F and the simulation must be recomputed")  # fmt: skip
    return int(v2.K_F)


def main() -> None:
    v2 = configured_v2()
    k_f = k_f_for(v2, THIN)
    rng = np.random.default_rng(132)
    flat = float(PRIOR[2])
    print(f"inputs: subset rows sha256 {VIABILITY['rows_sha256'][:12]}..., scored labelled rows"
          f" {SCORED['labelled']}, shares UP {PRIOR[0]:.3f} DOWN {PRIOR[1]:.3f} FLAT {flat:.3f},"
          f" median cost/d {COST_D:.3f}")  # fmt: skip
    print(f"n_eff: {N_EFF_WINDOW} per window (median), {N_EFF_POOLED} pooled over"
          f" {len(NEFF['n_eff'])} scored windows; thin {THIN}; {WINDOWS} covered")  # fmt: skip
    n_dir = round(N_EFF_POOLED * (1 - flat))
    for hit in (0.54, 0.56, 0.58):
        print(f"direction leg at {n_dir} rows, conditional hit {hit:.2f}: power"
              f" {v2.direction_power(rng, n_dir, hit):.2f}")  # fmt: skip
    for cost, era in ((COST_D, "subset scored windows"), (0.095, "v2 pick era 2022-23")):
        print(f"break-even conditional hit at cost/d {cost:.3f} ({era}), FLAT {flat:.1%}:"
              f" {v2.break_even_hit(cost, flat):.3f}")  # fmt: skip
    for hit in (0.56, 0.59):
        print(f"G1a sign test ({k_f} of {WINDOWS}) for a direction-only model at hit {hit:.2f}:"
              f" power {v2.sign_test_power(rng, N_EFF_WINDOW, hit, k_f=k_f):.2f}")  # fmt: skip
    for share, hit in ((0.2, 0.60), (0.1, 0.62)):
        print(f"G1b for a selective model ({share:.0%} of rows at hit {hit:.2f}):"
              f" power {v2.selective_power(rng, n_dir, share, hit):.2f}")  # fmt: skip
    for n in (4, 8):
        print(f"N={n}: " + ", ".join(f"SR {sr}: {v2.min_trades(n, sr):.0f}"
                                     for sr in (0.10, 0.20)))  # fmt: skip


if __name__ == "__main__":
    main()
