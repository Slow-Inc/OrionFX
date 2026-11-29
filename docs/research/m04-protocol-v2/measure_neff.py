"""Measures thinned n_eff per scored window on a walk-forward export through the evaluator's
own path (#132): `trainer.examples` on fold k+1's rows, then `walkforward._thinned` itself,
with no model fit (so it cannot see `walkforward.score`'s skipped or refused windows; on the
counted export none is skipped).

Run: `uv run python docs/research/m04-protocol-v2/measure_neff.py <export.jsonl>`. It writes
`neff-hd-xau-v5.json` beside this file for B0, arm #2 and arm #6. The committed JSON was made
from the counted export (sha256 e8cc4ed4...); the export itself is not redistributed.
"""

import hashlib
import json
import sys
from pathlib import Path
from statistics import median

from app.learning.trainer import LightGBMConfig, examples
from app.learning.v2_gates import THIN_SHARE
from app.learning.walkforward import Scored, _test_folds, _thinned

HERE = Path(__file__).parent
SESSION = ["session.prev_high_atr", "session.prev_low_atr", "session.london_ny_vol"]
LONG = [f"H1.{n}" for n in ("close_sma_atr", "bb_position", "macd_atr", "macd_hist_atr",
                            "atr_close", "rsi", "adx", "plus_di", "minus_di")]  # fmt: skip


def measure(rows: list[dict], cfg: LightGBMConfig) -> dict:
    folds = _test_folds(rows)
    neff, scored = {}, {}
    for k in folds:
        if k + 1 not in folds:
            continue
        ex = examples(rows, cfg, "validation", fold=k + 1)
        rows_k = [Scored(k, float(ex.start[i]), float(ex.end[i]), float(ex.window_end[i]),
                         (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), int(ex.y[i]), 0.0, 0.0)
                  for i in range(len(ex))]  # fmt: skip
        neff[str(k)], scored[str(k)] = len(_thinned(rows_k)), len(ex)
    m = median(neff.values())
    thin = sorted((k for k, v in neff.items() if v < THIN_SHARE * m), key=int)
    return {
        "median": m,
        "pooled": sum(neff.values()),
        "thin": thin,
        "scored_rows": sum(scored.values()),
        "n_eff": neff,
        "scored": scored,
    }


def main() -> None:
    raw = Path(sys.argv[1]).read_bytes()
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines()]
    b0 = json.loads((HERE / "b0.json").read_text(encoding="utf-8"))
    arms = {
        "B0": b0["features"],
        "arm2_session": b0["features"] + SESSION,
        "arm6_long_h1": b0["features"] + LONG,
    }
    out = {
        "export_sha256": hashlib.sha256(raw).hexdigest(),
        "arms": {
            name: measure(rows, LightGBMConfig.model_validate({**b0, "features": f}))
            for name, f in arms.items()
        },
    }
    (HERE / "neff-hd-xau-v5.json").write_text(
        json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {k: {x: v[x] for x in ("median", "pooled", "thin")} for k, v in out["arms"].items()}
        )
    )


if __name__ == "__main__":
    main()
