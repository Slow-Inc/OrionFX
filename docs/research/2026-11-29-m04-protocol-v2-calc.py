"""Protocol v2 pre-hash calculations (#132): computation only, no data and no model.

Run: `python docs/research/2026-11-29-m04-protocol-v2-calc.py`. It prints:
1. The thinned n_eff per scored window and pooled, at H1x12 on 6-month test windows, and
   the direction leg's (rows that resolved UP or DOWN).
2. The per-window Brier-skill spread at that n_eff, for an overfit-noise model with no
   skill and for a modestly skilled one, which sets the per-window floor of gate G1.
3. The direction leg's power and the break-even hit rate; the independent labels in one
   rolling 3-year train window; G1a's sign-test power for a direction-only model; G1b's
   power for a selective trader; and the holdout's trade cap.
4. MinTRL trade counts at the DSR benchmark for N in {1, 4, 8}, which sets what the
   30-month holdout can and cannot confirm.
"""

import math
from statistics import NormalDist

import numpy as np

PRIOR = np.array([0.253, 0.255, 0.493]) / 1.001
"""UP, DOWN, FLAT at the v2 pick (H1x12, k = 5.5) on 2022-23 on hd-xau-v5:
25.3% / 25.5% / 49.3% (`m04-v2-viability-v5/pick-h1x12.md`), normalised because the
rounded shares sum to 100.1%."""
LABELLED = 0.918
"""Share of decision points with a label over 2009-2023 on hd-xau-v5 (no-label 8.2%)."""
N_EFF_WINDOW = 226
"""Median thinned rows per scored window, measured on the counted hd-xau-v5 export with
B0's features (226.5 over windows "0"-"19"; the 2023 window "19" is thin and not covered).
The measurement is `m04-protocol-v2/neff-hd-xau-v5.json`; a test ties these to it."""
N_EFF_POOLED = 4346
"""Thinned rows pooled over the 20 scored windows, from the same file."""
WINDOWS = 19
"""Covered windows for the per-window tests: 21 six-month test folds from 2013 to 2023-06;
the first is only a calibration slice, so 20 are scored, and the thin 2023 window leaves
19 covered (k_F(19) = 14). The pooled statistics still use all 20."""
K_F = 14


def n_eff() -> tuple[int, int]:
    """Measured, not modelled: the v3-era model (126 trading days x 2 x 63.5% = 160) predates
    the #190 and #193 import fixes."""
    return N_EFF_WINDOW, N_EFF_POOLED


def window_skill(rng: np.random.Generator, n: int, edge: float, noise: float) -> float:
    """Brier skill of one window: truth from prior + edge*z; the model adds noise."""
    z, e = rng.standard_normal(n), rng.standard_normal(n)
    tu = np.clip(PRIOR[0] + edge * z, 0.02, 0.6)
    td = np.clip(PRIOR[1] - edge * z, 0.02, 0.6)
    truth = np.stack([tu, td, 1 - tu - td], 1)
    mu, md = np.clip(tu + noise * e, 0.02, 0.6), np.clip(td - noise * e, 0.02, 0.6)
    model = np.stack([mu, md, 1 - mu - md], 1)
    y = np.minimum((rng.random(n)[:, None] > np.cumsum(truth, 1)).sum(1), 2)
    onehot = np.eye(3)[y]
    return float(1 - ((model - onehot) ** 2).sum(1).mean() / ((PRIOR - onehot) ** 2).sum(1).mean())


def expected_max(n: int) -> float:
    g, nd = 0.5772156649, NormalDist()
    return 0.0 if n == 1 else (1 - g) * nd.inv_cdf(1 - 1 / n) + g * nd.inv_cdf(1 - 1 / (n * math.e))


def min_trades(n: int, sr: float) -> float:
    return ((expected_max(n) + 1.645 + 0.842) / sr) ** 2


def direction_power(rng: np.random.Generator, n: int, hit: float, trials: int = 2000) -> float:
    """P(one-sided 95% LB of the direction Brier improvement > 0) for a calibrated model
    whose conditional hit rate on resolved rows is `hit`, against a 0.5 prior."""
    passed = 0
    for _ in range(trials):
        y = (rng.random(n) < hit).astype(np.float64)
        gain = (0.5 - y) ** 2 - (hit - y) ** 2
        passed += gain.mean() - 1.645 * gain.std(ddof=1) / math.sqrt(n) > 0
    return passed / trials


def break_even_hit(cost_d: float, flat: float) -> float:
    """The conditional hit rate on resolved (UP/DOWN) traded rows at which side*move - cost
    breaks even in units of d, with a FLAT share `flat` taken at zero drift."""
    return (1 - flat + cost_d) / 2 / (1 - flat)


