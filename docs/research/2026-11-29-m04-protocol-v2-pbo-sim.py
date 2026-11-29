"""Protocol v2's reason for reporting G5 (PBO) instead of gating on it (#132): computation
only, no data and no model.

Spec, fixed before the first run. Two **good** configs, near-variants of each other, have
daily P&L sharing one stream:
- a common component with a positive edge (daily Sharpe 0.05, about 0.8 a year);
- small independent noise each (sd 0.1 of the common sd, so the correlation is about 0.99).

The run uses 2,520 trading days (20 six-month windows of 126 days) and PBO by CSCV with
S = 16 (`app.validation.claimstats.pbo_cscv`, the pinned implementation). It reports the
share of 200 draws with PBO > 0.2, v1's gate, which would fail the pair.

A control pair, one good config and one with zero edge, is run the same way. It also
fails in some draws, which is part of the case: with two configs, PBO is noisy. The sim
uses N = 2; G5 would see up to 8 configs.

Run: `uv run python docs/research/2026-11-29-m04-protocol-v2-pbo-sim.py`.
"""

import numpy as np

from app.validation.claimstats import pbo_cscv

DAYS = 2520
DRAWS = 200
SHARPE = 0.05
NOISE = 0.1


def pbo_share(rng: np.random.Generator, *, twin_edge: float) -> float:
    fails = 0
    for _ in range(DRAWS):
        common = SHARPE + rng.standard_normal(DAYS)
        a = common + NOISE * rng.standard_normal(DAYS)
        if twin_edge == SHARPE:
            b = common + NOISE * rng.standard_normal(DAYS)
        else:
            b = twin_edge + rng.standard_normal(DAYS)
        fails += pbo_cscv(np.column_stack([a, b]).tolist(), splits=16).pbo > 0.2
    return fails / DRAWS


def main() -> None:
    rng = np.random.default_rng(132)
    print(f"near-variant good pair: PBO > 0.2 in {pbo_share(rng, twin_edge=SHARPE):.0%} of draws")
    print(f"good vs zero-edge control: PBO > 0.2 in {pbo_share(rng, twin_edge=0.0):.0%} of draws")


if __name__ == "__main__":
    main()
