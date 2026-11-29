"""Protocol v2's committed results (#132, #200, #201): the verdicts in `verdicts.json`
reproduce from the committed result files, those files match their `SHA256SUMS`, and the
run-log tool refuses every result a counted run may not log."""

import hashlib
import json
import runpy
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from app.learning.v2_gates import no_edge, walk_forward_verdict

RUNS = Path(__file__).parents[3] / "docs" / "research" / "m04-v2-runs"
TOOL = RUNS / "runlog_tool.py"
RECORD = RUNS.parent / "m04-protocol-v2" / "protocol-v2.json"
FILES = {"B0": "b0.result.json", "B0 (A/A twin)": "aa.result.json",
         "arm2-session": "arm2.result.json"}  # fmt: skip


def test_the_committed_results_match_their_sums() -> None:
    lines = (RUNS / "SHA256SUMS").read_text("utf-8").splitlines()
    listed = dict(reversed(line.split("  ")) for line in lines)
    assert set(listed) == set(FILES.values())
    for name, digest in listed.items():
        assert hashlib.sha256((RUNS / name).read_bytes()).hexdigest() == digest, name


def test_the_verdicts_reproduce_from_the_committed_results() -> None:
    verdicts = json.loads((RUNS / "verdicts.json").read_text("utf-8"))
    for run_id, name in FILES.items():
        result = json.loads((RUNS / name).read_text("utf-8"))
        expected = verdicts["runs"][run_id]
        assert (
            json.loads(json.dumps(walk_forward_verdict(result), default=str))
            == (expected["verdict"])
        )
        assert no_edge(result) is expected["no_edge"]
    assert verdicts["early_stop"]["fired"] is True


def _tool(monkeypatch: pytest.MonkeyPatch, *argv: str) -> None:
    monkeypatch.setattr("sys.argv", [str(TOOL), *argv])
    runpy.run_path(str(TOOL), run_name="__main__")


@pytest.fixture
def logged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    db = tmp_path / "m04.db"
    _tool(monkeypatch, str(db), "register", str(RECORD))
    digest = sqlite3.connect(db).execute("SELECT protocol_hash FROM claim_protocols").fetchone()
    return db, digest[0]


def _result(tmp_path: Path, **over: Any) -> Path:
    result = json.loads((RUNS / "b0.result.json").read_text("utf-8"))
    for key, value in over.items():
        if key == "run":
            result["run"] = {**result["run"], **value}
        else:
            result[key] = value
    out = tmp_path / "result.json"
    out.write_text(json.dumps(result), encoding="utf-8")
    return out


def test_the_tool_records_a_valid_result(logged: tuple[Path, str], tmp_path: Path,
                                         monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    db, digest = logged
    config = str(RUNS.parent / "m04-protocol-v2" / "b0.json")
    _tool(monkeypatch, str(db), "record", digest, "B0", config, str(_result(tmp_path)), "ok")
    rows = sqlite3.connect(db).execute("SELECT config_id, status FROM claim_runs").fetchall()
    assert rows == [("B0", "ok")]


@pytest.mark.parametrize(
    ("over", "message"),
    [({"rows_sha256": "0" * 64}, "not the counted export"),
     ({"commit": "0" * 40}, "is not one counted runs may run from"),
     ({"run": {"floor_resamples": 300}}, "are not the protocol's")],
)  # fmt: skip
def test_the_tool_refuses_a_result_a_counted_run_may_not_log(
    logged: tuple[Path, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    over: dict[str, Any], message: str,
) -> None:  # fmt: skip
    db, digest = logged
    config = str(RUNS.parent / "m04-protocol-v2" / "b0.json")
    with pytest.raises(SystemExit, match=message):
        _tool(monkeypatch, str(db), "record", digest, "B0", config,
              str(_result(tmp_path, **over)), "ok")  # fmt: skip
    assert sqlite3.connect(db).execute("SELECT count(*) FROM claim_runs").fetchone() == (0,)


def test_the_tool_refuses_a_result_of_another_config(
    logged: tuple[Path, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, digest = logged
    config = str(RUNS / "arm2.config.json")  # the result is B0's
    with pytest.raises(SystemExit, match="not this config file"):
        _tool(monkeypatch, str(db), "record", digest, "arm2", config,
              str(_result(tmp_path)), "ok")  # fmt: skip


def test_the_tool_refuses_to_record_into_a_missing_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "absent.db"
    with pytest.raises(SystemExit, match="no run log"):
        _tool(monkeypatch, str(db), "record", "0" * 64, "B0", "x", "y", "ok")
    assert not db.exists()
