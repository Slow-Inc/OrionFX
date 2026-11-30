"""The rows of an `m04.transforms.v2` export that carry every cross feature (#223; PRD #214
declaration 2). Model-free: it filters lines, it never fits or scores.

    uv run python scripts/cross_subset.py <export.jsonl> <subset.jsonl>

The trainer drops a row with any None feature it reads, so a cross-market config drops
rows a v1 (B0) config keeps. Run both arms on this file and they read the same rows, so
a difference between them is information, not row selection. Each kept line is copied
byte for byte, in order; the subset's sha256 is the arms' shared `dataset_ref`.
"""

import hashlib
import json
import sys
from pathlib import Path

from app.prediction.cross_market import cross_keys


def subset(src: Path, out: Path) -> tuple[int, int]:
    """Write the complete rows of `src` to `out`; returns (kept, total)."""
    keys = cross_keys()
    kept: list[str] = []
    lines = src.read_text(encoding="utf-8").splitlines()
    for line in lines:
        features = json.loads(line)["features"]
        if all(features.get(k) is not None for k in keys):
            kept.append(line)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_bytes("".join(x + "\n" for x in kept).encode("utf-8"))
    tmp.replace(out)
    return len(kept), len(lines)


def main() -> None:
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    if out.resolve() == src.resolve():
        sys.exit("the subset would overwrite its source")
    kept, total = subset(src, out)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    print(f"kept {kept} of {total} rows ({100 * kept / total if total else 0:.2f}%);"
          f" sha256:{digest}")  # fmt: skip


if __name__ == "__main__":
    main()