def direction_window_skill(rng: np.random.Generator, n: int, hit: float) -> float:
    """3-class Brier skill of one window for a model with direction skill only: FLAT at
    the prior, and the side it favours right with probability `hit` on resolved rows."""
    side = rng.random(n) < 0.5  # which way the model leans
    f = PRIOR[2]
    pu = np.where(side, hit, 1 - hit) * (1 - f)
    model = np.stack([pu, (1 - f) - pu, np.full(n, f)], 1)
    u = rng.random(n)
    y = np.where(u < f, 2, np.where(rng.random(n) < model[:, 0] / (1 - f), 0, 1))
    onehot = np.eye(3)[y]
    return float(1 - ((model - onehot) ** 2).sum(1).mean() / ((PRIOR - onehot) ** 2).sum(1).mean())


def sign_test_power(rng: np.random.Generator, n: int, hit: float, k_f: int = K_F,
                    trials: int = 1000) -> float:  # fmt: skip
    """P(at least k_F of WINDOWS windows have positive skill) for that model."""
    wins = [sum(direction_window_skill(rng, n, hit) > 0 for _ in range(WINDOWS))
            for _ in range(trials)]  # fmt: skip
    return float(np.mean(np.asarray(wins) >= k_f))


def selective_power(rng: np.random.Generator, n: int, share: float, hit: float,
                    trials: int = 1000) -> float:  # fmt: skip
    """G1b power when only `share` of resolved rows carry a direction edge (`hit`) and the
    rest sit at 0.5: a selective trader."""
    passed = 0
    for _ in range(trials):
        q = np.where(rng.random(n) < share, hit, 0.5)
        y = (rng.random(n) < q).astype(np.float64)
        gain = (0.5 - y) ** 2 - (q - y) ** 2
        passed += gain.mean() - 1.645 * gain.std(ddof=1) / math.sqrt(n) > 0
    return passed / trials


def main() -> None:
    per_window, pooled = n_eff()
    print(f"n_eff: {per_window} per window (median), {pooled} pooled over 20 scored windows")
    hit = 1 - PRIOR[2]
    print(f"direction leg (UP/DOWN rows, {hit:.0%}): about {per_window * hit:.0f} per window,"
          f" {pooled * hit:.0f} pooled")  # fmt: skip
    rng = np.random.default_rng(132)
    for label, edge, noise in (("no skill, overfit noise", 0.0, 0.03),
                               ("modest skill", 0.06, 0.03)):  # fmt: skip
        s = np.array([window_skill(rng, per_window, edge, noise) for _ in range(4000)])
        p_floor = float(np.mean(s < -0.02))
        p_pos = float(np.mean(s > 0))
        print(f"{label}: mean {s.mean():+.4f} sd {s.std():.4f}; P(window < -0.02) {p_floor:.3f}"
              f" -> P(any of {WINDOWS}) {1 - (1 - p_floor) ** WINDOWS:.2f}; P(window > 0)"
              f" {p_pos:.2f}")  # fmt: skip
    n_dir = round(pooled * (1 - PRIOR[2]))
    for hit in (0.54, 0.56, 0.58):
        print(f"direction leg at {n_dir} rows, conditional hit {hit:.2f}: power"
              f" {direction_power(rng, n_dir, hit):.2f}")  # fmt: skip
    print(f"break-even conditional hit on resolved traded rows at cost/d 0.095, FLAT 49.3%:"
          f" {break_even_hit(0.095, 0.493):.3f}")  # fmt: skip
    print(f"independent labels per 3-year rolling train: about {3 * 252 * 2 * LABELLED:.0f}")
    for hit in (0.56, 0.59):
        print(f"G1a sign test ({K_F} of {WINDOWS}) for a direction-only model at hit {hit:.2f}:"
              f" power {sign_test_power(rng, per_window, hit):.2f}")  # fmt: skip
    for share, hit in ((0.2, 0.60), (0.1, 0.62)):
        print(f"G1b for a selective model ({share:.0%} of rows at hit {hit:.2f}):"
              f" power {selective_power(rng, n_dir, share, hit):.2f}")  # fmt: skip
    cap = 2 * 630
    print(f"holdout trades at 2 per day: about {cap}; per-trade SR needed at N=8:"
          f" {(expected_max(8) + 1.645 + 0.842) / math.sqrt(cap):.3f}")  # fmt: skip
    for n in (1, 4, 8):
        print(f"N={n}: " + ", ".join(f"SR {sr}: {min_trades(n, sr):.0f}"
                                     for sr in (0.07, 0.10, 0.15, 0.20)))  # fmt: skip


if __name__ == "__main__":
    main()
