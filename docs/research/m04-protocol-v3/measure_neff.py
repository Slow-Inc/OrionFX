"""v3 §6 step 5: thinned n_eff per scored window on the same-rows subset, model-free.

A copy of v2's `m04-protocol-v2/measure_neff.py` (v2's folder stays frozen) with v3's arms.
It measures B0s and X1 through the evaluator's own path (`trainer.examples` on fold k+1's
rows, then `walkforward._thinned`, no model fit, so it cannot see `walkforward.score`'s
skipped or refused windows) and refuses if their per-window n_eff
differ: every subset row has all six cross features, so X1 keeps exactly B0s's rows and the
draft's "one measurement covers both arms" (§3) must hold. It writes `neff-subset.json`
beside this file, with the subset's sha256; the subset itself is not redistributed.

Run: `uv run python docs/research/m04-protocol-v3/measure_neff.py <subset.jsonl>`.
"""

import hashlib
import json
import sys
from pathlib import Path
from statistics import median
from typing import Any

from app.learning.trainer import LightGBMConfig, examples
from app.learning.v2_gates import THIN_SHARE
from app.learning.walkforward import Scored, _test_folds, _thinned

HERE = Path(__file__).parent


def measure(rows: list[dict[str, Any]], cfg: LightGBMConfig) -> dict[str, Any]:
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
    return {"median": m, "pooled": sum(neff.values()), "thin": thin,
            "scored_rows": sum(scored.values()), "n_eff": neff, "scored": scored}  # fmt: skip


def same_rows(b0s: dict[str, Any], x1: dict[str, Any]) -> dict[str, Any]:
    """The one measurement for both arms; raises if X1 does not keep exactly B0s's rows."""
    if b0s["n_eff"] != x1["n_eff"] or b0s["scored"] != x1["scored"]:
        keys = b0s["n_eff"].keys() | x1["n_eff"].keys() | b0s["scored"].keys() | x1["scored"].keys()
        diff = sorted((k for k in keys if (b0s["n_eff"].get(k), b0s["scored"].get(k))
                       != (x1["n_eff"].get(k), x1["scored"].get(k))), key=int)  # fmt: skip
        raise ValueError(f"B0s and X1 keep different rows in windows {diff}: not the subset")
    return b0s


def main() -> None:
    raw = Path(sys.argv[1]).read_bytes()
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines()]
    arms = {n: json.loads((HERE / f"{n}.json").read_text(encoding="utf-8")) for n in ("b0s", "x1")}
    got = {n: measure(rows, LightGBMConfig.model_validate(c)) for n, c in arms.items()}
    out = {"rows_sha256": hashlib.sha256(raw).hexdigest(),
           "both_arms": same_rows(got["b0s"], got["x1"])}  # fmt: skip
    (HERE / "neff-subset.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8",
                                           newline="\n")  # fmt: skip
    b = out["both_arms"]
    print(json.dumps({x: b[x] for x in ("median", "pooled", "thin")}))


if __name__ == "__main__":
    main()
