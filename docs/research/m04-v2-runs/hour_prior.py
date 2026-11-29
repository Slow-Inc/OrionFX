"""The model-free check behind "the 3-class skill is time of day" (#132).

Run: `uv run python docs/research/m04-v2-runs/hour_prior.py <b0 .scored.jsonl>`. The scored
rows are `scripts/walkforward.py evaluate`'s companion file (sha256 in `verdicts.json`). They
are not committed, because they are 65 MB.

It scores each row against two references:
- the model's probabilities;
- the class frequencies of its UTC hour, taken from every **other** scored window
  (leave-one-window-out, so a row never sees its own window's labels).

Both are compared with the training-prior Brier score that defines the 3-class skill. The
2026-11-29 run on B0 printed model skill 0.1313 and hour-of-day-only skill 0.1319.
"""

import json
import sys
from collections import defaultdict
from datetime import UTC, datetime


def brier(p: list[float], y: int) -> float:
    return sum((p[k] - (1.0 if k == y else 0.0)) ** 2 for k in range(3))


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    per_window: dict[int, dict[int, list[int]]] = defaultdict(
        lambda: defaultdict(lambda: [0, 0, 0])
    )
    for r in rows:
        per_window[r["model_fold"]][datetime.fromtimestamp(r["as_of"], UTC).hour][r["label"]] += 1
    total: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0])
    for hours in per_window.values():
        for h, c in hours.items():
            for k in range(3):
                total[h][k] += c[k]
    model = prior = hour = 0.0
    for r in rows:
        h = datetime.fromtimestamp(r["as_of"], UTC).hour
        own = per_window[r["model_fold"]][h]
        counts = [total[h][k] - own[k] for k in range(3)]
        freq = [c / sum(counts) for c in counts]
        y = r["label"]
        model += brier(r["probs"], y)
        prior += brier(r["prior"], y)
        hour += brier(freq, y)
    print(f"rows {len(rows)} model skill {1 - model / prior:.4f}"
          f" hour-of-day-only skill (leave-window-out) {1 - hour / prior:.4f}")  # fmt: skip


if __name__ == "__main__":
    main()
