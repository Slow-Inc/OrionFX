"""Per-fold coverage of the cross-market features in an exported dataset (#217; PRD #214).
Model-free: it counts rows, never fits or scores anything.

    uv run python scripts/cross_coverage.py <export.jsonl>

For each development fold's train and test window, and the holdout: the rows, and how
many have every cross feature (`cross_keys`), with the share dropped and the count of None
per cross symbol. The trainer drops a row with any None feature it is configured with, so
"kept" is what a model reading every cross feature would train or be tested on.
"""

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from app.prediction.cross_market import CROSS_SYMBOLS, cross_keys


def coverage(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """window -> {"rows", "kept", "none:<SYMBOL>"}; windows are `train:<k>`, `test:<k>`
    and `holdout`."""
    out: dict[str, Counter[str]] = {}
    keys = cross_keys()
    for r in rows:
        if r["split"] == "holdout":
            windows = ["holdout"]
        else:
            windows = [f"{part}:{k}" for part in ("train", "test") for k in r["folds"][part]]
        missing = {k.split(".")[1] for k in keys if r["features"].get(k) is None}
        for w in windows:
            c = out.setdefault(w, Counter())
            c["rows"] += 1
            c["kept"] += not missing
            for s in missing:
                c[f"none:{s}"] += 1

    def order(w: str) -> tuple[bool, int, int]:  # fold 0 train, fold 0 test, ..., holdout
        if w == "holdout":
            return (True, 0, 0)
        part, k = w.split(":")
        return (False, int(k), ("train", "test").index(part))

    return {w: dict(out[w]) for w in sorted(out, key=order)}


def dropped_percent(c: dict[str, int]) -> float:
    """The share of a window's rows a model reading every cross feature would drop."""
    return 100 * (1 - c["kept"] / c["rows"]) if c["rows"] else 0.0


def main() -> None:
    path = Path(sys.argv[1])
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    print("window rows kept dropped% " + " ".join(f"none:{s}" for s in CROSS_SYMBOLS))
    for w, c in coverage(rows).items():
        print(f"{w} {c['rows']} {c['kept']} {dropped_percent(c):.2f} "
              + " ".join(str(c.get(f"none:{s}", 0)) for s in CROSS_SYMBOLS))  # fmt: skip


if __name__ == "__main__":
    main()
