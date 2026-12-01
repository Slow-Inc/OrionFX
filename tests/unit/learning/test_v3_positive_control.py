"""v3's positive-control injection (draft §4, "Positive control"; §6 step 1): v2's script with
the target key, noise and seed as parameters, so the leak goes into a cross (`X.*`) feature."""

import json
import runpy
import statistics
from pathlib import Path

import pytest

from app.prediction.cross_market import CROSS_SCHEMA, cross_keys

SCRIPT = str(
    Path(__file__).parents[3] / "docs" / "research" / "m04-protocol-v3" / "positive_control.py"
)
KEY = "X.XAGUSD.H1.log_return"


def _row(outcome: str | None, value: str | None = "0.001") -> dict[str, object]:
    labels = {} if outcome is None else {"H1x12": {"outcome": outcome}}
    features: dict[str, str | None] = dict.fromkeys(cross_keys(), "0.002")
    features |= {KEY: value, "M15.rsi": "50.0"}
    return {"features": features, "barrier_labels": labels, "feature_schema": CROSS_SCHEMA}


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rows: list[dict[str, object]],
         *args: str) -> list[dict[str, object]]:  # fmt: skip
    src, out = tmp_path / "in.jsonl", tmp_path / "out.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    out.unlink(missing_ok=True)  # each call is a fresh run
    monkeypatch.setattr("sys.argv", ["positive_control.py", str(src), str(out), *args])
    runpy.run_path(SCRIPT, run_name="__main__")
    return [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]


def test_the_leak_goes_into_the_named_key_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [_row("UP"), _row("DOWN"), _row("FLAT"), _row(None)]
    got = _run(tmp_path, monkeypatch, rows, "--key", KEY, "--sigma", "0", "--seed", "7")
    assert [r["features"][KEY] for r in got] == ["1.000000", "-1.000000", "0.000000",
                                                  "0.001"]  # fmt: skip
    assert all(r["features"]["M15.rsi"] == "50.0" for r in got)  # other keys untouched
    others = [k for k in cross_keys() if k != KEY]
    assert all(r["features"][k] == "0.002" for r in got for k in others)
    assert [r["barrier_labels"] for r in got] == [r["barrier_labels"] for r in rows]


