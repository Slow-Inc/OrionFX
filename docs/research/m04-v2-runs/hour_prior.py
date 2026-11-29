"""The model-free check behind "the 3-class skill is time of day" (#132, #201).

Run: `uv run python docs/research/m04-v2-runs/hour_prior.py <b0 .scored.jsonl>`. The scored
rows are `scripts/walkforward.py evaluate`'s companion file (sha256 in `verdicts.json`). They
are not committed, because they are 65 MB.

Each row is scored against the model's probabilities and against the class frequencies of
its UTC hour. Both are compared with the training-prior Brier score that defines the
3-class skill. The hour frequencies come in two forms:
- **leave-one-window-out:** every other scored window, so later windows inform earlier rows
  (non-causal, a generous baseline);
- **causal:** earlier windows only. The first window has none, so it is left out of this
  comparison.

A row whose hour has no count in its reference set is left out of that comparison and
counted.

The 2026-11-29 run on B0 printed:
- leave-one-window-out: model 0.1313, hour prior 0.1319 on 205,090 rows;
- causal: model 0.1322, hour prior 0.1323 on 194,344 rows (10,746 without an earlier window).
"""

import json
import sys
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime

Counts = dict[int, dict[int, list[int]]]


def brier(p: list[float], y: int) -> float:
    return sum((p[k] - (1.0 if k == y else 0.0)) ** 2 for k in range(3))


def skill(
    rows: list[dict], reference: Callable[[dict], list[int]]
) -> tuple[float, float, int, int]:
    """Model and hour-prior skill over the rows whose reference counts are not empty."""
    model = prior = hour = 0.0
    used = skipped = 0
    for r in rows:
        counts = reference(r)
        if sum(counts) == 0:
            skipped += 1
            continue
        freq = [c / sum(counts) for c in counts]
        y = r["label"]
        model += brier(r["probs"], y)
        prior += brier(r["prior"], y)
        hour += brier(freq, y)
        used += 1
    return 1 - model / prior, 1 - hour / prior, used, skipped


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    per_window: Counts = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    for r in rows:
        r["hour"] = datetime.fromtimestamp(r["as_of"], UTC).hour
        per_window[r["model_fold"]][r["hour"]][r["label"]] += 1

    def others(r: dict) -> list[int]:
        return [sum(c[r["hour"]][k] for f, c in per_window.items() if f != r["model_fold"])
                for k in range(3)]  # fmt: skip

    def earlier(r: dict) -> list[int]:
        return [sum(c[r["hour"]][k] for f, c in per_window.items() if f < r["model_fold"])
                for k in range(3)]  # fmt: skip

    for name, ref in (("leave-one-window-out", others), ("causal (earlier windows)", earlier)):
        m, h, used, skipped = skill(rows, ref)
        print(f"{name}: rows {used} skipped {skipped} model skill {m:.4f} hour prior {h:.4f}")


if __name__ == "__main__":
    main()
