"""v3 §6 step 5: viability on the same-rows subset (model-free, reported, not gated).

    uv run python docs/research/m04-protocol-v3/subset_viability.py <subset.jsonl> <out.json>

The subset is not a uniform sample of v2's rows (draft §2), so §5's figures, which assumed
v2's shares, are re-derived from these. **Run it twice, on the same definitions:** on the
full v2x export (the baseline) and on the subset, so the difference reflects the subset
filter alone and not a change of population. v2's era figures (FLAT 49.3%, cost/d 0.095)
came from `app.validation.viability` on the store, over every decision point, so they are
context, not the baseline. Groups:
- `all`: every development row (v2's "all" population, on export rows);
- `years`: per calendar year of `as_of`;
- `windows`: per scored window, keyed by **model fold** k (the fold that scores test fold
  k+1, as `walkforward`, `measure_neff.py` and the draft's window "19" do; test fold 0 is
  model fold 0's calibration slice and is never scored);
- `scored`: pooled over the scored windows, each row once.

Each group reports:
- `rows`, `labelled` (rows with an `H1x12` label) and `no_label_rate`;
- the label `shares` (UP, DOWN, FLAT) of the labelled rows;
- the `direction_share`, (UP + DOWN) / labelled;
- the `median_cost_d`, the median of `STRESSED_COST` / the label's barrier distance d.
  This equals v2's `cost_over_atr(STRESSED_COST, atr * k / K)` because `TARGET_ATR = K`, so
  d = k x ATR; but it is over labelled rows only, while v2 also counted unlabelled rows with
  an ATR. A label with d <= 0 is counted in `bad_distance`, never silently dropped.

Development rows only; the holdout is never read. No rule moves on these numbers.
"""

import hashlib
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from app.core.bet import STRESSED_COST, TARGET_ATR, cost_over_atr
from app.learning.labels import Outcome

OUTCOMES = tuple(o.value for o in Outcome if o is not Outcome.AMBIGUOUS)
"""The label classes an export row can carry (the export drops AMBIGUOUS rows)."""


def _stats(rows: list[dict[str, Any]], label: str) -> dict[str, Any]:
    labs = [r["barrier_labels"].get(label) for r in rows]
    labs = [lab for lab in labs if lab is not None]
    n = len(labs)
    count = Counter(lab["outcome"] for lab in labs)
    dists = [Decimal(lab["distance"]) for lab in labs]
    # v2's definition in Decimal: cost_over_atr(cost, d / TARGET_ATR) = cost.total / d
    costs = [float(cost_over_atr(STRESSED_COST, d / TARGET_ATR)) for d in dists if d > 0]
    return {
        "rows": len(rows),
        "labelled": n,
        "no_label_rate": 1 - n / len(rows) if rows else None,
        "bad_distance": sum(1 for d in dists if d <= 0),
        "shares": {o: count[o] / n for o in OUTCOMES} if n else {},
        "direction_share": (count["UP"] + count["DOWN"]) / n if n else None,
        "median_cost_d": median(costs) if costs else None,
    }


def summarise(rows: list[dict[str, Any]], *, label: str) -> dict[str, Any]:
    if rows and not any(label in (r.get("barrier_labels") or {}) for r in rows):
        raise ValueError(f"no row carries the {label} label: a wrong-horizon export?")
    dev = [r for r in rows if r.get("split") == "development"]
    years: dict[str, list[dict[str, Any]]] = {}
    windows: dict[str, list[dict[str, Any]]] = {}
    scored: list[dict[str, Any]] = []
    for r in dev:
        years.setdefault(r["as_of"][:4], []).append(r)
        tests = [k for k in r["folds"]["test"] if k >= 1]
        for k in tests:
            windows.setdefault(str(k - 1), []).append(r)  # model fold k-1 scores test fold k
        if tests:
            scored.append(r)
    return {
        "all": _stats(dev, label),
        "years": {y: _stats(v, label) for y, v in sorted(years.items())},
        "windows": {
            k: _stats(v, label) for k, v in sorted(windows.items(), key=lambda x: int(x[0]))
        },
        "scored": _stats(scored, label),
    }


def main() -> None:
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    raw = src.read_bytes()
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines()]
    result = {"rows_sha256": hashlib.sha256(raw).hexdigest(), "label": "H1x12", "gated": False,
              **summarise(rows, label="H1x12")}  # fmt: skip
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    s = result["scored"]
    print(f"scored windows (reported, not gated): {s['labelled']} labelled rows, "
          f"shares {s['shares']}, direction share {s['direction_share']}, "
          f"median cost/d {s['median_cost_d']}")  # fmt: skip


if __name__ == "__main__":
    main()