def test_the_noise_is_seeded_and_scaled_by_sigma(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [_row("UP") for _ in range(50)]
    a = _run(tmp_path, monkeypatch, rows, "--key", KEY, "--sigma", "2.5", "--seed", "11")
    b = _run(tmp_path, monkeypatch, rows, "--key", KEY, "--sigma", "2.5", "--seed", "11")
    c = _run(tmp_path, monkeypatch, rows, "--key", KEY, "--sigma", "2.5", "--seed", "12")
    values = [float(r["features"][KEY]) for r in a]
    assert a == b and a != c
    assert 0.5 < sum(values) / len(values) < 1.5 and max(values) - min(values) > 2


def test_a_key_absent_from_every_row_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A typo would otherwise write an unchanged copy and the control would test nothing."""
    with pytest.raises(SystemExit, match=r"nothing was injected"):
        _run(
            tmp_path,
            monkeypatch,
            [_row("UP")],
            "--key",
            "X.XAGUSD.M15.nope",
            "--sigma",
            "1",
            "--seed",
            "7",
        )


def test_a_key_present_but_never_injected_is_refused_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows whose key is None (an unfiltered export) would give a control that tests nothing."""
    out = tmp_path / "out.jsonl"
    with pytest.raises(SystemExit, match="not the same-rows subset"):
        _run(tmp_path, monkeypatch, [_row("UP", None)], "--key", KEY, "--sigma", "1",
             "--seed", "7")  # fmt: skip
    assert not out.exists()
    with pytest.raises(SystemExit, match="nothing was injected"):
        _run(tmp_path, monkeypatch, [_row(None)], "--key", KEY, "--sigma", "1", "--seed", "7")
    assert not out.exists()


def test_a_cross_key_needs_subset_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    row = _row("UP")
    row["feature_schema"] = "m04.transforms.v1"
    with pytest.raises(SystemExit, match="not the same-rows subset"):
        _run(tmp_path, monkeypatch, [row], "--key", KEY, "--sigma", "1", "--seed", "7")


def test_the_output_cannot_overwrite_the_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "in.jsonl"
    src.write_text(json.dumps(_row("UP")) + "\n", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["positive_control.py", str(src), str(src), "--key", KEY,
                                     "--sigma", "1", "--seed", "7"])  # fmt: skip
    with pytest.raises(SystemExit, match="same file"):
        runpy.run_path(SCRIPT, run_name="__main__")
    assert src.read_text(encoding="utf-8").strip()


@pytest.mark.parametrize("given", [["--sigma", "1"], ["--seed", "7"]])
def test_sigma_and_seed_are_each_required(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: list[str]
) -> None:
    """The recorded command must carry the noise level and the seed."""
    with pytest.raises(SystemExit):
        _run(tmp_path, monkeypatch, [_row("UP")], "--key", KEY, *given)


@pytest.mark.parametrize("sigma", [0.5, 2.0])
def test_the_noise_has_the_given_sigma(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sigma: float
) -> None:
    rows = [_row("FLAT") for _ in range(2000)]  # FLAT: the leak is 0, so values are noise
    got = _run(tmp_path, monkeypatch, rows, "--key", KEY, "--sigma", str(sigma), "--seed", "3")
    values = [float(r["features"][KEY]) for r in got]
    assert statistics.pstdev(values) == pytest.approx(sigma, rel=0.1)


def test_an_input_named_like_the_temp_file_is_not_touched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "a.jsonl.tmp"
    body = json.dumps(_row("UP")) + "\n"
    src.write_text(body, encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["positive_control.py", str(src), str(tmp_path / "a.jsonl"),
                                     "--key", KEY, "--sigma", "1", "--seed", "7"])  # fmt: skip
    runpy.run_path(SCRIPT, run_name="__main__")
    assert src.read_text(encoding="utf-8") == body
    assert (tmp_path / "a.jsonl").exists()


def test_an_existing_output_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stale output from an earlier run must not survive a refusal and be used later."""
    out = tmp_path / "out.jsonl"
    out.write_text("stale\n", encoding="utf-8")
    src = tmp_path / "in.jsonl"
    src.write_text(json.dumps(_row("UP")) + "\n", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["positive_control.py", str(src), str(out), "--key", KEY,
                                     "--sigma", "1", "--seed", "7"])  # fmt: skip
    with pytest.raises(SystemExit, match="already exists"):
        runpy.run_path(SCRIPT, run_name="__main__")
    assert out.read_text(encoding="utf-8") == "stale\n"


def test_v2s_settings_reproduce_v2s_output_byte_for_byte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a v1 row with `M15.rsi`, v3's script with v2's settings writes v2's bytes."""
    rows = [{"features": {"M15.rsi": f"{40 + i}.0"}, "feature_schema": "m04.transforms.v1",
             "barrier_labels": {"H1x12": {"outcome": o}} if o else {"H1x12": None}}
            for i, o in enumerate(["UP", "DOWN", "FLAT", None, "UP"] * 20)]  # fmt: skip
    src = tmp_path / "in.jsonl"
    src.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    v2 = str(Path(SCRIPT).parents[1] / "m04-v2-runs" / "positive_control.py")
    monkeypatch.setattr("sys.argv", ["positive_control.py", str(src), str(tmp_path / "v2")])
    runpy.run_path(v2, run_name="__main__")
    v2_settings = ["--key", "M15.rsi", "--sigma", "1", "--seed", "7"]
    monkeypatch.setattr("sys.argv", ["positive_control.py", str(src), str(tmp_path / "v3"),
                                     *v2_settings])  # fmt: skip
    runpy.run_path(SCRIPT, run_name="__main__")
    assert (tmp_path / "v2").read_bytes() == (tmp_path / "v3").read_bytes()


def test_a_row_missing_another_cross_feature_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The subset check covers every cross feature, not only the injected key; the refusal
    leaves no temp file behind."""
    row = _row("UP")
    row["features"]["X.EURUSD.M15.log_return"] = None
    with pytest.raises(SystemExit, match="not the same-rows subset"):
        _run(tmp_path, monkeypatch, [row], "--key", KEY, "--sigma", "1", "--seed", "7")
    assert not list(tmp_path.glob("*.tmp"))
