"""B0 and the cross arm on the same rows (#223; #214 declaration 2). The trainer drops a
row with any None feature it reads, so a v2 config drops rows a v1 config keeps: the
comparison runs on `scripts/cross_subset.py`'s file, the rows with every cross feature."""

import json
import runpy
from pathlib import Path

from tests.support import training_rows
from tests.support.training_rows import CROSS_TINY, TINY

from app.learning.trainer import examples
from app.prediction.cross_market import cross_keys

SCRIPT = Path(__file__).parents[2] / "scripts" / "cross_subset.py"


def _rows_with_gaps() -> list[dict]:  # type: ignore[type-arg]
    rows = training_rows.cross_rows()
    for i, r in enumerate(rows):
        for k in cross_keys():
            r["features"].setdefault(k, "0.1")
        if i % 7 == 0:
            r["features"][training_rows.CROSS_FEATURE] = None  # a stale silver bar
    return rows


def test_unfiltered_the_arms_read_different_rows_and_the_subset_aligns_them(
    tmp_path: Path,
) -> None:
    rows = _rows_with_gaps()
    b0, cross = (examples(rows, c, "train") for c in (TINY, CROSS_TINY))
    assert len(b0.y) > len(cross.y)  # the confound declaration 2 forbids
    src, out = tmp_path / "v2x.jsonl", tmp_path / "subset.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    kept, total = runpy.run_path(str(SCRIPT))["subset"](src, out)
    sub = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert total == len(rows) and kept == len(sub) < len(rows)
    assert all(r["features"][k] is not None for r in sub for k in cross_keys())
    b0s, crosss = (examples(sub, c, "train") for c in (TINY, CROSS_TINY))
    assert len(b0s.y) == len(crosss.y) and (b0s.start == crosss.start).all()
    assert [r["as_of"] for r in sub] == [
        r["as_of"] for r in rows if all(r["features"][k] is not None for k in cross_keys())
    ]  # order kept, nothing else changed
