"""Worst-case local boosting time for one fold at real size (#159).

Synthetic data only: 200k train rows x 13 features, the B0s-like config's LightGBM params,
5 seeds. It times `lgb.train` with those params directly, not `trainer.train`: no
validation set, no early stopping, no temperature fit, so it bounds the boosting cost
(the trainer's dominant step); output in time_fold.out.txt (three runs on 2026-12-06 gave
5.2, 5.9 and 9.8 ms/round/seed: 0.9 to 1.6 min worst case, machine load)."""

import time

import lightgbm as lgb
import numpy as np

from app.core.enums import Timeframe
from app.learning.trainer import LightGBMConfig


def main() -> None:
    rng = np.random.default_rng(0)
    n, f = 200_000, 13
    x = rng.normal(size=(n, f))
    logit = 0.15 * x[:, 0]
    u = rng.random(n)
    y = np.where(u < 0.5, 2, np.where(u < 0.5 + 0.5 / (1 + np.exp(-logit)), 0, 1))
    cfg = LightGBMConfig(
        features=[f"f{i}" for i in range(f)],
        horizon=Timeframe.H1,
        horizon_bars=12,
        min_data_in_leaf=2000,
    )
    cut = int(n * 0.85)
    for rounds in (200,):
        t0 = time.perf_counter()
        for seed in cfg.seeds:
            p = cfg.params(seed)
            d = lgb.Dataset(x[:cut], y[:cut], params=p)
            lgb.train(p, d, num_boost_round=rounds)
        dt = time.perf_counter() - t0
        per = dt / (rounds * len(cfg.seeds))
        print(
            f"{rounds} rounds x 5 seeds: {dt:.1f}s; {per * 1000:.1f} ms/round/seed;"
            f" worst case 2000 rounds x 5 seeds = {per * 2000 * 5 / 60:.1f} min"
        )


if __name__ == "__main__":
    main()
