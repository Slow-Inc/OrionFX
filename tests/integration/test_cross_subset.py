"""B0 and the cross arm on the same rows (#223; #214 declaration 2). The trainer drops a
row with any None feature it reads, so a v2 config drops rows a v1 config keeps: the
comparison runs on `scripts/cross_subset.py`'s file, the rows with every cross feature."""

import hashlib
import json
import runpy
from pathlib import Path

import pytest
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


def test_a_row_missing_any_cross_key_is_dropped_and_v1_rows_are_refused(tmp_path: Path) -> None:
    rows = _rows_with_gaps()
    for i, r in enumerate(rows):
        if i % 5 == 1:
            r["features"]["X.EURUSD.M15.log_return"] = None  # another key, another symbol
    src, out = tmp_path / "v2x.jsonl", tmp_path / "subset.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    subset = runpy.run_path(str(SCRIPT))["subset"]
    subset(src, out)
    sub = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(sub) == sum(i % 7 != 0 and i % 5 != 1 for i in range(len(rows)))
    v1 = training_rows.rows()
    src.write_text("".join(json.dumps(r) + "\n" for r in v1), encoding="utf-8")
    with pytest.raises(ValueError, match=r"m04\.transforms\.v2"):
        subset(src, out)


def test_the_cli_prints_the_digest_and_never_overwrites_its_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    src, out = tmp_path / "v2x.jsonl", tmp_path / "subset.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in _rows_with_gaps()), encoding="utf-8")
    before = src.read_bytes()
    monkeypatch.setattr("sys.argv", ["cross_subset.py", str(src), str(src)])
    with pytest.raises(SystemExit, match="overwrite"):
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert src.read_bytes() == before
    monkeypatch.setattr("sys.argv", ["cross_subset.py", str(src), str(out)])
    runpy.run_path(str(SCRIPT), run_name="__main__")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    printed = capsys.readouterr().out
    assert f"sha256:{digest}" in printed and f"of {len(before.splitlines())} rows" in printed
