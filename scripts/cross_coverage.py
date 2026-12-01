"""Per-fold coverage of the cross-market features in an exported dataset (#217; PRD #214).
Model-free: it counts rows, never fits or scores anything.

    uv run python scripts/cross_coverage.py <export.jsonl> <folds>

For each development fold's train and test window, and the holdout: the rows, and how
many have every cross feature (`cross_keys`), with the share dropped and, per cross symbol,
the number of rows missing any of its features (`none:<SYMBOL>`), and per cross feature
the number of rows where it is None (`none:<KEY>`; draft v3 §6 step 1). All counts are
rows. The trainer drops a row with any None feature it is configured with, so
"kept" is what a model reading every cross feature would train or be tested on.
"""

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from app.prediction.cross_market import CROSS_SYMBOLS, cross_keys, cross_symbol, missing_cross_keys


def coverage(rows: list[dict[str, Any]], folds: int = 0) -> dict[str, dict[str, int]]:
    """window -> {"rows", "kept", "none:<SYMBOL>", "none:<KEY>"}; windows are `train:<k>`,
    `test:<k>` and `holdout`. With `folds` (the manifest's count), every fold's windows and
    the holdout are listed, an empty one as 0 rows."""
    out: dict[str, Counter[str]] = {
        w: Counter(rows=0, kept=0)
        for w in [
            *(f"{p}:{k}" for k in range(folds) for p in ("train", "test")),
            *(["holdout"] if folds else []),
        ]
    }
    for r in rows:
        if r["split"] == "holdout":
            windows = ["holdout"]
        else:
            windows = [f"{part}:{k}" for part in ("train", "test") for k in r["folds"][part]]
        none_keys = missing_cross_keys(r["features"])
        missing = {cross_symbol(k) for k in none_keys}
        for w in windows:
            c = out.setdefault(w, Counter(rows=0, kept=0))
            c["rows"] += 1
            if not missing:
                c["kept"] += 1
            for s in missing:
                c[f"none:{s}"] += 1
            for k in none_keys:
                c[f"none:{k}"] += 1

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
    if len(sys.argv) != 3:
        sys.exit("usage: cross_coverage.py <export.jsonl> <folds> (the manifest's fold count)")
    path = Path(sys.argv[1])
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    folds = int(sys.argv[2])
    cols = [f"none:{s}" for s in CROSS_SYMBOLS] + [f"none:{k}" for k in cross_keys()]
    print("window rows kept dropped% " + " ".join(cols))
    for w, c in coverage(rows, folds).items():
        print(f"{w} {c['rows']} {c['kept']} {dropped_percent(c):.2f} "
              + " ".join(str(c.get(col, 0)) for col in cols))  # fmt: skip


if __name__ == "__main__":
    main()
